"""
A map's optional ``viewport:`` block: what is on screen together in a dense app, and what each action does there.

A surface is one panel; a **state** is the whole window: which surface each **pane** holds, what is picked, and what
each pane shows as picked. A state inherits another (``from``) and lists only what changed. An **action** is one
gesture on one object in one surface: what it does, the state it leads to, and the way back.

Every field is a fact a screenshot or the code can prove wrong. The findings are worked out from those facts and never
from a gap in them: a fact the map leaves out is listed as ``unsaid``, for the author to go and look at. A finding does
not change a path's odds. ``meant: {<rule>: <reason>}`` on a state or an action closes one that is intended.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional

from app.services import journeys_cite as cite_mod
from app.services import journeys_controls as controls_mod

AT = ("left", "main", "right", "top", "bottom", "over")
# What each finding means. `docs/journeys/README.md` lists the same rules with an example.
FINDINGS = {
    "pick-not-marked": "Something is picked and nothing in the main view marks it.",
    "panes-disagree": "Two panes on screen together show different things as picked.",
    "pick-lost": "An action changes the view and drops what was picked.",
    "two-results": "One gesture on one object in one pane does different things in different states.",
    "unclear-result": "One control can do several things and nothing tells the person which.",
    "no-way-back": "Nothing takes the person back after the action.",
    "one-pane-only": "A gesture works on an object in one pane and does nothing on it in another pane beside it.",
    "unhinted": "Nothing on screen says the action exists.",
    "pick-ignored": "An action starts with something picked and does not use it.",
}
GESTURES = ("click", "double-click", "right-click", "hover", "drag", "type", "scroll", "key")
_GESTURE_RE = re.compile(r"^(?:(?:shift|cmd|ctrl|alt)-)*(click|double-click|right-click|hover|drag|type|scroll|key)\b", re.I)
# Gestures the screen shows no sign of by itself, so the map must say where the hint is.
_QUIET = ("double-click", "right-click", "hover", "drag", "key")
_NONE = ("", "none", "no", "nothing", "false")


def _key(v: Any) -> str:
    """Free text as it is compared: case and spacing do not make two objects or two results."""
    return " ".join(str(v or "").split()).casefold()


def _said(raw: Dict[str, Any], field: str) -> Any:
    """A field that names something or says there is none: its text, ``False`` for none, ``None`` when left out."""
    if field not in raw:
        return None
    v = raw[field]
    return False if v is None or v is False or _key(v) in _NONE else str(v).strip() if v is not True else True


def _list(v: Any) -> List[Any]:
    return [] if v is None else v if isinstance(v, list) else [v]


def _dict(v: Any) -> Dict[str, Any]:
    return {str(k): x for k, x in v.items()} if isinstance(v, dict) else {}


def load(
    raw: Any, rel: str, surfaces: List[Dict[str, Any]], shots: Callable[[Any], List[Dict[str, Any]]], resolver: Optional[cite_mod.Resolver], changed: set, warn: Callable[..., None]
) -> Optional[Dict[str, Any]]:
    """The block normalized, with every state resolved, and its findings, routes and unsaid facts. None without one."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        warn("viewport must be a mapping with panes, states and actions", code="bad-viewport", severity="error")
        return None
    raw = _dict(raw)
    titles = {s["id"]: s["title"] for s in surfaces}

    def bad(message: str, fix: Optional[str] = None, code: str = "bad-viewport", severity: str = "error") -> None:
        warn(f"viewport: {message}", code=code, severity=severity, fix=fix)

    def unknown(what: str, name: Any, known: Any, code: str) -> None:
        from app.services.journeys_lint import closest_hint

        bad(f"{what}: {name!r} is not on the map", closest_hint(str(name), known), code)

    def meant(r: Dict[str, Any], what: str) -> Dict[str, str]:
        out = {}
        for rule, why in _dict(r.get("meant")).items():
            if rule not in FINDINGS:
                unknown(f"{what}, meant", rule, FINDINGS, "bad-viewport")
            elif not isinstance(why, str) or not why.strip():
                bad(f"{what}: meant {rule} gives no reason", f'meant: {{{rule}: "<why it is intended>"}}')
            else:
                out[rule] = why.strip()
        return out

    panes = []
    for pid, p in _dict(raw.get("panes")).items():
        p = _dict(p) if isinstance(p, dict) else {"title": p}
        at = str(p.get("at") or pid)
        if at not in AT:
            bad(f"pane {pid}: at {at!r} is not one of {', '.join(AT)}", f"{pid}: {{title: {p.get('title') or pid}, at: main}}")
            at = "left"
        panes.append({"id": pid, "title": str(p.get("title") or pid), "at": at})
    pane_ids = {p["id"] for p in panes}

    raws = {k: _dict(v) for k, v in _dict(raw.get("states")).items()}
    if not panes or not raws:
        bad("needs panes and states", "viewport:\n  panes: {main: {title: Main view, at: main}}\n  states:\n    home: {title: Home, shows: {main: <surface id>}}")
    done: Dict[str, Dict[str, Any]] = {}

    def state(sid: str, trail: tuple = ()) -> Dict[str, Any]:
        if sid in done:
            return done[sid]
        r = raws[sid]
        parent = str(r["from"]) if r.get("from") is not None else None
        if parent is not None and parent not in raws:
            unknown(f"state {sid}, from", parent, raws, "unknown-state")
            parent = None
        if parent is not None and parent in (*trail, sid):
            bad(f"state {sid}: from {parent} forms a loop")
            parent = None
        base = state(parent, (*trail, sid)) if parent else {"shows": {}, "pick": None, "about": {}}
        shows, about, pick = dict(base["shows"]), dict(base["about"]), base["pick"]
        for pane, surface in _dict(r.get("shows")).items():
            if pane not in pane_ids:
                unknown(f"state {sid}, shows", pane, pane_ids, "unknown-pane")
                continue
            now = None if surface is None or surface is False or _key(surface) in _NONE else str(surface)
            if now is not None and now not in titles:
                unknown(f"state {sid}, {pane}", surface, titles, "unknown-surface")
                now = None
            if now != shows.get(pane):
                # What another surface marks in this pane says nothing about this one.
                about.pop(pane, None)
            shows[pane] = now
        if "pick" in r:
            new = _said(r, "pick")
            if _key(new) != _key(pick):
                about = {}
            pick = new
        for pane, _ in _dict(r.get("about")).items():
            if pane not in pane_ids:
                unknown(f"state {sid}, about", pane, pane_ids, "unknown-pane")
            elif not shows.get(pane):
                bad(f"state {sid}: about names {pane}, which shows nothing in this state")
            else:
                about[pane] = _said(_dict(r["about"]), pane)
        done[sid] = {
            "id": sid,
            "title": str(r.get("title") or sid),
            "from": parent,
            "shows": {k: v for k, v in shows.items() if v},
            # What is picked: words, False when the map says nothing is, None when it does not say.
            "pick": pick,
            "about": about,
            # How each pane stands to the pick: marks it, shows something else, marks nothing, or the map does not say.
            "marks": {k: "unsaid" if about.get(k) is None else "nothing" if about[k] is False else "pick" if _key(about[k]) == _key(pick) else "other" for k, v in shows.items() if v} if pick else {},
            # The panes this state changes against the one it comes from, for the drawing.
            "changed": sorted(k for k in pane_ids if shows.get(k) != base["shows"].get(k)) if parent else [],
            "note": r.get("note"),
            "shots": shots(r.get("shot")) + shots(r.get("shots")),
            "meant": meant(r, f"state {sid}"),
        }
        return done[sid]

    states = [state(sid) for sid in raws]

    everywhere = {s["id"] for s in surfaces if s.get("global")}
    over = {s["id"]: {s["shows"][p["id"]] for p in panes if p["at"] == "over" and p["id"] in s["shows"]} for s in states}
    actions: List[Dict[str, Any]] = []
    seen_ids = set()
    for i, r in enumerate(_list(raw.get("actions"))):
        if not isinstance(r, dict):
            bad(f"action {i + 1} is not a mapping", "- {in: <surface>, object: <what>, do: click, does: <what happens>}")
            continue
        r = _dict(r)
        aid = str(r.get("id") or f"a{i + 1}")
        where = f"action {aid}"
        if aid in seen_ids:
            bad(f"{where}: another action has this id")
            continue
        do = " ".join(str(r.get("do") or "").split())
        m = _GESTURE_RE.match(do)
        if not m:
            bad(f"{where}: do {do!r} does not start with a gesture", f"do: click   # or {', '.join(GESTURES[1:-1])}, key <name>")
            continue
        if not str(r.get("does") or "").strip():
            bad(f"{where}: does is empty", "does: Picks it   # or nothing, when the gesture does nothing here")
            continue
        on = str(r["in"]) if r.get("in") is not None else None
        if on is not None and on not in titles:
            unknown(f"{where}, in", on, titles, "unknown-surface")
            continue
        showing = [s["id"] for s in states if on is None or on in everywhere or on in s["shows"].values()]
        if not showing:
            bad(f"{where}: no state shows {on}", f"states:\n  <state>: {{shows: {{<pane>: {on}}}}}")
            continue
        when = []
        for w in _list(r.get("when")):
            if str(w) not in done:
                unknown(f"{where}, when", w, done, "unknown-state")
            elif str(w) not in showing:
                bad(f"{where}: {on} is not on screen in {w}")
            else:
                when.append(str(w))
        if r.get("when") is not None and not when:
            continue
        # An open overlay takes the clicks and keys, so without `when` what lies under it does not answer.
        free = [sid for sid in showing if on in over[sid] or not over[sid]]
        to = str(r["to"]) if r.get("to") is not None else None
        if to is not None and to not in done:
            unknown(f"{where}, to", to, done, "unknown-state")
            to = None
        seen_ids.add(aid)
        cites = cite_mod.parse(r.get("cite"))
        found = [resolver.resolve(c) for c in cites] if resolver else [{"cite": c, "found": None} for c in cites]
        for c in found:
            if c["found"] is False:
                bad(f"{where}: cite {c['cite']!r} does not resolve", c.get("fix"), "cite-not-found", "warning")
        actions.append(
            {
                "id": aid,
                "in": on,
                "states": list(dict.fromkeys(when or free or showing)),
                "object": str(r["object"]).strip() if r.get("object") is not None else None,
                "do": do,
                "gesture": m.group(1).lower(),
                "does": str(r["does"]).strip(),
                # The gesture was tried here and nothing happened: a fact, unlike a gesture the map leaves out.
                "dead": _key(r["does"]) == "nothing",
                "to": to,
                "back": _said(r, "back"),
                "hint": _said(r, "hint"),
                "uses_pick": r["uses_pick"] if isinstance(r.get("uses_pick"), bool) else None,
                "results": [str(x) for x in _list(r.get("results"))],
                "tells": _said(r, "tells"),
                "note": r.get("note"),
                "cites": found,
                "stale": any(c.partition(cite_mod.SEP)[0].strip() in changed for c in cites),
                "meant": meant(r, where),
            }
        )

    out: Dict[str, Any] = {"window": str(raw["window"]) if raw.get("window") is not None else None, "panes": panes, "states": states, "actions": actions}
    out["findings"], out["unsaid"] = _findings(out, titles)
    out["routes"] = _routes(out)
    for f in out["findings"]:
        f["evidence"] = controls_mod.evidence(f, out, titles)
    out["changes"] = controls_mod.changes(out, titles, rel)
    out["controls"] = controls_mod.controls(out, titles)
    for owner in [*states, *actions]:
        for rule in owner["meant"]:
            if not any(f["rule"] == rule and owner["id"] in (f["states"] if owner in states else f["actions"]) for f in out["findings"]):
                bad(f"{owner['id']}: meant {rule} closes no finding", "remove it, or check that the fact it explains is still on the map", "meant-unused", "hint")
    reached = {a["to"] for a in actions} | {s["from"] for s in states}
    for s in states[1:]:
        if s["id"] not in reached:
            bad(f"state {s['id']}: no action leads to it", f"actions:\n  - {{in: <surface>, do: click, does: <what happens>, to: {s['id']}}}", "state-unreached", "hint")
        if not s["shots"]:
            bad(f"state {s['id']}: no screenshot shows it", "shot: <image beside the map>", "state-without-shot", "hint")
    for text in out["unsaid"]:
        bad(f"not said: {text}", None, "viewport-unsaid", "hint")
    return out


