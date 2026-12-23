"""
Proposals: what a map could become, one file each, beside the map that holds today.

A proposal file sits in a folder named for its map (``docs/journeys/srcly-ui.yaml`` →
``docs/journeys/srcly-ui/<proposal>.yaml``). It has a ``proposal:`` title, a ``summary``, the map gaps it
``closes``, the screens it adds (``surfaces``, each with an ``effort``), the moves it adds (``transitions``),
``paths`` keyed by scenario ID, and optionally ``uses: [<other proposal>]`` to stand on another proposal's screens
and moves. Everything in the file is proposed, so nothing in it needs ``status: proposed``. ``touches: [<capability>]``
and ``concepts: [<file>::<symbol>]`` name the code the change reaches; ``measure`` sizes it from the code
(``footprint.measure``), beside the guessed screen sizes.

An older map that still holds proposed screens, moves and paths inline loads them as one proposal, "In the map"
(``in-map``), and the check hints to move them into a file.

The view and the CLI look at one *selection* at a time: ``today`` (the base map alone), one proposal (with the
screens and moves of the proposals it uses, but only its own paths), or ``all`` (every proposal's screens and moves,
and for each scenario the paths of the proposal whose best path gets the most people there). Every selection is
the same raw union filtered, so each is normalized, checked and analysed by the same code as a single-file map.
"""

from __future__ import annotations

import copy
import difflib
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import yaml

from app.services import journeys_digest as digest
from app.services import journeys_lint as lint

INLINE = "in-map"
INLINE_TITLE = "In the map"
TODAY = "today"
ALL = "all"
TAG = "_proposal"

# The top-level fields a proposal file may have.
FIELDS = {"proposal", "title", "summary", "closes", "uses", "touches", "concepts", "work", "surfaces", "transitions", "paths", "note"}


def folder(rel: str) -> str:
    """The folder a map's proposal files live in: the map's path without ``.yaml``."""
    return rel.removesuffix(".yaml")


def files(root: Path, rel: str) -> List[Path]:
    """The proposal files beside a map, in name order. Only files with a top-level ``proposal:`` count."""
    d = root / folder(rel)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.yaml")):
        if p.name.endswith(".lock.json"):
            continue
        try:
            head = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if is_proposal_text(head):
            out.append(p)
    return out


def is_proposal_text(text: str) -> bool:
    return any(line.startswith("proposal:") for line in text.splitlines())


def names_code(text: str) -> bool:
    """A proposal file's text names code to measure: a top-level ``touches:`` or ``concepts:``."""
    return any(line.startswith(("touches:", "concepts:")) for line in text.splitlines())


def _work(raw: Any, pid: str, prel: str, problem: Callable[..., None]) -> List[Dict[str, Any]]:
    """
    A proposal's ``work``: sized items that add no screen (a worker, an endpoint, a migration), as
    ``[{id, title, effort}]``. ``effort`` is S, M, L or XL like a surface's; an item without one is unsized.
    """
    from app.services.journeys import _effort

    out: List[Dict[str, Any]] = []
    for item in _as_list(raw):
        if not isinstance(item, dict) or not str(item.get("id") or "").strip():
            problem(pid, f"{prel}: a work item needs an id", code="bad-proposal", severity="error", fix="work:\n  - {id: retry-worker, title: Renewal retry worker, effort: M}")
            continue
        wid = str(item["id"]).strip()
        effort = _effort(item.get("effort"), wid, lambda message, *_a, code, fix=None, **_k: problem(pid, message.replace('surface ', 'work ', 1), code=code, fix=fix))
        out.append({"id": wid, "title": str(item.get("title") or wid), "effort": effort, "proposal": pid})
    return out


