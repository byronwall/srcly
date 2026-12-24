"""
Rules a user flow map is checked against, beyond the references ``journeys.load`` resolves itself.

Each problem names its rule (``code``), a severity, and where possible the YAML that clears it (``fix``), so an
agent reading ``srcly journeys check`` can act without reopening the schema. Severities:

- ``error``: the map says something that cannot be drawn (an unknown surface, odds outside 0..1). Fails the check.
- ``warning``: the map disagrees with itself (a step's move with no transition, a field the schema does not have).
- ``hint``: authoring advice (a proposed step that does not say what it adds, odds with no reason).
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Callable, Dict, Iterable, List, Optional

import yaml

from app.services.journeys_cite import tree

# Every field schema v0 and its optional additions know, by level. A key outside these is almost always a typo
# (``sees:`` for ``see:``), which a renderer would silently drop.
FIELDS = {
    "map": {"map", "title", "subtitle", "about", "modalities", "groups", "surfaces", "transitions", "scenarios", "verbs", "app", "repo", "source", "provenance", "shots_base", "schema", "context", "sources", "gaps", "layout_hints", "viewport"},
    "surface": {"title", "group", "status", "controls", "note", "files", "capability", "capabilities", "shots", "summary", "global", "effort", "part_of"},
    "transition": {"id", "from", "to", "label", "status", "kind", "note"},
    "scenario": {"id", "title", "who", "question", "story", "expect", "paths", "wrong_turns", "gaps", "context", "note"},
    "path": {"id", "name", "kind", "steps", "end_shot", "note", "summary", "user"},
    "step": {"id", "at", "via", "verbs", "do", "see", "p", "why", "adds", "shot", "shots", "capture", "note", "outcome", "cite", "hidden", "told", "uptake", "check"},
    "wrong_turn": {"at", "turn", "cost", "step"},
    "viewport": {"window", "panes", "states", "actions", "examples"},
    "pane": {"title", "at"},
    "state": {"title", "from", "click", "shows", "pick", "about", "shot", "shots", "note", "meant"},
    "action": {"id", "in", "when", "object", "do", "does", "to", "back", "hint", "uses_pick", "results", "tells", "cite", "code", "note", "meant"},
}

# What each rule means, for `srcly journeys check --help`-style listings and the docs.
RULES = {
    "duplicate-key": "A mapping writes one key twice; only the last value is read.",
    "bad-groups": "groups is not a mapping of id → region title.",
    "unknown-surface": "A step, via or transition names a surface the map does not have.",
    "bad-odds": "A step's p is not an estimate from 0 to 1.",
    "bad-effort": "A surface's effort is not a size (S, M, L or XL).",
    "bad-transition": "A transition lacks from or to.",
    "bad-outcome": "A step's outcome is not blocked, wrong-result or friction.",
    "bad-told": "A step's told is not true, false or a string that says how the person learned the move.",
    "bad-uptake": "A step's uptake is not {aware, chooses} with each from 0 to 1.",
    "bad-hidden": "A step's hidden is not shortcut, hover, drag, right-click or unmarked.",
    "hidden-without-told": "A hidden step does not say whether the person was told about the move, and its odds turn on that.",
    "uncited-outcome": "A blocked or wrong-result step does not cite the code that breaks it (cite: file::symbol).",
    "code-not-found": "An action's code link names a component that has no such gesture in the code.",
    "cite-not-found": "A step's cite names a file that is not in the repo, or a symbol that is not in that file.",
    "test-not-found": "An expectation's test names a file that is not in the repo, or a test name that is not in that file.",
    "fixture-not-found": "An expectation's fixture is not a file or folder in the repo.",
    "bad-yaml": "The file is not valid YAML; the message names the line.",
    "unknown-via": "A step's via names a move label that no move into its surface has; the message lists the labels it could name.",
    "missing-move": "A path moves between two surfaces with no transition (and no global surface) for that move.",
    "unknown-field": "A field the schema does not have; usually a typo a renderer drops without a word.",
    "unknown-verb": "A step verb that is neither a default verb nor one the map declares.",
    "unknown-group": "A surface names a group the map does not list.",
    "unknown-page": "A surface's part_of names no other surface on the map or in the proposals it uses.",
    "page-cycle": "Surfaces' part_of form a loop, so no surface is the page at the top.",
    "unknown-capability": "A surface or a proposal's touches names a capability ID that docs/capabilities does not have.",
    "today-on-proposed": "A path that works today stands on a surface that does not exist yet.",
    "lonely-surface": "A surface no transition reaches or leaves, and no step stands on.",
    "proposed-step-no-adds": "A proposed path's step does not say what it needs built (adds).",
    "screen-without-effort": "A proposed screen a path stands on has no effort size, so the build list cannot rank it by value for cost.",
    "odds-without-why": "A step has an estimate (p) but no reason for it (why).",
    "gap-name": "A scenario names a gap the map-level gaps list does not have.",
    "unlinked-new-file": "A file added since the stamp, beside a surface's files or imported by one, that no surface links.",
    "new-file": "A file new since the stamp under the code the map covers, that no surface links: maybe a new screen.",
    "lost-label": "A label the map uses was in a linked file at the stamp and is gone now.",
    "label-not-found": "A move's label or a surface control is not a string in the files of the surface it is pressed on.",
    "inline-proposal": "The map holds proposed screens or paths inline; they load as one proposal, 'In the map'. Move them into a proposal file.",
    "unknown-scenario": "A proposal's paths name a scenario the map does not have.",
    "unknown-proposal": "A proposal uses another proposal this map does not have.",
    "uses-cycle": "Proposals' uses form a cycle (or a proposal uses itself), so none of them can be built first.",
    "unknown-concept": "A proposal's concepts name a symbol srcly's symbol index does not declare.",
    "footprint-root": "A proposal names touches or concepts in a map read below the Git root, where they cannot be measured.",
    "ambiguous-concept": "A bare concept name matches several declarations; name one as <file>::<symbol>.",
    "duplicate-surface": "A proposal adds a screen whose id is already on the map or in another proposal.",
    "bad-user": "A path's user is not regular or power.",
    "no-power-walk": "A map with a viewport block has scenarios no power user walks.",
    "bad-viewport": "The viewport block has a value of the wrong shape: a pane's place, a gesture, a loop of states.",
    "unknown-pane": "A viewport state names a pane the block does not list.",
    "unknown-state": "A viewport state or action names a state the block does not have.",
    "meant-unused": "A viewport meant explains a finding that is no longer there.",
    "state-unreached": "No action leads to a viewport state.",
    "state-without-shot": "A viewport state has no screenshot.",
    "state-without-click": "A viewport state does not say where the move into it lands.",
    "viewport-unsaid": "A fact a viewport finding needs is not on the map: look it up in the app.",
    "bad-proposal": "A proposal's surfaces or paths are not the shape a proposal file has.",
}

EXISTS_TODAY = "exists today"


def closest_hint(name: str, known: Iterable[str]) -> Optional[str]:
    match = difflib.get_close_matches(str(name), sorted(known), n=1, cutoff=0.6)
    return f"did you mean {match[0]!r}?" if match else None


def repeated_keys(text: str) -> List[Dict[str, Any]]:
    """
    One ``duplicate-key`` problem per key a YAML mapping writes twice: the loader keeps only the last value and says
    nothing. ``text`` must parse. A ``<<`` merge is not a repeat.
    """
    out: List[Dict[str, Any]] = []
    todo: List[Any] = [yaml.compose(text, Loader=yaml.SafeLoader)]
    walked = set()  # an alias repeats a node
    while todo:
        node = todo.pop()
        if isinstance(node, yaml.SequenceNode) and id(node) not in walked:
            todo.extend(node.value)
        elif isinstance(node, yaml.MappingNode) and id(node) not in walked:
            first: Dict[tuple, int] = {}
            for key, value in node.value:
                todo.append(value)
                if not isinstance(key, yaml.ScalarNode) or key.tag == "tag:yaml.org,2002:merge":
                    continue
                line = key.start_mark.line + 1
                if (key.tag, key.value) in first:
                    out.append(
                        {
                            "severity": "error",
                            "code": "duplicate-key",
                            "line": line,
                            "message": f"line {line}: key {key.value!r} repeats line {first[key.tag, key.value]}; only the last value is read",
                            "fix": "rename one of the keys, or merge the two values under one",
                        }
                    )
                else:
                    first[key.tag, key.value] = line
        walked.add(id(node))
    return sorted(out, key=lambda p: p["line"])


def missing_move_fix(a: str, b: str, transitions: List[Dict[str, Any]], surfaces: List[Dict[str, Any]], kind: str, groups: Optional[List[Dict[str, Any]]] = None) -> str:
    """The YAML that clears a missing move: the transition itself, or the ``via`` that walks an existing one."""
    by_id = {s["id"]: s for s in surfaces}
    proposed = kind == "proposed" or any(by_id.get(x, {}).get("status") == "proposed" for x in (a, b))
    line = f'- {{from: {a}, to: {b}, label: "<what they press>"' + (", status: proposed}" if proposed else "}")
    fix = f"transitions:\n  {line}"
    # A surface that already leads to `b` and that nothing leads to is likely on every screen (a sidebar, an ask
    # box): the step probably passed through it. Suggest it only then, never an ordinary page.
    entered = {t["to"] for t in transitions}
    groups_every = {s["group"] for s in surfaces if s.get("global")}
    through = [
        t["from"]
        for t in transitions
        if t["to"] == b and t["from"] != a and (t["from"] not in entered or by_id.get(t["from"], {}).get("group") in groups_every)
    ]
    everywhere = {g["id"] for g in groups or [] if re.search(r"every|always|global|anywhere", str(g.get("label")), re.I)}
    through.sort(key=lambda sid: (by_id.get(sid, {}).get("group") not in everywhere and not by_id.get(sid, {}).get("global")))
    if through:
        g = through[0]
        fix += f"\nor, if the step passes through {by_id.get(g, {}).get('title', g)}, add to the step:  via: [{g}]"
        fix += f"\nor, since {g} is on every screen, mark it once:  surfaces.{g}.global: true"
    return fix


HIDDEN = ("shortcut", "hover", "drag", "right-click", "unmarked")
_ESTIMATE_RE = re.compile(r"\b(estimat\w*|guess\w*)", re.I)


def _share(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1


def told_text(st: Dict[str, Any]) -> Optional[str]:
    """What the person was told, as ``show`` and the view both print it: "Never shown", "Told: ⌘K hint", "Told"."""
    told = st.get("told")
    if told is False:
        return "Never shown"
    if told is True:
        return "Told"
    if isinstance(told, str) and told:
        return f"Told: {told}"
    return "Told: not said" if st.get("hidden") else None


def step_tags(st: Dict[str, Any], raw: Dict[str, Any], warn: Callable[..., None], *, where: str, **at: Any) -> None:
    """
    A step's ``hidden`` (the screen gives no sign of the move), ``told`` (how the person learned it, or false) and
    ``uptake`` (``{aware, chooses, source}``: the share who move to a new feature right after launch), checked and
    normalized on ``st``. A field that fails its rule is dropped, so the view and ``show`` never draw a bad value.
    """
    hidden = raw.get("hidden")
    if hidden is not None:
        key = str(hidden).strip().lower()
        if key not in HIDDEN:
            warn(
                f"{where}: hidden {hidden!r} is not one of {', '.join(HIDDEN)}",
                at["scenario"],
                code="bad-hidden",
                fix="hidden: shortcut   # or hover, drag, right-click, unmarked: what the screen gives no sign of",
                **at,
            )
        st["hidden"] = key or None
    told = raw.get("told")
    if "told" in raw and not (isinstance(told, bool) or (isinstance(told, str) and told.strip())):
        warn(
            f"{where}: told {told!r} is not true, false or how the person learned the move",
            at["scenario"],
            code="bad-told",
            severity="error",
            fix='told: "⌘K hint in the search box"   # how the person learned it; or true, or false when nothing tells them',
            **at,
        )
        told = None
    if "told" in raw:
        st["told"] = told.strip() if isinstance(told, str) else told
    said = told_text(st)
    if said:
        st["told_text"] = said
    if st.get("hidden") and st.get("told") is None:
        warn(
            f"{where}: a hidden {st['hidden']} with no told, and its odds turn on whether the person was told",
            at["scenario"],
            code="hidden-without-told",
            fix='told: "<how the person learned it: a hint on screen, onboarding, used it before>"   # or false: never shown',
            **at,
        )
    up = raw.get("uptake")
    if up is None:
        return
    ok = isinstance(up, dict) and _share(up.get("aware")) and _share(up.get("chooses"))
    if not ok:
        warn(
            f"{where}: uptake {up!r} needs aware and chooses, each from 0 to 1",
            at["scenario"],
            code="bad-uptake",
            severity="error",
            fix="uptake: {aware: 0.4, chooses: 0.5, source: estimate}   # source: estimate, or the launch events measured",
            **at,
        )
        st["uptake"] = None
        return
    source = str(up.get("source") or "").strip()
    st["uptake"] = {
        "aware": float(up["aware"]),
        "chooses": float(up["chooses"]),
        "source": source or "estimate",
        # Measured only when the source names launch events: "estimate", "estimated" or "a guess" is still a guess.
        "measured": bool(source) and not _ESTIMATE_RE.search(source),
    }


def lint(data: Dict[str, Any], m: Dict[str, Any], warn: Callable[..., None]) -> None:
    """The rules ``load`` does not apply while it normalizes the map. ``data`` is the raw YAML, ``m`` the loaded map."""
    _unknown_fields(data, warn)
    surfaces = {s["id"]: s for s in m["surfaces"]}
    proposed_ids = {sid for sid, s in surfaces.items() if s["status"] == "proposed"}

    stood_on = set()
    for scen in m["scenarios"]:
        for p in scen["paths"]:
            for k, st in enumerate(p["steps"]):
                at = {"scenario": scen["id"], "path": p["id"], "step": k + 1}
                where = f"{scen['id']} · {p['name']} step {k + 1}"
                for sid in [*st.get("via", []), st.get("at")]:
                    if sid:
                        stood_on.add(str(sid))
                if p["kind"] != "proposed":
                    on = [sid for sid in [*st.get("via", []), str(st.get("at") or "")] if sid in proposed_ids]
                    if on:
                        warn(
                            f"{where}: a {p['kind']} path stands on {surfaces[on[0]]['title']}, which is proposed",
                            scen["id"],
                            code="today-on-proposed",
                            fix=f"move the step to a proposed path (kind: proposed), or set surfaces.{on[0]}.status: today once it ships",
                            **at,
                        )
                else:
                    if not str(st.get("adds") or "").strip():
                        warn(
                            f"{where}: a proposed step does not say what it needs built",
                            scen["id"],
                            code="proposed-step-no-adds",
                            severity="hint",
                            fix='adds: "<the new screen, link or data it needs>"   # or "Exists today"',
                            **at,
                        )
                if st.get("p") is not None and not st.get("check") and not str(st.get("why") or "").strip():
                    warn(
                        f"{where}: odds of {st['p']} with no reason",
                        scen["id"],
                        code="odds-without-why",
                        severity="hint",
                        fix='why: "<what makes this step easy or hard for a read-in person, by the odds table in docs/journeys/README.md>"',
                        **at,
                    )

    if m.get("viewport"):
        alone = [s["id"] for s in m["scenarios"] if s["paths"] and not any(p["user"] == "power" for p in s["paths"])]
        if alone:
            warn(
                f"no power user walks {', '.join(alone)}: a path for someone who knows the shortcuts shows what a fast route saves",
                code="no-power-walk",
                severity="hint",
                fix="paths:\n  - name: With the keyboard\n    user: power",
            )

    touched = {t["from"] for t in m["transitions"]} | {t["to"] for t in m["transitions"]} | stood_on
    for sid, s in surfaces.items():
        if sid not in touched and not s["global"]:
            warn(
                f"{s['title']} ({sid}): no move reaches or leaves it, and no step stands on it",
                sid,
                code="lonely-surface",
                severity="hint",
                fix=f'transitions:\n  - {{from: <a surface>, to: {sid}, label: "<what they press>"}}',
            )

    for sid, s in surfaces.items():
        if s["status"] == "proposed" and sid in stood_on and not s.get("effort"):
            warn(
                f"{s['title']} ({sid}): a proposed screen with no effort size, so the build list ranks it by points alone",
                sid,
                code="screen-without-effort",
                severity="hint",
                fix=f'{sid}:\n  effort: {{size: M, reason: "<what makes it that big>"}}   # S, M, L or XL',
            )

    titles = [str(g.get("title")) for g in _as_list(m.get("gaps")) if isinstance(g, dict) and g.get("title")]
    titles += [str(g) for g in _as_list(m.get("gaps")) if isinstance(g, str)]
    if titles:
        for scen in m["scenarios"]:
            for g in scen["gaps"]:
                if g not in titles:
                    near = difflib.get_close_matches(g, titles, n=1, cutoff=0.4)
                    warn(
                        f"{scen['id']}: gap {g!r} is not in the map's gaps",
                        scen["id"],
                        code="gap-name",
                        severity="warning",
                        fix=f"use the map's title: {near[0]!r}" if near else f"gaps:\n  - {{title: {g!r}, scenarios: [{scen['id']}]}}",
                        scenario=scen["id"],
                    )


# A control written as "Users (administrator only)" is checked as "Users": the parenthesis is the author's note.
_NOTE_RE = re.compile(r"\s*\([^)]*\)\s*$")
# A gesture or a key ("Double-click a file", "Press /", "Shift-Enter on a row") describes how, not what the screen says.
_GESTURE_RE = re.compile(r"^(?:(?:Shift|Cmd|Ctrl|Alt|Option|Meta)[-+]|(?:Click|Double-click|Right-click|Press|Hover|Drag|Scroll|Tap|Type)\b)")


_STRING_PARTS = {"string_fragment", "string_content", "escape_sequence"}
_HOLES = {"template_substitution", "interpolation"}
# JSX text as the parser splits it: a bare & reads as an ERROR node, an entity as html_character_reference.
_JSX_TEXT = {"jsx_text", "ERROR", "html_character_reference"}


def ui_texts(text: str, rel: str) -> Optional[List[str]]:
    """
    The text a person reads in one file: its string literals and JSX text, each with its whitespace collapsed (a JSX
    label may span lines). The parser finds them, so identifiers, comments and regex literals are left out: a label
    is not "found" because a variable or a comment shares its words. None for a file the parser does not read.
    """
    parsed = tree(text, rel)
    if parsed is None:
        return None
    data = text.encode("utf-8")
    out: List[str] = []
    stack = [parsed.root_node]
    while stack:
        node = stack.pop()
        if node.type in ("string", "template_string"):
            # A template's ``${...}`` reads as a gap; strings inside it are texts of their own.
            out.append("".join(" " if c.type in _HOLES else c.text.decode("utf-8") for c in node.children if c.type in _STRING_PARTS | _HOLES))
            stack.extend(c for c in node.children if c.type in _HOLES)
        elif node.type in ("jsx_element", "jsx_fragment"):
            # One run of text between tags or braces is one text, even where the parser splits it.
            run: List[Any] = []
            for child in [*node.children, None]:
                if child is not None and child.type in _JSX_TEXT:
                    run.append(child)
                    continue
                if run:
                    out.append(data[run[0].start_byte : run[-1].end_byte].decode("utf-8"))
                    run = []
                if child is not None:
                    stack.append(child)
        else:
            stack.extend(node.children)
    return [t for t in (" ".join(x.split()) for x in out) if t]


def checked_label(label: Any) -> Optional[str]:
    """
    The part of a label to look for in the code, or None when the map describes the control instead of naming it:
    a label in lower case ("a game row", "username") is a description, as is one with no letters.
    """
    text = " ".join(_NOTE_RE.sub("", str(label or "")).split()).strip("\"' ")
    # A menu path ("Folder menu › Browse") ends at the item the person presses.
    text = text.rsplit("›", 1)[-1].strip()
    if not text or not re.search(r"[A-Za-z]", text) or not text[0].isupper() or _GESTURE_RE.match(text):
        return None
    return text


def labels(m: Dict[str, Any], read: Callable[[str], Optional[str]], warn: Callable[..., None]) -> None:
    """
    ``label-not-found``: each move's label must be a string in the files of the surface it is pressed on (its
    ``from``), and each control a string in its own surface's files, matched whole-word with its case. Proposed
    screens and moves are not built yet, and a surface whose files are not in the repo cannot be checked.
    """
    by_id = {s["id"]: s for s in m["surfaces"]}
    cache: Dict[str, Optional[List[str]]] = {}

    def texts(sid: str) -> Optional[List[str]]:
        if sid not in cache:
            s = by_id.get(sid)
            files = (s or {}).get("files", []) if s and s["status"] != "proposed" else []
            per = [ui_texts(body, f) for f in files if (body := read(f)) is not None]
            # A file the parser does not read (not TS, JS or Python) leaves the surface unchecked: what it shows is unknown.
            cache[sid] = [t for texts in per for t in texts] if per and all(t is not None for t in per) else None
        return cache[sid]

    def check(label: Any, sid: str, what: str) -> None:
        want = checked_label(label)
        pool = texts(sid)
        if want is None or pool is None:
            return
        rx = re.compile(rf"(?<![\w]){re.escape(want)}(?![\w])")
        if any(rx.search(t) for t in pool):
            return
        short = sorted({t for t in pool if len(t) <= 40})
        near = difflib.get_close_matches(want, short, n=1, cutoff=0.5)
        warn(
            f"{what} {want!r} is not a string in {by_id[sid]['title']}'s files",
            sid,
            code="label-not-found",
            fix=(f"closest string in the files: {near[0]!r}; " if near else "")
            + "write the label as the screen shows it, or in lower case when it describes the control (\"a game row\")",
        )

    for t in m["transitions"]:
        if t["status"] != "proposed" and t["from"] in by_id:
            check(t.get("label"), t["from"], f"move {t['from']} → {t['to']}: label")
    for s in m["surfaces"]:
        for c in s["controls"]:
            check(c, s["id"], f"surface {s['id']}: control")


def _as_list(value: Any) -> List[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _unknown_fields(data: Dict[str, Any], warn: Callable[..., None]) -> None:
    def check(obj: Any, level: str, where: str, **at: Any) -> None:
        if not isinstance(obj, dict):
            return
        for key in obj:
            if str(key) not in FIELDS[level] and not str(key).startswith("_"):
                hint = closest_hint(str(key), FIELDS[level])
                # `{at: x, turn: Clicks it, then double-clicks it}`: YAML splits text at an unquoted comma inside
                # braces, so the rest of the sentence arrives as a key with no value.
                if key is True:
                    hint = "YAML reads an unquoted on: or yes: as true; an action names what it acts on with object:"
                if obj[key] is None and " " in str(key).strip():
                    hint = "it looks like the rest of a sentence after an unquoted comma inside { }: quote that value"
                warn(
                    f"{where}: {key!r} is not a {level} field" + (f"; {hint}" if hint else ""),
                    at.get("scenario") or at.get("surface"),
                    code="unknown-field",
                    fix=hint or f"known {level} fields: {', '.join(sorted(FIELDS[level]))}",
                    **{k: v for k, v in at.items() if k != "surface"},
                )

    check(data, "map", "map")
    view = data.get("viewport")
    if isinstance(view, dict):
        check(view, "viewport", "viewport")
        for level, items in (("pane", view.get("panes")), ("state", view.get("states"))):
            for key, raw in items.items() if isinstance(items, dict) else []:
                check(raw, level, f"viewport {level} {key}")
        for i, raw in enumerate(_as_list(view.get("actions"))):
            check(raw, "action", f"viewport action {(isinstance(raw, dict) and raw.get('id')) or f'a{i + 1}'}")
    for sid, raw in (data.get("surfaces") or {}).items() if isinstance(data.get("surfaces"), dict) else []:
        check(raw, "surface", f"surface {sid}", surface=str(sid))
    for i, raw in enumerate(_as_list(data.get("transitions"))):
        check(raw, "transition", f"transition {i + 1}")
    for i, scen in enumerate(_as_list(data.get("scenarios"))):
        if not isinstance(scen, dict):
            continue
        sid = str(scen.get("id") or f"s{i + 1}")
        check(scen, "scenario", sid, scenario=sid)
        for w in _as_list(scen.get("wrong_turns")):
            check(w, "wrong_turn", f"{sid} wrong turn", scenario=sid)
        for j, p in enumerate(_as_list(scen.get("paths"))):
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or f"{sid}-{j + 1}")
            check(p, "path", f"{sid} · {p.get('name') or pid}", scenario=sid, path=pid)
            for k, st in enumerate(_as_list(p.get("steps"))):
                check(st, "step", f"{sid} · {p.get('name') or pid} step {k + 1}", scenario=sid, path=pid, step=k + 1)