def _findings(v: Dict[str, Any], titles: Dict[str, str]) -> tuple:
    """``(findings, unsaid)``: the rules of ``FINDINGS`` over the stated facts, and the facts a rule needed and lacked."""
    states = {s["id"]: s for s in v["states"]}
    panes = {p["id"]: p for p in v["panes"]}
    under = {sid: {k: x for k, x in s["shows"].items() if panes[k]["at"] != "over"} for sid, s in states.items()}
    found: Dict[str, Dict[str, Any]] = {}
    unsaid: List[str] = []

    def name(a: Dict[str, Any]) -> str:
        obj = f" on {a['object']}" if a["object"] else ""
        return f"{a['do']}{obj}{' in ' + titles[a['in']] if a['in'] else ''}"

    def names(ids: List[str]) -> str:
        return ", ".join(states[s]["title"] for s in ids)

    def reason(rule: str, owners: List[Dict[str, Any]]) -> Optional[str]:
        return next((o["meant"][rule] for o in owners if rule in o["meant"]), None)

    def add(rule: str, key: str, text: str, at: List[str], acts: List[Dict[str, Any]] = ()) -> None:
        # A reason closes only what it was written for: what else the same words describe stays an open finding.
        why = reason(rule, acts or [states[s] for s in at])
        fid = f"{rule}:{key}{':meant ' + _key(why) if why else ''}"
        f = found.setdefault(fid, {"id": fid, "rule": rule, "text": text[:1].upper() + text[1:], "states": [], "actions": [], "meant": why})
        f["states"] += [s for s in at if s not in f["states"]]
        f["actions"] += [a["id"] for a in acts if a["id"] not in f["actions"]]

    def lacks(text: str) -> None:
        if text not in unsaid:
            unsaid.append(text)

    asked = set()

    for sid, s in states.items():
        base = states.get(s["from"] or "")
        about = {k: s["about"].get(k) for k in under[sid]}
        # A state that only opens something over its parent keeps the parent's panes, and the parent has the finding.
        if base and base["pick"] == s["pick"] and under[base["id"]] == under[sid] and all(base["about"].get(k) == x for k, x in about.items()):
            continue
        mains = [k for k in under[sid] if panes[k]["at"] == "main"]
        if s["pick"] and mains and not any(about[k] for k in mains):
            if any(about[k] is None for k in mains):
                lacks(f"{s['title']}: what {titles[s['shows'][mains[0]]]} marks when {s['pick']} is picked (about.{mains[0]}, or null for nothing)")
            else:
                add("pick-not-marked", sid, f"{s['title']}: {s['pick']} is picked and {' and '.join(titles[s['shows'][k]] for k in mains)} does not mark it", [sid])
        shown = {k: x for k, x in about.items() if x}
        if len({_key(x) for x in [*shown.values(), *([s["pick"]] if s["pick"] else [])]}) > 1:
            said = ", ".join(f"{titles[s['shows'][k]]} shows {x}" for k, x in shown.items())
            add("panes-disagree", sid, f"{s['title']}: {said}" + (f"; the pick is {s['pick']}" if s["pick"] else ""), [sid])

    live = [a for a in v["actions"] if not a["dead"]]
    for a in live:
        key = f"{a['in'] or 'anywhere'}:{_key(a['object'])}:{_key(a['do'])}:{_key(a['does'])}"
        picked = [s for s in a["states"] if states[s]["pick"]]
        if a["to"]:
            to = states[a["to"]]
            moved = [s for s in picked if under[s] != under[to["id"]]]
            lost = moved if to["pick"] is False else []
            if moved and to["pick"] is None:
                lacks(f"{to['title']}: what is picked after {name(a)} (pick: <what>, or null for nothing)")
            if lost:
                add("pick-lost", f"{key}:{to['id']}", f"{name(a)}: {to['title']} opens with nothing picked, after {names(lost)}", lost, [a])
            if a["back"] is None and any(s != to["id"] for s in a["states"]):
                lacks(f"{name(a)}: what takes the person back from {to['title']} (back: Esc, or none)")
        if a["back"] is False:
            add("no-way-back", key, f"{name(a)}: {a['does']}, and nothing takes the person back", a["states"], [a])
        if a["hint"] is False:
            add("unhinted", key, f"{name(a)}: {a['does']}, and nothing on screen says so", a["states"], [a])
        elif a["hint"] is None and a["gesture"] in _QUIET:
            lacks(f"{name(a)}: where the screen says it exists (hint: <where>, or false)")
        if len(a["results"]) > 1:
            if a["tells"] is False:
                add("unclear-result", key, f"{name(a)}: can give {' or '.join(a['results'])}, and nothing tells which", a["states"], [a])
            elif a["tells"] is None:
                lacks(f"{name(a)}: what tells the person which of its {len(a['results'])} results they get (tells: <what>, or false)")
        if a["uses_pick"] is False and picked:
            add("pick-ignored", key, f"{name(a)}: does not use the pick in {names(picked)}", picked, [a])

    same: Dict[tuple, List[Dict[str, Any]]] = {}
    for a in v["actions"]:
        same.setdefault((a["in"], _key(a["object"]), _key(a["do"])), []).append(a)
    for (on, obj, do), acts in same.items():
        does: Dict[str, List[Dict[str, Any]]] = {}
        for a in acts:
            does.setdefault(_key(a["does"]), []).append(a)
        if len(does) > 1:
            at = [list(dict.fromkeys(s for a in group for s in a["states"])) for group in does.values()]
            # The view is what a person sees differ; the states are named only when one view gives both results.
            views = [list(dict.fromkeys(titles[states[s]["shows"][k]] for s in ids for k in panes if panes[k]["at"] == "main" and k in states[s]["shows"])) for ids in at]
            split = all(views) and len({x for x_ in views for x in x_}) == sum(map(len, views))
            each = "; ".join(f"{group[0]['does']} in {', '.join(views[i]) if split else names(at[i])}" for i, group in enumerate(does.values()))
            add("two-results", f"{on or 'anywhere'}:{obj}:{do}", f"{name(acts[0])}: {each}", [s for a in acts for s in a["states"]], acts)

    # One gesture that works in several views and not in the pane beside them is one finding, naming each view.
    alone: Dict[tuple, Dict[str, Any]] = {}
    for a in live:
        if not a["object"] or not a["in"]:
            continue
        for on in dict.fromkeys(b["in"] for b in v["actions"] if b["in"] and b["in"] != a["in"] and _key(b["object"]) == _key(a["object"])):
            both = [s for s in a["states"] if on in under[s].values()]
            twin = same.get((on, _key(a["object"]), _key(a["do"])), [])
            dead = [b for b in twin if b["dead"] and set(b["states"]) & set(both)]
            for b in dead:
                g = alone.setdefault((on, _key(a["object"]), _key(a["do"]), _key(a["does"]), reason("one-pane-only", [a, b])), {"in": [], "at": [], "acts": []})
                g["in"] += [titles[a["in"]]] if titles[a["in"]] not in g["in"] else []
                g["at"] += [s for s in both if s in b["states"]]
                g["acts"] += [a, b]
            if both and not twin and a["gesture"] == "right-click" and (on, _key(a["object"])) not in asked:
                asked.add((on, _key(a["object"])))
                lacks(f"{a['do']} on {a['object']} in {titles[on]}: what it does there (does: nothing, when nothing happens); {titles[a['in']]} has it")
    for (on, obj, do, does_, _), g in alone.items():
        a = g["acts"][0]
        add("one-pane-only", f"{on}:{obj}:{do}:{does_}", f"{a['do']} on {a['object']}: {a['does']} in {' and '.join(g['in'])}, nothing in {titles[on]} beside {'it' if len(g['in']) == 1 else 'them'}", g["at"], g["acts"])
    rank = list(FINDINGS)
    return sorted(found.values(), key=lambda f: rank.index(f["rule"])), unsaid