def _as_list(value: Any) -> List[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _path_odds(path: Dict[str, Any]) -> Optional[float]:
    """The same odds the analysis gives the path: 0 when a step is blocked or gives a wrong result."""
    return digest.path_odds(_as_list(path.get("steps")))[0]


def gather(root: Path, rel: str, data: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    The raw union of a map and its proposals, with every proposed item tagged ``_proposal: <id>``; the proposals,
    in order (the inline one first); and the problems found while reading the proposal files.
    """
    raw = copy.deepcopy(data)
    problems: List[Dict[str, Any]] = []
    props: List[Dict[str, Any]] = []

    def problem(pid: str, message: str, *, code: str, severity: str = "warning", fix: Optional[str] = None) -> None:
        problems.append({"severity": severity, "code": code, "message": message, "proposal": pid, **({"fix": fix} if fix else {})})

    surfaces = raw.get("surfaces") if isinstance(raw.get("surfaces"), dict) else {}
    raw["surfaces"] = surfaces
    transitions = [t for t in _as_list(raw.get("transitions"))]
    raw["transitions"] = transitions
    scenarios = [s for s in _as_list(raw.get("scenarios"))]
    raw["scenarios"] = scenarios

    # Inline proposed items: screens with status proposed, moves marked proposed or touching one, proposed paths.
    inline_surfaces = [sid for sid, s in surfaces.items() if isinstance(s, dict) and s.get("status") == "proposed"]
    for sid in inline_surfaces:
        surfaces[sid][TAG] = INLINE
    inline_moves = 0
    for t in transitions:
        if not isinstance(t, dict):
            continue
        if t.get("status") == "proposed" or str(t.get("from")) in inline_surfaces or str(t.get("to")) in inline_surfaces:
            t[TAG] = INLINE
            inline_moves += 1
    inline_paths = 0
    for scen in scenarios:
        if not isinstance(scen, dict):
            continue
        for p in _as_list(scen.get("paths")):
            if isinstance(p, dict) and str(p.get("kind") or "") == "proposed":
                p[TAG] = INLINE
                inline_paths += 1
    if inline_surfaces or inline_paths:
        props.append(
            {
                "id": INLINE,
                "title": INLINE_TITLE,
                "summary": "Proposed screens, moves and paths written inside the map itself. Move them into a proposal file to compare them with other proposals.",
                "closes": [],
                "uses": [],
                "touches": [],
                "concepts": [],
                "work": [],
                "file": None,
                "inline": True,
            }
        )
        problems.append(
            {
                "severity": "hint",
                "code": "inline-proposal",
                "message": (
                    f"the map holds {len(inline_surfaces)} proposed screens and {inline_paths} proposed paths inline; "
                    f"they load as one proposal, {INLINE_TITLE!r}"
                ),
                "proposal": INLINE,
                "fix": (
                    f"move them into {folder(rel)}/<name>.yaml with a proposal: title, summary and closes "
                    "(docs/journeys/README.md › Proposals), and drop status: proposed there"
                ),
            }
        )

    scen_by_id = {str(s.get("id")): s for s in scenarios if isinstance(s, dict) and s.get("id") is not None}
    for i, s in enumerate(scenarios):
        if isinstance(s, dict) and s.get("id") is None:
            scen_by_id[f"s{i + 1}"] = s

    for path in files(root, rel):
        pid = path.stem
        prel = path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)
        try:
            text = path.read_text(encoding="utf-8")
            pdata = yaml.safe_load(text)
        except (OSError, yaml.YAMLError) as exc:
            problem(pid, f"{prel}: not valid YAML: {exc}".replace("\n", " "), code="bad-yaml", severity="error")
            continue
        if not isinstance(pdata, dict):
            problem(pid, f"{prel}: a proposal is a YAML mapping", code="bad-yaml", severity="error")
            continue
        for p in lint.repeated_keys(text):
            problem(pid, f"{prel}: {p['message']}", code=p["code"], severity=p["severity"], fix=p["fix"])
        for key in pdata:
            if str(key) not in FIELDS:
                near = difflib.get_close_matches(str(key), sorted(FIELDS), n=1, cutoff=0.6)
                problem(
                    pid,
                    f"{prel}: {key!r} is not a proposal field" + (f"; did you mean {near[0]!r}?" if near else ""),
                    code="unknown-field",
                    fix=f"known proposal fields: {', '.join(sorted(FIELDS))}",
                )
        meta = {
            "id": pid,
            "title": str(pdata.get("proposal") or pdata.get("title") or pid),
            "summary": pdata.get("summary"),
            "closes": [str(g) for g in _as_list(pdata.get("closes"))],
            "uses": [str(u) for u in _as_list(pdata.get("uses"))],
            "touches": [str(c).strip() for c in _as_list(pdata.get("touches")) if str(c).strip()],
            "concepts": [str(c).strip() for c in _as_list(pdata.get("concepts")) if str(c).strip()],
            "work": _work(pdata.get("work"), pid, prel, problem),
            "file": prel,
            "inline": False,
        }
        props.append(meta)
        psurf = pdata.get("surfaces") or {}
        if not isinstance(psurf, dict):
            problem(pid, f"{prel}: surfaces must be a mapping of id → surface", code="bad-proposal", severity="error")
            psurf = {}
        for sid, s in psurf.items():
            sid = str(sid)
            if sid in surfaces and surfaces[sid].get(TAG) != pid:
                owner = surfaces[sid].get(TAG)
                problem(
                    pid,
                    f"{prel}: surface {sid!r} is already {'in proposal ' + repr(owner) if owner else 'on the map'}; a proposal adds screens",
                    code="duplicate-surface",
                    severity="error",
                    fix=f"rename it, or stand on the existing one{' with uses: [' + owner + ']' if owner else ''}",
                )
                continue
            s = dict(s) if isinstance(s, dict) else {"title": str(s)}
            s.setdefault("status", "proposed")
            s[TAG] = pid
            surfaces[sid] = s
        for t in _as_list(pdata.get("transitions")):
            if isinstance(t, dict):
                t = dict(t)
                t.setdefault("status", "proposed")
                t[TAG] = pid
            transitions.append(t)
        ppaths = pdata.get("paths") or {}
        if not isinstance(ppaths, dict):
            problem(pid, f"{prel}: paths must be a mapping of scenario id → path or list of paths", code="bad-proposal", severity="error")
            ppaths = {}
        for scid, plist in ppaths.items():
            scid = str(scid)
            scen = scen_by_id.get(scid)
            if scen is None:
                problem(
                    pid,
                    f"{prel}: paths names scenario {scid!r}, which the map does not have",
                    code="unknown-scenario",
                    fix=(f"did you mean {m[0]!r}?" if (m := difflib.get_close_matches(scid, sorted(scen_by_id), n=1, cutoff=0.5)) else f"scenarios: {', '.join(sorted(scen_by_id))}"),
                )
                continue
            existing = _as_list(scen.get("paths"))
            for j, p in enumerate(_as_list(plist)):
                if not isinstance(p, dict):
                    continue
                p = dict(p)
                p["kind"] = "proposed"
                p["id"] = f"{pid}-{p['id']}" if p.get("id") else f"{pid}-{scid}-{j + 1}"
                p.setdefault("name", meta["title"])
                p[TAG] = pid
                existing.append(p)
            scen["paths"] = existing

    # A proposal others stand on comes before them, so the picker and the Proposals page read foundation first.
    depth = {p["id"]: len(closure(p["id"], props)) for p in props}
    props.sort(key=lambda p: (not p["inline"], depth[p["id"]], p["id"]))
    ids = {p["id"] for p in props}
    gap_titles = [str(g.get("title")) for g in _as_list(data.get("gaps")) if isinstance(g, dict) and g.get("title")]
    gap_titles += [str(g) for g in _as_list(data.get("gaps")) if isinstance(g, str)]
    for c in cycles(props):
        cyc, rest = c["path"], [x for x in c["members"] if x not in c["path"]]
        problem(
            cyc[0],
            f"uses form a cycle: {' → '.join(cyc + [cyc[0]])}{' (with ' + ', '.join(rest) + ')' if rest else ''}; none of them can be built first",
            code="uses-cycle",
            severity="error",
            fix=f"remove {cyc[0]!r} from the uses of {cyc[-1]!r}, or merge the proposals",
        )
    # A work item belongs to one proposal; another that needs it uses that one, so the item is counted once.
    owner: Dict[str, str] = {}
    for p in props:
        for w in p["work"]:
            first = owner.setdefault(w["id"], p["id"])
            if first != p["id"] and first not in closure(p["id"], props) and p["id"] not in closure(first, props):
                problem(
                    p["id"],
                    f"{p['file']}: work {w['id']!r} is also in proposal {first!r}, and neither uses the other, so it would be counted twice",
                    code="shared-work",
                    severity="error",
                    fix=f"keep {w['id']!r} in one proposal and add it to the other's uses, or move it to a proposal both use",
                )
    for p in props:
        for u in p["uses"]:
            if u not in ids:
                problem(
                    p["id"],
                    f"{p['file']}: uses {u!r}, which is not another proposal of this map",
                    code="unknown-proposal",
                    fix=f"proposals: {', '.join(sorted(ids - {p['id']})) or 'none yet'}",
                )
        for g in p["closes"]:
            if gap_titles and g not in gap_titles:
                near = difflib.get_close_matches(g, gap_titles, n=1, cutoff=0.4)
                problem(
                    p["id"],
                    f"{p['file']}: closes {g!r}, which the map's gaps do not list",
                    code="gap-name",
                    severity="warning",
                    fix=f"use the map's title: {near[0]!r}" if near else "gaps:\n  - {title: <the gap>, detail: <what is missing>}",
                )
    return raw, props, problems


def measure(root: Path, props: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Each proposal's measured footprint, set as ``measured`` on its entry in ``props``: what its own ``touches`` and
    ``concepts`` reach (``own``) and, when it uses other proposals, what they reach together (``with_uses``). Returns
    the footprint of every proposal together (for All) and the problems: a capability or concept srcly cannot find.
    A proposal that names neither gets ``measured: None``; a map whose proposals name none costs nothing to load.
    """
    for p in props:
        p["measured"] = None
    if not any(p["touches"] or p["concepts"] for p in props):
        return None, []
    from app.services import affected, footprint
    from app.services.capabilities.check import eligible_sizes

    # The scan, the symbol index and the capability map all name files from the real Git root: a symlinked path or
    # a folder below the root would mix two frames of paths.
    root = root.resolve()
    top, _ = affected.git_root(root, [])
    if top != root:
        return None, [
            {
                "severity": "warning",
                "code": "footprint-root",
                "message": f"{p['file']}: touches and concepts are measured only on the repository root ({top}), not on {root}",
                "proposal": p["id"],
                "fix": f"run srcly on {top}, or leave touches and concepts out",
            }
            for p in props
            if p["touches"] or p["concepts"]
        ]

    sizes = eligible_sizes(root)
    cmap = affected.load_map(root)
    idx = footprint.index(root) if any(p["concepts"] for p in props) else None
    problems: List[Dict[str, Any]] = []
    # Every set below is a subset of every proposal's files together: read the test imports once, for all of them.
    every = footprint.measure(root, *_named(props), idx=idx, sizes=sizes, cmap=cmap)
    imported = affected.importers(root, every["total"]["files"] + sorted({f for r in every["symbols"] for f in r["test_files"]}))

    def fp(concepts: List[str], touches: List[str]) -> Dict[str, Any]:
        return footprint.measure(root, list(dict.fromkeys(concepts)), list(dict.fromkeys(touches)), idx=idx, sizes=sizes, cmap=cmap, imported=imported)

    for p in props:
        if not (p["touches"] or p["concepts"]):
            continue
        own = fp(p["concepts"], p["touches"])
        for r in own["symbols"]:
            if not r["found"]:
                near = f"did you mean {r['suggestions'][0]}?" if r["suggestions"] else "concepts: [<file>::<symbol>]   # a declaration in the repo"
                problems.append({"severity": "warning", "code": "unknown-concept", "message": f"{p['file']}: concept {r['query']!r} is not a declaration srcly finds", "proposal": p["id"], "fix": near})
            elif len(r["declarations"]) > 1:
                ids = ", ".join(d["id"].replace("#", "::", 1) for d in r["declarations"][:4])
                problems.append({"severity": "warning", "code": "ambiguous-concept", "message": f"{p['file']}: concept {r['query']!r} matches {len(r['declarations'])} declarations; all are measured", "proposal": p["id"], "fix": f"name one as <file>::<symbol>: {ids}"})
        for r in own["capabilities"]:
            if not r["found"]:
                fix = f"did you mean {r['suggestions'][0]!r}?" if r.get("suggestions") else ("add docs/capabilities first" if not r.get("map") else "touches: [<capability id>]   # an id from docs/capabilities")
                problems.append({"severity": "warning", "code": "unknown-capability", "message": f"{p['file']}: touches {r['id']!r}, which docs/capabilities does not have", "proposal": p["id"], "fix": fix})
        p["measured"] = {"own": compact(own, sizes), "with_uses": None}
    for p in props:
        within = [q for q in props if q["id"] in closure(p["id"], props)]
        # Only when a proposal it uses names code of its own; otherwise the sum is its own footprint again.
        if any(q["touches"] or q["concepts"] for q in within if q["id"] != p["id"]):
            both = fp(*_named(within))
            p["measured"] = {"own": (p["measured"] or {}).get("own"), "with_uses": compact(both, sizes)}
    return {"own": compact(fp(*_named(props)), sizes), "with_uses": None}, problems


def _named(props: List[Dict[str, Any]]) -> Tuple[List[str], List[str]]:
    """The concepts and capabilities ``props`` name together, each once."""
    return list(dict.fromkeys(c for q in props for c in q["concepts"])), list(dict.fromkeys(t for q in props for t in q["touches"]))


def compact(fp: Dict[str, Any], sizes: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """A footprint as the view and ``show`` read it: counts, each file's LOC, and the capabilities and concepts."""
    t = fp["total"]
    return {
        "files": len(t["files"]),
        "loc": t["loc"],
        "complexity": t["complexity"],
        "unmeasured": len(t["unmeasured"]),
        "tests": len(t["tests"]),
        "capabilities": [c["id"] for c in t["capabilities"]],
        "capability_count": t["capability_count"],
        "concepts": [{"query": r["query"], "found": r["found"], "files": len(r["files"]), "loc": r.get("loc")} for r in fp["symbols"]],
        "touches": [{"id": r["id"], "found": r["found"], "files": len(r.get("files", [])), "loc": r.get("loc")} for r in fp["capabilities"]],
        "binder": fp.get("binder"),
        "binder_reason": fp.get("binderReason"),
        # Each file's LOC (None: the scan does not measure it), so a build order can add files without counting one twice.
        "file_loc": {f: (sizes[f]["loc"] if f in sizes else None) for f in t["files"]},
    }


def closure(pid: str, props: List[Dict[str, Any]]) -> Set[str]:
    """A proposal and every proposal it uses, directly or through another."""
    by_id = {p["id"]: p for p in props}
    out: Set[str] = set()
    todo = [pid]
    while todo:
        x = todo.pop()
        if x in out or x not in by_id:
            continue
        out.add(x)
        todo.extend(by_id[x]["uses"])
    return out


def cycles(props: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Each group of proposals that use each other, once: ``members`` (every proposal in a cycle of ``uses`` with the
    others, sorted) and ``path``, one cycle through them in the order they use each other (a proposal that uses
    itself is a cycle of one). Proposals that only use a cycle are not members.
    """
    ids = [p["id"] for p in props]
    uses = {p["id"]: [u for u in p["uses"] if u in ids] for p in props}
    reach = {i: closure(i, props) for i in ids}
    out: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for i in ids:
        if i in seen or not any(i in reach[u] for u in uses[i]):
            continue
        members = {j for j in reach[i] if i in reach[j]}
        # The shortest walk along uses from i back to i, so the message names real edges.
        back: Dict[str, Optional[str]] = {i: None}
        queue, end = [i], i
        while queue:
            x = queue.pop(0)
            if i in uses[x]:
                end = x
                break
            for u in uses[x]:
                if u in members and u not in back:
                    back[u] = x
                    queue.append(u)
        cyc: List[str] = []
        at: Optional[str] = end
        while at is not None:
            cyc.append(at)
            at = back[at]
        seen |= members
        out.append({"path": cyc[::-1], "members": sorted(members)})
    return out


def build_order(props: List[Dict[str, Any]], rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    The proposals in the order they can be built: each after every proposal it uses (a topological order, foundation
    first, ties in the picker's order). Each step has its own screens' size, the running total, and the points its
    rows say it adds on its own. A cycle of ``uses`` cannot be ordered: its members come last, marked ``cycle``,
    and the proposals that use one only through others come after them with ``blocked_by``, the members they wait on.
    """
    by_row = {r["id"]: r for r in rows}
    ids = [p["id"] for p in props]
    uses = {p["id"]: [u for u in p["uses"] if u in ids and u != p["id"]] for p in props}
    placed: List[str] = []
    while len(placed) < len(ids):
        ready = next((i for i in ids if i not in placed and all(u in placed for u in uses[i])), None)
        if ready is None:
            break
        placed.append(ready)
    out: List[Dict[str, Any]] = []
    total = 0
    reached: Dict[str, Optional[int]] = {}
    seen = False

    def reached_loc() -> Optional[int]:
        sized = [v for v in reached.values() if v is not None]
        return sum(sized) if sized else (0 if not reached else None)

    in_cycle = {x for c in cycles(props) for x in c["members"]}
    waiting = [i for i in ids if i not in placed and i not in in_cycle]
    for i in placed + [i for i in ids if i in in_cycle and i not in placed] + waiting:
        r = by_row.get(i) or {}
        own = r.get("surfaces") or []
        work = r.get("work_own") or []
        units = sum(x["effort"]["units"] for x in [*own, *work] if x.get("effort"))
        total += units
        own_fp = (r.get("measured") or {}).get("own")
        if own_fp:
            seen = True
            reached.update(own_fp["file_loc"])
        out.append(
            {
                "proposal": i,
                "title": r.get("title", i),
                "uses": uses[i],
                "screens": [{"id": s["id"], "title": s["title"], "size": (s.get("effort") or {}).get("size")} for s in own],
                "work": [{"id": w["id"], "title": w["title"], "size": (w.get("effort") or {}).get("size")} for w in work],
                "units": units,
                "unsized": [x["id"] for x in [*own, *work] if not x.get("effort")],
                "total_units": total,
                "points": r.get("points", 0),
                "cycle": i in in_cycle,
                # The cycle members it waits on, directly or through another proposal; [] when it can be built.
                "blocked_by": sorted(closure(i, props) & in_cycle) if i in waiting else [],
                # What its own touches and concepts reach, and the code files every proposal so far reaches together.
                "measured": own_fp,
                # All None until a step so far is measured: not measured is never 0.
                "reached_files": len(reached) if seen else None,
                # None also when no file reached has a size.
                "reached_loc": reached_loc() if seen else None,
                "reached_unmeasured": sum(1 for v in reached.values() if v is None) if seen else None,
            }
        )
    return out


def _user(path: Dict[str, Any]) -> str:
    return digest.POWER if str(path.get("user") or "").strip().lower() == digest.POWER else digest.REGULAR


def pick(raw: Dict[str, Any], structure: Set[str], paths: Dict[str, Set[Tuple[str, str]]] | Set[str]) -> Dict[str, Any]:
    """
    The raw map for one selection: today's items, the screens and moves of the proposals in ``structure``, and the
    proposed paths of the proposals in ``paths`` (a set for every scenario, or a mapping scenario id → a set of
    ``(user, proposal)``).
    """
    out = dict(raw)
    out["surfaces"] = {sid: s for sid, s in raw["surfaces"].items() if not isinstance(s, dict) or s.get(TAG) in (None, *structure)}
    out["transitions"] = [t for t in raw["transitions"] if not isinstance(t, dict) or t.get(TAG) in (None, *structure)]
    scenarios = []
    for i, s in enumerate(raw["scenarios"]):
        if not isinstance(s, dict):
            scenarios.append(s)
            continue
        sid = str(s.get("id") or f"s{i + 1}")
        keep = paths.get(sid, set()) if isinstance(paths, dict) else {(user, pid) for user in (digest.REGULAR, digest.POWER) for pid in paths}
        s = dict(s)
        s["paths"] = [p for p in _as_list(s.get("paths")) if not isinstance(p, dict) or p.get(TAG) is None or (_user(p), p[TAG]) in keep]
        scenarios.append(s)
    out["scenarios"] = scenarios
    return out


def best_per_scenario(raw: Dict[str, Any], props: List[Dict[str, Any]]) -> Dict[str, Set[Tuple[str, str]]]:
    """
    For All: each scenario keeps the regular paths of the one proposal whose best path gets the most people there, and
    the power paths of the one that does the most for power users. The two may be different proposals.
    """
    order = {p["id"]: i for i, p in enumerate(props)}
    out: Dict[str, Set[Tuple[str, str]]] = {}
    for i, s in enumerate(raw["scenarios"]):
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id") or f"s{i + 1}")
        best: Dict[str, Tuple[tuple, str]] = {}
        for p in _as_list(s.get("paths")):
            if not isinstance(p, dict) or p.get(TAG) is None:
                continue
            odds = _path_odds(p)
            user = _user(p)
            # At the same odds a power user takes the shorter path.
            steps = len(_as_list(p.get("steps"))) if user == digest.POWER else 0
            key = (odds if odds is not None else -1.0, -steps, -order.get(p[TAG], 0))
            if user not in best or key > best[user][0]:
                best[user] = (key, p[TAG])
        out[sid] = {(user, pid) for user, (_, pid) in best.items()}
    return out


def selection(raw: Dict[str, Any], props: List[Dict[str, Any]], sel: str) -> Dict[str, Any]:
    """
    The raw map for ``today``, one proposal's id, or ``all``. ``_closures`` gives each proposal with every proposal it
    uses, so a scenario's decision can count what must be built before its path works.
    """
    if sel == TODAY:
        out = pick(raw, set(), set())
    elif sel == ALL:
        out = pick(raw, {p["id"] for p in props}, best_per_scenario(raw, props))
    else:
        out = pick(raw, closure(sel, props), {sel})
    out["_closures"] = {p["id"]: sorted(closure(p["id"], props)) for p in props}
    return out


def resolve(sel: Optional[str], props: List[Dict[str, Any]]) -> str:
    """The selection a request names, or All when it names none (or one this map does not have)."""
    ids = {p["id"] for p in props}
    if sel in (TODAY, ALL) or sel in ids:
        return str(sel)
    return ALL if props else TODAY


def summarize(meta: Dict[str, Any], m: Dict[str, Any], props: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    One row of the Proposals page from a selection's loaded map: what the proposal adds, which scenarios it lifts and
    by how much, what it costs, and points per unit of work. Lifts are against the best path today.
    """
    a = m["analysis"]
    own = [s for s in m["surfaces"] if s.get("proposal") == meta["id"]] if meta["id"] != ALL else [s for s in m["surfaces"] if s.get("proposal")]
    lifted = []
    covered = 0
    for s in a["scenarios"]:
        if not s.get("best_proposed"):
            continue
        covered += 1
        paths = {p["id"]: p for p in s["paths"]}
        lifted.append(
            {
                "scenario": s["id"],
                "lift": s["lift"],
                "today": (paths.get(s["best_today"] or "") or {}).get("odds"),
                "proposed": (paths.get(s["best_proposed"]) or {}).get("odds"),
                "today_outcome": s.get("today_outcome"),
                "proposed_outcome": s.get("proposed_outcome"),
                "path": s["best_proposed"],
                "verdict": (s.get("decision") or {}).get("verdict"),
            }
        )
    points = sum(max(x["lift"] or 0, 0) for x in lifted) * 100
    # Cost is every new screen of the proposal and of every proposal it uses, directly or through another: all must
    # be built before its paths work, whether or not a path stands on each one.
    within = {p["id"] for p in props} if meta["id"] == ALL else closure(meta["id"], props)
    need = [s for s in m["surfaces"] if s.get("proposal") in within]
    stood = {b["surface"] for b in a["build"]}
    # Work items of the same proposals, each counted once however many branches of uses reach it.
    work = list({w["id"]: w for p in props if p["id"] in within for w in p.get("work") or []}.values())
    units = sum(x["effort"]["units"] for x in [*need, *work] if x.get("effort"))
    unsized = [x["id"] for x in [*need, *work] if not x.get("effort")]
    titles = {p["id"]: p["title"] for p in props}
    counts: Dict[str, int] = {}
    for p in m.get("own_problems", []):
        counts[p["severity"]] = counts.get(p["severity"], 0) + 1
    return {
        **{k: meta.get(k) for k in ("id", "title", "summary", "closes", "uses", "touches", "concepts", "file", "inline", "measured")},
        "uses_titles": [titles.get(u, u) for u in meta.get("uses") or []],
        "surfaces": [{"id": s["id"], "title": s["title"], "effort": s.get("effort")} for s in own],
        "moves": sum(1 for t in m["transitions"] if t.get("proposal") == meta["id"] or (meta["id"] == ALL and t.get("proposal"))),
        "scenarios": lifted,
        "covered": covered,
        # The scenarios it makes better for a power user, by odds or by steps; points count regular users only.
        "power": [{"scenario": s["id"], "path": s["power"]["proposed"], "text": s["power"]["text"]} for s in a["scenarios"] if (s["power"] or {}).get("better")],
        "lifted": sum(1 for x in lifted if (x["lift"] or 0) > 0),
        "points": round(points, 1),
        # Every screen it needs built: its own, then those of the proposals it uses; ``stood`` when one of its paths stands on it.
        "build": [
            {"surface": s["id"], "title": s["title"], "effort": s.get("effort"), "own": s.get("proposal") == meta["id"], "proposal": s.get("proposal"), "stood": s["id"] in stood}
            for s in sorted(need, key=lambda s: s.get("proposal") != meta["id"])
        ],
        "work": [{**w, "own": w["proposal"] == meta["id"]} for w in sorted(work, key=lambda w: w["proposal"] != meta["id"])],
        "work_own": [w for w in work if w["proposal"] == meta["id"]],
        "units": units,
        "unsized": unsized,
        "value": round(points / units, 1) if units and not unsized else None,
        "problems": counts,
    }