def _routes(v: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Every way to one result on one object, compared on facts. Several ways to one result are a choice the app gives
    people, so they are never a finding; what differs is where each works, whether the screen says so, and whether its
    gesture always means the same thing.
    """
    clash = {aid for f in v["findings"] if f["rule"] in ("two-results", "unclear-result") for aid in f["actions"]}
    by: Dict[tuple, List[Dict[str, Any]]] = {}
    for a in v["actions"]:
        if not a["dead"]:
            by.setdefault((_key(a["object"]), _key(a["does"])), []).append(a)
    out = []
    for acts in by.values():
        ways: Dict[tuple, Dict[str, Any]] = {}
        for a in acts:
            w = ways.setdefault(
                (a["in"], _key(a["do"])),
                {"in": a["in"], "do": a["do"], "states": [], "actions": [], "hint": None, "uses_pick": None, "one_meaning": True},
            )
            w["states"] += [s for s in a["states"] if s not in w["states"]]
            w["actions"].append(a["id"])
            w["hint"] = a["hint"] if w["hint"] is None else w["hint"]
            w["uses_pick"] = a["uses_pick"] if w["uses_pick"] is None else w["uses_pick"]
            w["one_meaning"] = w["one_meaning"] and a["id"] not in clash
        if len(ways) > 1:
            out.append({"object": acts[0]["object"], "does": acts[0]["does"], "ways": list(ways.values())})
    return out


# ---- `srcly journeys show` --------------------------------------------------------------------------------


def _finding_lines(v: Dict[str, Any]) -> List[str]:
    return [f"  {f['rule']:<16} {f['text']}" for f in v["findings"] if not f["meant"]]


def headline(v: Dict[str, Any]) -> str:
    """"13 states, 19 actions · 9 findings, 1 intended, 2 facts not said"."""
    n = lambda k, one: f"{k} {one}{'' if k == 1 else 's'}"  # noqa: E731
    live = sum(1 for f in v["findings"] if not f["meant"])
    text = f"{n(len(v['states']), 'state')}, {n(len(v['actions']), 'action')} · {n(live, 'finding')}"
    if len(v["findings"]) > live:
        text += f", {len(v['findings']) - live} intended"
    return text + (f", {n(len(v['unsaid']), 'fact')} not said" if v["unsaid"] else "")


def render_summary(v: Dict[str, Any]) -> List[str]:
    """The lines ``show`` prints for the whole map: the counts and each open finding."""
    return [f"VIEWPORT, what is on screen together: {headline(v)} (--viewport lists every state, action and route)", *_finding_lines(v)]


def render(m: Dict[str, Any]) -> str:
    """``show --viewport``: the findings first, then the states, the routes and the actions they come from."""
    v = m.get("viewport")
    if not v:
        return f"{m['file']} has no viewport block. It is optional: for a dense app, where a click changes some of the panes and the rest stay (docs/journeys/README.md, A whole viewport)."
    titles = {s["id"]: s["title"] for s in m["surfaces"]}
    states = {s["id"]: s for s in v["states"]}
    where = lambda sid: titles[sid] if sid else "anywhere"  # noqa: E731
    out = [f"{m['title']} · viewport{' at ' + v['window'] if v['window'] else ''}: {headline(v)}", "", "FINDINGS, worked out from the facts below; they never change a path's odds"]
    out += _finding_lines(v) or ["  none"]
    out += controls_mod.render(v, titles)
    closed = [f for f in v["findings"] if f["meant"]]
    if closed:
        out += ["", "INTENDED, each closed by its reason"] + [f"  {f['rule']:<16} {f['text']} — {f['meant']}" for f in closed]
    if v["unsaid"]:
        out += ["", "NOT SAID, facts to look up in the app; none is a finding"] + [f"  {t}" for t in v["unsaid"]]
    if v["routes"]:
        out += ["", "ROUTES, several ways to one result; a choice the app gives, never a finding"]
        for r in v["routes"]:
            out.append(f"  {r['does']}{' · ' + r['object'] if r['object'] else ''}")
            for w in r["ways"]:
                facts = [f"works in {len(w['states'])} of {len(states)} states"]
                facts.append({None: "hint not said", False: "no hint"}.get(w["hint"], "hinted" if w["hint"] is True else f"hint: {w['hint']}"))
                if w["uses_pick"] is not None:
                    facts.append("uses the pick" if w["uses_pick"] else "ignores the pick")
                facts.append("one meaning" if w["one_meaning"] else "means other things elsewhere")
                out.append(f"    {w['do']} in {where(w['in'])}: {', '.join(facts)}")
    out += ["", "STATES"]
    for s in v["states"]:
        shows = ", ".join(f"{p['id']}: {titles[s['shows'][p['id']]]}" for p in v["panes"] if p["id"] in s["shows"])
        out.append(f"  {s['id']:<16} {s['title']}{' (from ' + s['from'] + ')' if s['from'] else ''} · {shows}" + (f" · picked: {s['pick']}" if s["pick"] else ""))
    out += ["", "ACTIONS"]
    for a in v["actions"]:
        line = f"  {a['id']:<5} {where(a['in'])}: {a['do']}{' ' + a['object'] if a['object'] else ''} → {a['does']}"
        line += f" → {states[a['to']]['title']}" if a["to"] else ""
        line += f" · back: {a['back'] or 'none'}" if a["back"] is not None else ""
        out.append(line + f" · in {', '.join(a['states'])}" + (" · cited code changed" if a["stale"] else ""))
    return "\n".join(out)
