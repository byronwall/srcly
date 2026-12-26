"""
User flow maps ("journeys"): an app's surfaces, the moves between them, and scenarios walked step by step.

A map is one schema v0 YAML file (``docs/intent/user-flow-maps/shape-brief.md``). Srcly lists the maps in
``docs/journeys/*.yaml`` and opens any other ``.yaml`` file in the repo by path, so a throwaway map works too.
Surfaces are their own nodes: a surface names capability IDs and files and claims no LOC
(``docs/intent/user-flow-maps/srcly-integration.md``).

Freshness: ``<map>.lock.json`` beside the map records the SHA-256 of each linked file when the map was last
stamped as reviewed. A linked file whose hash changed since then means the map needs review. The check never
edits the map; only ``stamp`` writes the lock.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml

from app.services.capabilities import model as cap_model
from app.services.capabilities.summaries import content_hash, read_bytes
from app.services import journeys_cite as cite_mod
from app.services import journeys_digest as digest
from app.services import journeys_drift as drift_mod
from app.services import journeys_gestures as gestures_mod
from app.services import journeys_lint as lint
from app.services import journeys_proposals as proposals_mod
from app.services import journeys_viewport as viewport_mod

MAP_DIR = "docs/journeys"
LOCK_SUFFIX = ".lock.json"
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml"}

# The verbs a step may use when the map names none of its own: what the person does, from cheap to costly.
DEFAULT_VERBS = {
    "Click": "act",
    "Type": "act",
    "Hover": "act",
    "Drag": "act",
    "Scroll": "act",
    "Step": "act",
    "Ask": "agent",
    "Read": "look",
    "Scan": "look",
    "Recall": "think",
    "Work out": "think",
    "Decide": "think",
}


# The skill's verb kinds, as the view's families.
VERB_KIND_ALIASES = {"ask": "agent", "read": "look"}


class MapError(ValueError):
    """A map file that cannot be opened: outside the repo, not YAML, not a mapping."""


def _rel(root: Path, rel: str) -> str:
    """A map path as given on the command line: an absolute path inside the repo becomes repo-relative."""
    p = Path(rel)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return rel
    return rel


def _rel_ok(root: Path, rel: str) -> Optional[Path]:
    """The file for a repo-relative path, or None when it resolves outside ``root`` or does not exist."""
    try:
        path = (root / rel).resolve()
    except OSError:
        return None
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        return None
    return path


def results_path(rel: str) -> str:
    """``<map>.results.json``: each expectation's last recorded test result, beside the map."""
    return str(Path(rel).with_suffix("")) + ".results.json"


def lock_path(rel: str) -> str:
    return rel.removesuffix(".yaml") + LOCK_SUFFIX


# Maps outside docs/journeys are found by shape: a YAML file under docs/ with top-level surfaces and transitions.
_MAP_SHAPE = (re.compile(r"^surfaces:", re.M), re.compile(r"^transitions:", re.M))
_SCAN_LIMIT = 2000


def find_maps(root: Path) -> List[str]:
    """Repo-relative map files: ``docs/journeys/*.yaml`` first, then any other map-shaped YAML under ``docs/``."""
    out: List[str] = []
    folder = root / MAP_DIR
    if folder.is_dir():
        out.extend(f"{MAP_DIR}/{p.name}" for p in sorted(folder.glob("*.yaml")))
    docs = root / "docs"
    if docs.is_dir():
        seen = 0
        for p in sorted(docs.rglob("*.yaml")):
            seen += 1
            if seen > _SCAN_LIMIT:
                break
            rel = p.relative_to(root).as_posix()
            if rel.startswith(f"{MAP_DIR}/") or rel.startswith(f"{cap_model.AREA_DIR}/"):
                continue
            try:
                head = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            # A proposal file has surfaces and transitions too; it belongs to the map beside its folder.
            if all(rx.search(head) for rx in _MAP_SHAPE) and not proposals_mod.is_proposal_text(head):
                out.append(rel)
    return out


def list_maps(root: Path) -> List[Dict[str, Any]]:
    """
    Every map srcly can find (``find_maps``): file, folder, title, counts, problems and freshness. No map is
    measured for the list, so its problem count has the footprint warnings only once the map was opened.
    """
    out: List[Dict[str, Any]] = []
    for rel in find_maps(root):
        entry: Dict[str, Any] = {"file": rel, "folder": rel.rsplit("/", 1)[0]}
        try:
            m = load(root, rel, measure=False)
        except MapError as exc:
            out.append({**entry, "title": rel.rsplit("/", 1)[-1], "error": str(exc)})
            continue
        out.append(
            {
                **entry,
                "map": m["map"],
                "title": m["title"],
                "surfaces": len(m["surfaces"]),
                "scenarios": len(m["scenarios"]),
                "problems": len(m["problems"]),
                "proposals": sum(1 for p in m["proposals"] if p["id"] != proposals_mod.ALL),
                "freshness": {k: m["freshness"][k] for k in ("status", "counts")},
            }
        )
    return out


def version(root: Path, rel: str) -> str:
    """
    A cheap token that changes when the map, its lock or any linked file changes (modification times only), so
    an open view's stream can send it and the view reloads the map only when something moved.
    """
    path = _rel_ok(root, rel)
    if path is None:
        raise MapError(f"{rel}: not a file in this repo")
    parts = [str(path.stat().st_mtime_ns)]
    lock = _rel_ok(root, lock_path(rel))
    parts.append(str(lock.stat().st_mtime_ns) if lock else "-")
    results = _rel_ok(root, results_path(rel))
    parts.append(str(results.stat().st_mtime_ns) if results else "-")
    # Drift lists the commits since the stamp, and a recorded test result goes stale on a new commit, so a commit
    # moves the map even when no file time does.
    if lock or results:
        parts.append(drift_mod.head(root) or "-")
    # A proposal file beside the map changes what the view shows too, as does adding or removing one.
    measured = False
    sources = [path]
    for p in proposals_mod.files(root, rel):
        parts.append(f"{p.name}:{p.stat().st_mtime_ns}")
        sources.append(p)
        measured = measured or proposals_mod.names_code(p.read_text(encoding="utf-8", errors="replace"))
    for f in sorted({f for src in sources for f in _linked_cache(src)}):
        target = _rel_ok(root, f)
        parts.append(str(target.stat().st_mtime_ns) if target else "-")
    # Capability IDs resolve against the capability map, and a measured proposal reads its claims.
    for p in sorted((root / cap_model.AREA_DIR).glob("*.yaml")):
        parts.append(f"{p.name}:{p.stat().st_mtime_ns}")
    # A proposal that names code is measured from the code: anything that rebuilds the symbol index (a new caller,
    # a retargeted tsconfig alias) moves it too.
    if measured:
        from app.services.symbols.index import inputs, read_stamps

        parts.append(repr(inputs(root, "checker")[1]))
        parts.append(repr(read_stamps(root, "checker")))
    return content_hash("|".join(parts).encode("utf-8"))[:16]


_LINKED: Dict[str, Any] = {}


def _linked_cache(path: Path) -> List[str]:
    """
    The files a map or proposal file reads: each surface's ``files`` and each step's ``cite`` file. Re-read only when
    the file's own mtime changes.
    """
    key = str(path)
    mtime = path.stat().st_mtime_ns
    hit = _LINKED.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        data = None
    files: List[str] = []
    if isinstance(data, dict) and isinstance(data.get("surfaces"), dict):
        for raw in data["surfaces"].values():
            if isinstance(raw, dict):
                files.extend(str(f) for f in _as_list(raw.get("files")))
    todo: List[Any] = [data]
    while todo:
        node = todo.pop()
        if isinstance(node, dict):
            files.extend(c.partition(cite_mod.SEP)[0].strip() for c in cite_mod.parse(node.get("cite")))
            # An expectation's test: editing it makes its recorded result stale.
            if isinstance(node.get("test"), str):
                files.append(node["test"].partition(cite_mod.SEP)[0].strip())
                if isinstance(node.get("fixture"), str):
                    files.append(node["fixture"].strip())
            todo.extend(node.values())
        elif isinstance(node, list):
            todo.extend(node)
    _LINKED[key] = (mtime, sorted(set(f for f in files if f)))
    return _LINKED[key][1]


def file_index(root: Path) -> Dict[str, List[Dict[str, Any]]]:
    """Each linked file → the maps and surfaces that name it, with how many scenario steps stand on the surface."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for rel in find_maps(root):
        try:
            m = load(root, rel)
        except MapError:
            continue
        steps: Dict[str, int] = {}
        for scen in m["scenarios"]:
            for p in scen["paths"]:
                for st in p["steps"]:
                    if st.get("at"):
                        steps[str(st["at"])] = steps.get(str(st["at"]), 0) + 1
        states = {f["path"]: f["state"] for f in m["freshness"]["files"]}
        for s in m["surfaces"]:
            for f in s["files"]:
                out.setdefault(f, []).append(
                    {
                        "map": rel,
                        "map_title": m["title"],
                        "surface": s["id"],
                        "surface_title": s["title"],
                        "steps": steps.get(s["id"], 0),
                        "state": states.get(f),
                    }
                )
    return out


def _as_list(value: Any) -> List[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _shots(value: Any) -> List[Dict[str, Any]]:
    """Screenshots as ``{src, label?, full?, ...}``: a plain path or a mapping with ``src``."""
    out = []
    for item in _as_list(value):
        if isinstance(item, str):
            out.append({"src": item})
        elif isinstance(item, dict) and isinstance(item.get("src"), str) and not item.get("missing"):
            out.append({str(k): v for k, v in item.items()})
    return out


def _read(root: Path, rel: str) -> tuple:
    rel = _rel(root, rel)
    if not rel.endswith(".yaml"):
        raise MapError(f"{rel}: a map is a .yaml file")
    path = _rel_ok(root, rel)
    if path is None:
        raise MapError(f"{rel}: not a file in this repo")
    text = path.read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise MapError(f"{rel}: not valid YAML: {exc}".replace("\n", " ")) from exc
    if not isinstance(data, dict):
        raise MapError(f"{rel}: a map is a YAML mapping with surfaces")
    if proposals_mod.is_proposal_text(text) and "surfaces" not in data:
        raise MapError(f"{rel}: a proposal file; open the map beside its folder ({rel.rsplit('/', 1)[0]}.yaml)")
    return rel, text, data


# One loaded map per (root, map, proposal, hunks), kept while its ``version`` holds: the list, the code viewer's
# file index and the open map share it. A load measures a proposal that names code (a scan and the symbol index),
# so a repeated load costs seconds. Callers read the result and never change it.
_LOADS: Dict[tuple, tuple] = {}
_LOAD_LOCKS: Dict[tuple, threading.Lock] = {}
_LOAD_GUARD = threading.Lock()


def load(root: Path, rel: str, with_hunks: bool = False, proposal: Optional[str] = None, measure: bool = True) -> Dict[str, Any]:
    """
    ``_load``, reused while the map's ``version`` is unchanged; the map carries that ``version``. Two requests for
    one map wait for one load. ``measure=False`` takes a measured load when one is current, else loads without the
    footprint of the code its proposals name (seconds of scan and symbol index), and keeps that apart.
    """
    rel = _rel(root, rel)
    key = (str(root), rel, proposal, with_hunks)
    with _LOAD_GUARD:
        lock = _LOAD_LOCKS.setdefault(key, threading.Lock())
    with lock:
        tok = version(root, rel)
        hit = _LOADS.get(key)
        if hit and hit[0] == tok:
            return hit[1]
        if not measure:
            key = (*key, "unmeasured")
            hit = _LOADS.get(key)
            if hit and hit[0] == tok:
                return hit[1]
        m = _load(root, rel, with_hunks=with_hunks, proposal=proposal, measure=measure)
        m["version"] = tok
        _LOADS[key] = (tok, m)
        return m


def _load(root: Path, rel: str, with_hunks: bool = False, proposal: Optional[str] = None, links: Optional[gestures_mod.Compared] = None, measure: bool = True) -> Dict[str, Any]:
    """
    One map, normalized for the view, as one *selection*: ``today`` (the base map alone), a proposal's id, or ``all``
    (the default when the map has proposals). Surfaces and transitions come as lists, references are checked, and
    the analysis is computed for that selection. ``problems`` always covers today and every proposal, each proposal
    checked on its own; ``proposals`` has one summary row per proposal (and All), for the Proposals page. ``links``
    is what a scan of the code says of the actions' ``code:`` links; without it, a link is as fresh as its file.
    """
    rel, text, data = _read(root, rel)
    raw, props, prop_problems = proposals_mod.gather(root, rel, data)
    prop_problems = lint.repeated_keys(text) + prop_problems
    sel = proposals_mod.resolve(proposal, props)
    measured_all, measure_problems = proposals_mod.measure(root, props) if measure else (None, [])
    if not measure:
        for p in props:
            p["measured"] = None
    prop_problems += measure_problems

    # Freshness and drift belong to the files, not to a selection: read them once, over every surface.
    linked = [{"id": str(sid), "files": [str(f) for f in _as_list(s.get("files"))]} for sid, s in raw["surfaces"].items() if isinstance(s, dict)]
    fresh = freshness(root, rel, linked, text.encode("utf-8"), cited_files(raw), proposal_hashes(root, rel))

    if links:
        fresh["gestures"], fresh["gestures_failed"] = links.states, links.failed
        # A helper in a file no surface links can change what a gesture does, so this can fail a map whose files are all current.
        if links.moved:
            fresh["status"] = "needs-review"

    resolver = cite_mod.Resolver(root)
    runs = (_recorded(root, rel), drift_mod.head(root))

    def build(sel_id: str) -> Dict[str, Any]:
        return _normalize(proposals_mod.selection(raw, props, sel_id), rel, fresh, resolver, runs)

    today = build(proposals_mod.TODAY)
    union = build(proposals_mod.ALL) if props else today
    base_keys = {_pkey(p) for p in today["problems"]}

    # Each proposal checked on its own: the problems it has that today does not.
    shared: List[Dict[str, Any]] = []

    def warn_shared(message: str, where: Optional[str] = None, *, code: str = "map", severity: str = "warning", fix: Optional[str] = None, **at: Any) -> None:
        shared.append({"severity": severity, "code": code, "message": message, **({"fix": fix} if fix else {}), **({"where": where} if where else {}), **{k: v for k, v in at.items() if v is not None}})

    capabilities = _resolve_capabilities(root, union["surfaces"], warn_shared)
    lock = _read_lock(root, rel)
    union["freshness"] = fresh
    drift = drift_mod.drift(root, union, lock, with_hunks=with_hunks) if lock and any(s["files"] for s in linked) else None
    drift_mod.problems(union, drift, warn_shared)

    loaded: Dict[str, Dict[str, Any]] = {proposals_mod.TODAY: today, proposals_mod.ALL: union}
    own: List[Dict[str, Any]] = []
    seen = set(base_keys)
    for meta in props:
        m = build(meta["id"])
        loaded[meta["id"]] = m
        mine = [{**p, "proposal": meta["id"]} for p in m["problems"] if _pkey(p) not in base_keys]
        mine += [p for p in prop_problems if p.get("proposal") == meta["id"]]
        m["own_problems"] = mine
        for p in mine:
            if _pkey(p) not in seen:
                seen.add(_pkey(p))
                own.append(p)
    union["own_problems"] = [p for p in own]

    out = loaded.get(sel) or build(sel)
    out["problems"] = today["problems"] + shared + own + [p for p in prop_problems if p.get("proposal") not in {x["id"] for x in props}]
    out["capabilities"] = capabilities
    out["freshness"] = fresh
    out["drift"] = drift
    out["proposal"] = sel
    out["proposal_folder"] = proposals_mod.folder(rel)
    rows = [proposals_mod.summarize(meta, loaded[meta["id"]], props) for meta in props]
    if props:
        rows.append(proposals_mod.summarize({"id": proposals_mod.ALL, "title": "All", "summary": "Every proposal together: each scenario walks the best proposal's path.", "closes": sorted({g for p in props for g in p["closes"]}), "uses": [], "touches": [], "concepts": [], "file": None, "inline": False, "measured": measured_all}, union, props))
    out["proposals"] = rows
    out["build_order"] = proposals_mod.build_order(props, rows)
    return out


def _pkey(p: Dict[str, Any]) -> tuple:
    return (p.get("code"), p.get("message"))


def _normalize(
    data: Dict[str, Any], rel: str, fresh: Dict[str, Any], resolver: Optional[cite_mod.Resolver] = None, runs: Optional[Tuple[Dict[str, Any], Optional[str]]] = None
) -> Dict[str, Any]:
    """
    One selection's raw map, normalized, checked against itself, and analysed. ``resolver`` checks step cites and
    expectations' tests; ``runs`` is the recorded test results and the commit checked out now.
    """
    problems: List[Dict[str, str]] = []

    def warn(message: str, where: Optional[str] = None, *, code: str = "map", severity: str = "warning", fix: Optional[str] = None, **at: Any) -> None:
        """
        A problem the view and the check can point at. ``code`` names the rule (``journeys_lint.RULES``),
        ``severity`` is error, warning or hint, ``fix`` is the YAML that clears it, ``where`` names a surface or
        scenario, and ``at`` may add scenario, path and step.
        """
        problems.append(
            {
                "severity": severity,
                "code": code,
                "message": message,
                **({"fix": fix} if fix else {}),
                **({"where": where} if where else {}),
                **{k: v for k, v in at.items() if v is not None},
            }
        )

    groups_raw = data.get("groups") or {}
    groups_ok = isinstance(groups_raw, dict)
    if not groups_ok:
        warn(
            f"groups must be a mapping of id → region title, not a {'list' if isinstance(groups_raw, list) else 'single value'}; no group is read",
            code="bad-groups",
            fix="groups:\n  <id>: <region title>",
        )
    groups = [{"id": str(k), "label": str(v)} for k, v in groups_raw.items()] if groups_ok else []
    group_ids = {g["id"] for g in groups}

    surfaces: List[Dict[str, Any]] = []
    raw_surfaces = data.get("surfaces") or {}
    if not isinstance(raw_surfaces, dict):
        warn("surfaces must be a mapping of id → surface")
        raw_surfaces = {}
    for sid, raw in raw_surfaces.items():
        raw = raw if isinstance(raw, dict) else {"title": str(raw)}
        surface = {
            "id": str(sid),
            "title": str(raw.get("title") or sid),
            "group": raw.get("group"),
            "status": raw.get("status") or "today",
            "controls": [str(c) for c in _as_list(raw.get("controls"))],
            "note": raw.get("note"),
            "files": [str(f) for f in _as_list(raw.get("files"))],
            "capabilities": [str(c) for c in _as_list(raw.get("capability")) + _as_list(raw.get("capabilities"))],
            "shots": _shots(raw.get("shots")),
            "summary": raw.get("summary"),
            # Reachable from every screen (a sidebar, an ask box): a move into it, or onward from it, needs no transition.
            "global": bool(raw.get("global")),
            # How much work a proposed screen is, as a T-shirt size (S, M, L, XL): an estimate like p, for ranking.
            "effort": _effort(raw.get("effort"), str(sid), warn),
            # The proposal a proposed screen comes from (a file beside the map, or "in-map"); None for today's screens.
            "proposal": raw.get(proposals_mod.TAG),
            # The page this surface is a part of: the graph draws the page as a frame around its parts.
            "part_of": str(raw["part_of"]) if raw.get("part_of") is not None else None,
        }
        # Keep any optional field the renderer does not know, so nothing an agent wrote is lost on the way.
        for key, value in raw.items():
            if key not in ("title", "group", "status", "controls", "note", "files", "capability", "capabilities", "shots", "summary", "global", "effort", "part_of") and not str(key).startswith("_"):
                surface.setdefault("extra", {})[str(key)] = value
        if groups_ok and surface["group"] is not None and surface["group"] not in group_ids:
            warn(f"surface {sid!r} names group {surface['group']!r}, which groups does not list", str(sid), code="unknown-group", fix=f"groups:\n  {surface['group']}: <region title>")
        surfaces.append(surface)
    surface_ids = {s["id"] for s in surfaces}
    _check_pages(surfaces, warn)

    transitions: List[Dict[str, Any]] = []
    for i, raw in enumerate(_as_list(data.get("transitions"))):
        if not isinstance(raw, dict) or "from" not in raw or "to" not in raw:
            warn(f"transition {i + 1} needs from and to", code="bad-transition", severity="error")
            continue
        ends_proposed = any(s["status"] == "proposed" for s in surfaces if s["id"] in (str(raw["from"]), str(raw["to"])))
        t = {
            "id": str(raw.get("id") or f"t{i + 1}"),
            "from": str(raw["from"]),
            "to": str(raw["to"]),
            "label": raw.get("label"),
            # A move into or out of a proposed surface is proposed unless the map says otherwise.
            "status": raw.get("status") or ("proposed" if ends_proposed else "today"),
            "kind": raw.get("kind"),
            "note": raw.get("note"),
            "proposal": raw.get(proposals_mod.TAG),
        }
        for end in ("from", "to"):
            if t[end] not in surface_ids:
                warn(
                    f"transition {t['from']} → {t['to']}: {t[end]!r} is not a surface",
                    t["id"],
                    code="unknown-surface",
                    severity="error",
                    fix=lint.closest_hint(t[end], surface_ids),
                )
        transitions.append(t)

    scenarios: List[Dict[str, Any]] = []
    for i, raw in enumerate(_as_list(data.get("scenarios"))):
        if not isinstance(raw, dict):
            continue
        scen = dict(raw)
        scen["id"] = str(raw.get("id") or f"s{i + 1}")
        scen["title"] = str(raw.get("title") or scen["id"])
        scen["expect"] = [dict(x) if isinstance(x, dict) else {"value": str(x)} for x in _as_list(raw.get("expect"))]
        for n, e in enumerate(scen["expect"], 1):
            _expect_test(e, f"{scen['id']}/{n}", resolver, runs, warn, where=f"scenario {scen['id']}, expect {n}", scenario=scen["id"])
        scen["gaps"] = [str(g) for g in _as_list(raw.get("gaps"))]
        paths = []
        for j, praw in enumerate(_as_list(raw.get("paths"))):
            if not isinstance(praw, dict):
                continue
            p = dict(praw)
            p["proposal"] = p.pop(proposals_mod.TAG, None)
            p["id"] = str(praw.get("id") or f"{scen['id']}-{j + 1}")
            p["name"] = str(praw.get("name") or p["id"])
            p["kind"] = str(praw.get("kind") or "click")
            p["user"] = str(praw.get("user") or digest.REGULAR).strip().lower()
            if p["user"] not in (digest.REGULAR, digest.POWER):
                warn(f"{scen['id']} · {p['name']}: user {praw['user']!r} is not regular or power", scen["id"], code="bad-user", fix="user: power   # knows the shortcuts; leave it out for a regular user", scenario=scen["id"], path=p["id"])
                p["user"] = digest.REGULAR
            p["end_shots"] = _shots(praw.get("end_shot"))
            p.pop("end_shot", None)
            steps = []
            for k, sraw in enumerate(_as_list(praw.get("steps"))):
                if not isinstance(sraw, dict):
                    continue
                step = dict(sraw)
                step.pop("capture", None)  # capture hints drive a screenshot tour; a renderer ignores them
                step["verbs"] = [str(v) for v in _as_list(sraw.get("verbs"))]
                step["shots"] = _shots(sraw.get("shots")) + _shots(sraw.get("shot"))
                step.pop("shot", None)
                # `via`: the surfaces a step passes through on the way to `at` (a list of ids), or a transition label.
                via = _as_list(sraw.get("via"))
                step["via"] = [str(v) for v in via if str(v) in surface_ids]
                step["via_label"] = next((str(v) for v in via if str(v) not in surface_ids), None)
                at = step.get("at")
                if at is not None and str(at) not in surface_ids:
                    warn(
                        f"{scen['id']} · {p['name']} step {k + 1}: {at!r} is not a surface",
                        scen["id"],
                        code="unknown-surface",
                        severity="error",
                        fix=lint.closest_hint(str(at), surface_ids),
                        scenario=scen["id"],
                        path=p["id"],
                        step=k + 1,
                    )
                pv = step.get("p")
                if pv is not None and not (isinstance(pv, (int, float)) and 0 <= pv <= 1):
                    warn(
                        f"{scen['id']} · {p['name']} step {k + 1}: p must be an estimate from 0 to 1",
                        scen["id"],
                        code="bad-odds",
                        severity="error",
                        fix="p: 0.85   # the chance a read-in person (uses the app, told about each feature once) gets this step right",
                        scenario=scen["id"],
                        path=p["id"],
                        step=k + 1,
                    )
                    step["p"] = None
                # An observer's checkpoint (a test or a reviewer confirms the result): shown, never scored.
                step["check"] = sraw.get("check") is True
                where = f"{scen['id']} · {p['name']} step {k + 1}"
                _outcome(step, sraw, resolver, warn, scenario=scen["id"], path=p["id"], step=k + 1, where=where)
                lint.step_tags(step, sraw, warn, scenario=scen["id"], path=p["id"], step=k + 1, where=where)
                steps.append(step)
            p["steps"] = steps
            paths.append(p)
        scen["paths"] = paths
        scenarios.append(scen)

    # Every move a path makes must be a transition on the map; name the step that makes one that is not.
    titles = {s["id"]: s["title"] for s in surfaces}
    global_ids = {s["id"] for s in surfaces if s["global"]}
    roots = page_roots(surfaces)
    for scen in scenarios:
        for p in scen["paths"]:
            for u in unmapped_moves(transitions, p["steps"], global_ids, roots):
                warn(
                    f"{scen['id']} · {p['name']} step {u['step']}: no move from {titles.get(u['from'], u['from'])} to {titles.get(u['to'], u['to'])} on the map",
                    scen["id"],
                    code="missing-move",
                    fix=lint.missing_move_fix(u["from"], u["to"], transitions, surfaces, p["kind"], groups),
                    scenario=scen["id"],
                    path=p["id"],
                    step=u["step"],
                    move={"from": u["from"], "to": u["to"]},
                )
            for u in resolve_via(transitions, p["steps"], global_ids):
                labels = ", ".join(repr(x) for x in u["labels"])
                warn(
                    f"{scen['id']} · {p['name']} step {u['step']}: via {u['label']!r} names no move from {titles.get(u['from'], u['from'])} to {titles.get(u['to'], u['to'])}; the moves are {labels}",
                    scen["id"],
                    code="unknown-via",
                    fix=f"via: {u['labels'][0]}" if len(u["labels"]) == 1 else f"via: <one of {labels}>",
                    scenario=scen["id"],
                    path=p["id"],
                    step=u["step"],
                )

    # A map's verbs extend the default list: a name, `name: what it means`, or `name: {does, kind}`.
    verbs = dict(DEFAULT_VERBS)
    verb_docs: Dict[str, str] = {}
    extra_verbs = data.get("verbs")
    if isinstance(extra_verbs, dict):
        for k, v in extra_verbs.items():
            if isinstance(v, dict):
                kind = str(v.get("kind") or verbs.get(str(k), "other"))
                verbs[str(k)] = VERB_KIND_ALIASES.get(kind, kind)
                if v.get("does"):
                    verb_docs[str(k)] = str(v["does"])
            else:
                verbs.setdefault(str(k), "other")
                if v:
                    verb_docs[str(k)] = str(v)
    elif isinstance(extra_verbs, list):
        for v in extra_verbs:
            verbs.setdefault(str(v), "other")
    for scen in scenarios:
        for p in scen["paths"]:
            for step in p["steps"]:
                for v in step["verbs"]:
                    if v not in verbs:
                        warn(
                            f"{scen['id']}: verb {v!r} is not in the default list or the map's verbs",
                            scen["id"],
                            code="unknown-verb",
                            fix=lint.closest_hint(v, set(verbs)) or f"verbs:\n  {v}: <what the person does>",
                        )
                        verbs[v] = "other"

    extra = {k: data[k] for k in set(data) - lint.FIELDS["map"]}

    out: Dict[str, Any] = {
        "file": rel,
        "map": str(data.get("map") or Path(rel).stem),
        "title": str(data.get("title") or data.get("map") or Path(rel).stem),
        "subtitle": data.get("subtitle") or data.get("about"),
        "modalities": [str(m) for m in _as_list(data.get("modalities"))] or ["click"],
        "groups": groups,
        "surfaces": surfaces,
        "transitions": transitions,
        "scenarios": scenarios,
        "verbs": verbs,
        "verb_docs": verb_docs,
        "context": data.get("context"),
        "sources": [x if isinstance(x, dict) else {"label": str(x)} for x in _as_list(data.get("sources"))],
        "gaps": data.get("gaps"),
        "shots_base": data.get("shots_base"),
        "meta": {k: data.get(k) for k in ("app", "repo", "source", "provenance", "schema") if data.get(k) is not None},
        "extra": extra,
        # What is on screen together, for a dense app; None for a map without the block.
        "viewport": viewport_mod.load(
            data.get("viewport"), rel, surfaces, _shots, resolver, {f["path"] for f in fresh.get("files", []) if f["state"] in ("changed", "missing")}, warn, fresh.get("gestures")
        ),
        "problems": problems,
        "closures": data.get("_closures") or {},
    }
    lint.lint(data, out, warn)
    if resolver is not None:
        lint.labels(out, resolver.read, warn)
    out["freshness"] = fresh
    out["analysis"] = digest.analyze(out)
    # Each path carries its own facts, so the view reads the server's odds and outcome instead of computing its own.
    for scen, facts in zip(scenarios, out["analysis"]["scenarios"]):
        for p, f in zip(scen["paths"], facts["paths"]):
            p.update({k: f[k] for k in ("odds", "survival", "unscored_steps", "hardest", "outcome", "outcome_step", "launch")})
    return out


def _outcome(st: Dict[str, Any], raw: Dict[str, Any], resolver: Optional[cite_mod.Resolver], warn: Callable[..., None], *, where: str, **at: Any) -> None:
    """
    A step's ``outcome`` (blocked, wrong-result or friction) and ``cite`` (``file::symbol``, or a list), checked.
    A blocked or wrong-result step must cite the code that breaks it, and each cite must resolve in the repo.
    """
    outcome = raw.get("outcome")
    key = str(outcome).strip().lower() if outcome is not None else None
    if key is not None and key not in digest.OUTCOMES:
        warn(
            f"{where}: outcome {outcome!r} is not one of {', '.join(digest.OUTCOMES)}",
            at["scenario"],
            code="bad-outcome",
            severity="error",
            fix="outcome: blocked   # the app cannot do it; wrong-result: it does it wrong; friction: hard to find or do",
            **at,
        )
        key = None
    st["outcome"] = key
    cites = cite_mod.parse(raw.get("cite"))
    st["cite"] = cites
    if key in digest.BREAKS and not cites:
        warn(
            f"{where}: a {key} step cites no code",
            at["scenario"],
            code="uncited-outcome",
            severity="error",
            fix="cite: <file>::<symbol>   # the code that makes the step " + ("impossible" if key == "blocked" else "give the wrong result"),
            **at,
        )
    if resolver is None:
        st["cites"] = [{"cite": c, "found": None} for c in cites]
        return
    st["cites"] = [resolver.resolve(c) for c in cites]
    for c in st["cites"]:
        if not c["found"]:
            warn(f"{where}: cite {c['cite']!r} does not resolve", at["scenario"], code="cite-not-found", fix=c.get("fix"), **at)


def _recorded(root: Path, rel: str) -> Dict[str, Any]:
    """The map's recorded test results by expectation key (``<scenario>/<n>``); {} when none are recorded."""
    path = _rel_ok(root, results_path(rel))
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        return {}
    return data.get("results", {}) if isinstance(data, dict) and isinstance(data.get("results"), dict) else {}


def _expect_test(
    e: Dict[str, Any], key: str, resolver: Optional[cite_mod.Resolver], runs: Optional[Tuple[Dict[str, Any], Optional[str]]], warn: Callable[..., None], *, where: str, scenario: str
) -> None:
    """
    An expectation's ``test`` (``<file>::<name>``) and ``fixture`` (a repo path), checked, and its ``evidence``: the
    last result ``srcly journeys record`` wrote. State ``pass`` or ``fail``; ``stale`` when it was recorded at another
    commit or the test file changed since; ``none`` when nothing is recorded. Recorded results never change odds.
    """
    if not e.get("test") and not e.get("fixture"):
        return
    e["key"] = key
    if e.get("test"):
        e["test"] = str(e["test"]).strip()
        if resolver is not None:
            t = resolver.resolve(e["test"])
            e["test_found"] = t["found"]
            if not t["found"]:
                warn(f"{where}: test {e['test']!r} does not resolve", scenario, code="test-not-found", fix=t.get("fix"), scenario=scenario)
    if e.get("fixture"):
        e["fixture"] = str(e["fixture"]).strip()
        if resolver is not None and resolver.read(e["fixture"]) is None and not (resolver.root / e["fixture"]).is_dir():
            warn(f"{where}: fixture {e['fixture']!r} is not in the repo", scenario, code="fixture-not-found", fix="fixture: <a path from the repo root>", scenario=scenario)
    if not e.get("test") or runs is None or resolver is None:
        return
    rec = runs[0].get(key)
    if not isinstance(rec, dict) or rec.get("test") != e["test"]:
        e["evidence"] = {"state": "none"}
        return
    data = read_bytes(resolver.root, e["test"].partition(cite_mod.SEP)[0].strip())
    why = []
    if rec.get("commit") != runs[1]:
        why.append("recorded at another commit")
    if rec.get("uncommitted"):
        why.append(f"recorded with uncommitted changes ({', '.join(rec['uncommitted'][:3])}{', ...' if len(rec['uncommitted']) > 3 else ''})")
    if data is None or content_hash(data) != rec.get("test_hash"):
        why.append("the test file changed since")
    if e.get("fixture") and rec.get("fixture_hash") != _hash_of(resolver.root, e["fixture"]):
        why.append("the fixture changed since")
    e["evidence"] = {
        "state": "stale" if why else str(rec.get("result")),
        "result": rec.get("result"),
        "commit": rec.get("commit"),
        "recorded": rec.get("recorded"),
        **({"why": "; ".join(why)} if why else {}),
    }


def _hash_of(root: Path, rel: str) -> Optional[str]:
    data = read_bytes(root, rel)
    return content_hash(data) if data is not None else None


def record(root: Path, rel: str, scenario: str, n: int, result: str) -> Dict[str, Any]:
    """Write one expectation's test result, with the commit checked out and the test file's hash, to ``<map>.results.json``."""
    if result not in ("pass", "fail"):
        raise MapError(f"result {result!r}: use pass or fail")
    m = load(root, rel)
    scen = next((x for x in m["scenarios"] if x["id"] == scenario), None)
    if scen is None:
        raise MapError(f"{rel}: no scenario {scenario!r}; scenarios: {', '.join(x['id'] for x in m['scenarios'])}")
    if not 1 <= n <= len(scen["expect"]):
        raise MapError(f"{rel}: scenario {scenario!r} has {len(scen['expect'])} expectations; --expect counts from 1")
    e = scen["expect"][n - 1]
    if not e.get("test"):
        raise MapError(f"{rel}: expectation {n} of {scenario!r} names no test; add test: <file>::<name> to it first")
    if not e.get("test_found"):
        raise MapError(f"{rel}: test {e['test']!r} does not resolve, so a result for it would point at nothing")
    data = read_bytes(root, e["test"].partition(cite_mod.SEP)[0].strip())
    target = (root / results_path(rel)).resolve()
    if not target.is_relative_to(root.resolve()):
        raise MapError(f"{rel}: the results file would land outside the repo")
    results = _recorded(root, rel)
    # Tracked files changed and not committed (the map's own files aside): the result is not the commit's.
    own = {rel, lock_path(rel), results_path(rel)}
    status = drift_mod.git(root, "status", "--porcelain", "--untracked-files=no") or ""
    uncommitted = sorted(f for ln in status.splitlines() if (f := ln[3:].split(" -> ")[-1].strip('"')) not in own and not f.startswith(proposals_mod.folder(rel) + "/"))
    results[e["key"]] = {
        "test": e["test"],
        "result": result,
        "commit": drift_mod.head(root),
        "test_hash": content_hash(data or b""),
        **({"fixture_hash": _hash_of(root, e["fixture"])} if e.get("fixture") else {}),
        **({"uncommitted": uncommitted} if uncommitted else {}),
        "recorded": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
    }
    target.write_text(json.dumps({"map": rel, "results": dict(sorted(results.items()))}, indent=2) + "\n", encoding="utf-8")
    return next(x for x in load(root, rel)["scenarios"] if x["id"] == scenario)["expect"][n - 1]


EFFORT_UNITS = {"S": 1, "M": 2, "L": 4, "XL": 8}


def _effort(raw: Any, sid: str, warn: Callable[..., None]) -> Optional[Dict[str, Any]]:
    """
    ``effort: M`` or ``effort: {size: M, reason: "a new endpoint and a panel"}`` on a surface, as
    ``{size, units, reason}``: S is 1 unit, M 2, L 4, XL 8, so a build list can rank by points per unit of work.
    None when the map gives no size, and after a warning when the size is not one of those.
    """
    if raw is None:
        return None
    size, reason = (raw.get("size"), raw.get("reason")) if isinstance(raw, dict) else (raw, None)
    key = str(size or "").strip().upper()
    if key not in EFFORT_UNITS:
        warn(
            f"surface {sid!r}: effort {size!r} is not a size; use S, M, L or XL",
            sid,
            code="bad-effort",
            fix="effort: M   # or {size: M, reason: \"<what makes it that big>\"}",
        )
        return None
    return {"size": key, "units": EFFORT_UNITS[key], "reason": str(reason).strip() if reason else None}


def page_roots(surfaces: List[Dict[str, Any]]) -> Dict[str, str]:
    """Each part (``part_of``) → the page at the top of its chain. Surfaces that are no part are left out."""
    up = {s["id"]: s["part_of"] for s in surfaces if s.get("part_of")}
    roots: Dict[str, str] = {}
    for sid in up:
        top, seen = sid, {sid}
        while top in up and up[top] not in seen:
            top = up[top]
            seen.add(top)
        roots[sid] = top
    return roots


def _check_pages(surfaces: List[Dict[str, Any]], warn: Callable[..., None]) -> None:
    """
    A ``part_of`` must name another surface (``unknown-page``) and must not loop back to itself (``page-cycle``).
    Either is an error, and the bad ``part_of`` is dropped, so the graph never draws a frame it cannot place.
    """
    by_id = {s["id"]: s for s in surfaces}
    for s in surfaces:
        page = s.get("part_of")
        if page is not None and (page not in by_id or page == s["id"]):
            warn(
                f"surface {s['id']!r} is part_of {page!r}, which is not another surface",
                s["id"],
                code="unknown-page",
                severity="error",
                fix=lint.closest_hint(page, set(by_id) - {s["id"]}) or "part_of: <the id of the page this surface sits on>",
            )
            s["part_of"] = None
    cyclic = []
    for s in surfaces:
        chain = [s["id"]]
        while by_id[chain[-1]].get("part_of") and by_id[chain[-1]]["part_of"] not in chain:
            chain.append(by_id[chain[-1]]["part_of"])
        if by_id[chain[-1]].get("part_of") == s["id"]:
            cyclic.append(s)
            warn(
                f"surface {s['id']!r} is part of itself: {' → '.join(chain + [s['id']])}",
                s["id"],
                code="page-cycle",
                severity="error",
                fix="part_of: remove it from the surface that is the page, at the top of this chain",
            )
    for s in cyclic:
        s["part_of"] = None
    # A part with no group of its own sits in its page's group: the page's frame is drawn there.
    for s in surfaces:
        page = by_id.get(s.get("part_of") or "")
        while page and not s.get("group"):
            s["group"] = page.get("group")
            page = by_id.get(page.get("part_of") or "")


def unmapped_moves(
    transitions: List[Dict[str, Any]], steps: List[Dict[str, Any]], global_ids: Optional[set] = None, roots: Optional[Dict[str, str]] = None
) -> List[Dict[str, Any]]:
    """
    The moves between consecutive steps on different surfaces that the map has no transition for. A step's
    ``via`` surfaces are walked first and start the move (a sidebar click needs no move from the last screen).
    A global surface (``global: true``) is reachable from anywhere, and a move onward from it counts from any
    screen: ``record → convo`` is fine when the global ask box has ``composer → convo``. A move between a page and
    its parts (``roots``, from ``page_roots``), or between two parts of one page, stays on the page and needs none.
    Mirrors ``litPath`` in the client's ``viz/journeys/model.ts``.
    """
    global_ids = global_ids or set()
    roots = roots or {}
    pairs = {(t["from"], t["to"]) for t in transitions}
    via_global = {t["to"] for t in transitions if t["from"] in global_ids}
    out: List[Dict[str, Any]] = []
    prev: Optional[str] = None
    for i, st in enumerate(steps):
        at = st.get("at")
        if not at:
            continue
        at = str(at)
        via = st.get("via") or []
        hops = list(zip(via, via[1:]))
        start = via[-1] if via else prev
        if start:
            hops.append((start, at))
        for a, b in hops:
            if a != b and (a, b) not in pairs and b not in global_ids and b not in via_global and roots.get(a, a) != roots.get(b, b):
                out.append({"step": i + 1, "from": a, "to": b})
        prev = at
    return out


def resolve_via(transitions: List[Dict[str, Any]], steps: List[Dict[str, Any]], global_ids: set) -> List[Dict[str, Any]]:
    """
    A step whose ``via`` names a transition label (``via_label``) gets ``move``: the id of the transition with that
    label into its ``at``, from where the move starts (its last ``via`` surface, else the last step's surface), or
    from a global surface when there is none from there. ``move`` is None when no such transition has the label;
    those steps are returned with the labels they could have named. With no transition into ``at`` from there at all,
    the step gets no ``move`` and missing-move names it. The view lights ``move``, and the analysis counts it as the
    move walked, so neither guesses another move with the same ends.
    """
    out: List[Dict[str, Any]] = []
    prev: Optional[str] = None
    for i, st in enumerate(steps):
        at = st.get("at")
        if not at:
            continue
        at = str(at)
        via = st.get("via") or []
        start = via[-1] if via else prev
        label = st.get("via_label")
        options = []
        if label and start and start != at:
            options = [t for t in transitions if t["from"] == start and t["to"] == at]
            options = options or [t for t in transitions if t["to"] == at and t["from"] in global_ids]
        if options:
            hit = next((t for t in options if t.get("label") == label), None)
            st["move"] = hit["id"] if hit else None
            if not hit:
                out.append({"step": i + 1, "label": label, "from": start, "to": at, "labels": [str(t.get("label") or t["id"]) for t in options]})
        prev = at
    return out


def _resolve_capabilities(root: Path, surfaces: List[Dict[str, Any]], warn) -> Dict[str, Any]:
    """Each capability ID the map names, resolved against ``docs/capabilities/*.yaml`` when the repo has one."""
    ids = sorted({c for s in surfaces for c in s["capabilities"]})
    folder = root / cap_model.AREA_DIR
    texts = {}
    if folder.is_dir():
        for p in sorted(folder.glob("*.yaml")):
            try:
                texts[f"{cap_model.AREA_DIR}/{p.name}"] = p.read_text(encoding="utf-8")
            except OSError:
                continue
    if not texts:
        return {"map": False, "ids": {cid: {"exists": None} for cid in ids}}
    cmap = cap_model.load(texts)
    resolved: Dict[str, Any] = {}
    for cid in ids:
        node = cmap.nodes.get(cid)
        if node is None:
            owners = [s["id"] for s in surfaces if cid in s["capabilities"]]
            warn(f"capability {cid!r} is not in docs/capabilities (named by {', '.join(owners)})", owners[0], code="unknown-capability")
            resolved[cid] = {"exists": False}
        else:
            resolved[cid] = {"exists": True, "title": node.title, "promise": node.promise}
    return {"map": True, "ids": resolved}


def _read_lock(root: Path, rel: str) -> Optional[Dict[str, Any]]:
    path = _rel_ok(root, lock_path(rel))
    if path is None:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("files"), dict) else None


def linked_files(surfaces: List[Dict[str, Any]]) -> Dict[str, List[str]]:
    """Each linked file → the surfaces that name it, in map order."""
    out: Dict[str, List[str]] = {}
    for s in surfaces:
        for f in s["files"]:
            out.setdefault(f, []).append(s["id"])
    return out


def cited_files(raw: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Each file a ``cite`` names → the steps that cite it (scenario, path, step), proposed paths included."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for i, scen in enumerate(_as_list(raw.get("scenarios"))):
        if not isinstance(scen, dict):
            continue
        sid = str(scen.get("id") or f"s{i + 1}")
        for j, path in enumerate(_as_list(scen.get("paths"))):
            if not isinstance(path, dict):
                continue
            pid = str(path.get("id") or f"{sid}-{j + 1}")
            for k, st in enumerate(_as_list(path.get("steps"))):
                if not isinstance(st, dict):
                    continue
                for c in cite_mod.parse(st.get("cite")):
                    f = c.partition(cite_mod.SEP)[0].strip()
                    if f:
                        out.setdefault(f, []).append({"scenario": sid, "path": pid, "step": k + 1})
    # An action of the viewport block cites code too: the file is stamped, and no step goes stale with it.
    view = raw.get("viewport")
    for a in _as_list(view.get("actions")) if isinstance(view, dict) else []:
        for c in cite_mod.parse(a.get("cite")) if isinstance(a, dict) else []:
            if f := c.partition(cite_mod.SEP)[0].strip():
                out.setdefault(f, [])
    for link in gestures_mod.links(raw):
        out.setdefault(link["code"].partition(cite_mod.SEP)[0].strip(), [])
    return out


def proposal_hashes(root: Path, rel: str) -> Dict[str, str]:
    """Each proposal file beside the map (its name in the folder) → the hash of its bytes."""
    return {p.name: content_hash(p.read_bytes()) for p in proposals_mod.files(root, rel)}


def freshness(
    root: Path, rel: str, surfaces: List[Dict[str, Any]], map_bytes: bytes, cites: Optional[Dict[str, List[Dict[str, Any]]]] = None, proposals: Optional[Dict[str, str]] = None
) -> Dict[str, Any]:
    """
    Compare each file the map reads with the map's last stamp: the files surfaces link, the files steps cite, and
    the proposal files beside the map.

    File states: ``current`` (same hash), ``changed`` (hash differs: the map needs review), ``missing`` (stamped,
    now gone), ``unstamped`` (in the repo, not in the stamp), ``not-in-repo`` (never stamped and not here: a map
    of another app). Proposal states: ``current``, ``changed``, ``added`` or ``removed``. Map status: ``fresh``,
    ``needs-review``, ``unstamped`` (no lock), or ``no-files``. A lock from before proposals and cited code were
    stamped has ``coverage: incomplete`` and needs review until it is stamped again.
    """
    cites = cites or {}
    proposals = proposals or {}
    lock = _read_lock(root, rel)
    stamped = (lock or {}).get("files", {})
    incomplete = bool(lock) and not isinstance(lock.get("proposals"), dict)
    files = []
    counts: Dict[str, int] = {}
    owners_of = linked_files(surfaces)
    for f in cites:
        owners_of.setdefault(f, [])
    for f, owners in owners_of.items():
        data = read_bytes(root, f)
        now = content_hash(data) if data is not None else None
        was = stamped.get(f)
        if now is None:
            state = "missing" if was else "not-in-repo"
        elif was is None:
            state = "unstamped"
        elif was == now:
            state = "current"
        else:
            state = "changed"
        counts[state] = counts.get(state, 0) + 1
        files.append({"path": f, "state": state, "surfaces": owners, **({"steps": cites[f]} if f in cites else {})})
    was_props = (lock or {}).get("proposals") if not incomplete else None
    props = []
    if isinstance(was_props, dict):
        for name in sorted(set(proposals) | set(was_props)):
            now, was = proposals.get(name), was_props.get(name)
            props.append({"file": name, "state": "added" if was is None else "removed" if now is None else "current" if now == was else "changed"})
    props_moved = [x for x in props if x["state"] != "current"]
    if not files:
        status = "no-files"
    elif lock is None:
        status = "unstamped"
    elif incomplete or counts.get("changed") or counts.get("missing") or props_moved:
        status = "needs-review"
    elif counts.get("unstamped"):
        status = "unstamped"
    else:
        status = "fresh"
    stale_surfaces = sorted({s for f in files if f["state"] in ("changed", "missing") for s in f["surfaces"]})
    stale_cites = [st for f in files if f["state"] in ("changed", "missing") for st in f.get("steps", [])]
    return {
        "lock": lock_path(rel),
        "stamped": (lock or {}).get("stamped"),
        "commit": (lock or {}).get("commit"),
        "reason": (lock or {}).get("reason"),
        # A proposal is part of the map: editing, adding or removing one edits the map.
        "map_edited": bool(lock) and (lock.get("map_hash") != content_hash(map_bytes) or bool(props_moved)),
        "status": status,
        "coverage": "incomplete" if incomplete else "complete",
        "counts": counts,
        "files": files,
        "proposals": props,
        "stale_surfaces": stale_surfaces,
        "stale_cites": stale_cites,
    }


class StampRefused(MapError):
    """Linked files changed and the map did not: stamping now would hide the change without a word."""


def stamp(root: Path, rel: str, reason: Optional[str] = None) -> Dict[str, Any]:
    """
    Record the hash of every linked file that is in this repo, the map's own hash and the commit, as reviewed now.

    Refuses when linked files changed since the last stamp while the map itself did not, unless ``reason`` says
    why the map still holds ("comment only", "refactor, same controls"). The reason is kept in the lock.
    """
    rel = _rel(root, rel)
    links = compare_links(root, [rel]).get(rel)
    m = _load(root, rel, links=links) if links else load(root, rel)
    fr = m["freshness"]
    changed = [f["path"] for f in fr["files"] if f["state"] in ("changed", "missing")] + [s["key"] for s in (links.moved if links else [])]
    if changed and not fr["map_edited"] and not (reason or "").strip():
        raise StampRefused(
            f"{rel}: {len(changed)} linked files or gestures changed since the stamp and the map did not "
            f"({', '.join(changed[:4])}{'…' if len(changed) > 4 else ''}). See what changed with "
            f"`srcly journeys diff --map {rel}`, update the map, then stamp; or, if the map still holds, "
            f'`srcly journeys stamp --map {rel} --reason "<why>"`.'
        )
    files = {}
    for f in fr["files"]:
        data = read_bytes(root, f["path"])
        if data is not None:
            files[f["path"]] = content_hash(data)
    map_path = _rel_ok(root, rel)
    assert map_path is not None  # load() checked it
    lock = {
        "map": rel,
        "stamped": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
        "map_hash": content_hash(map_path.read_bytes()),
        **({"commit": c} if (c := drift_mod.head(root)) else {}),
        **({"reason": reason.strip()} if (reason or "").strip() else {}),
        "files": dict(sorted(files.items())),
        "proposals": proposal_hashes(root, rel),
        **({"gestures": links.lock} if links and links.lock else {}),
    }
    target = (root / lock_path(rel)).resolve()
    if not target.is_relative_to(root.resolve()):
        raise MapError(f"{rel}: the lock would land outside the repo")
    target.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    return load(root, rel)


def asset(root: Path, rel: str, src: str) -> Optional[Path]:
    """
    A screenshot a map names: relative to the map's ``shots_base`` (itself relative to the map's folder), else to
    the map's folder. Only image files are served. A ``shots_base`` may leave the repo (a throwaway map whose
    pictures stay in a planning folder); srcly is a local server and ``/api/files/content`` already reads any path.
    """
    map_path = _rel_ok(root, rel)
    if map_path is None:
        return None
    base = map_path.parent
    try:
        data = yaml.safe_load(map_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        data = None
    if isinstance(data, dict) and isinstance(data.get("shots_base"), str):
        base = base / data["shots_base"]
    try:
        path = (base / src).resolve()
    except OSError:
        return None
    if not path.is_file() or path.suffix.lower() not in IMAGE_TYPES:
        return None
    return path


def compare_links(root: Path, rels: List[str]) -> Dict[str, gestures_mod.Compared]:
    """
    Each map's ``code:`` links against its stamp, for the maps that have any. The code is scanned once for all of
    them (about 20 s on srcly), and not at all when no code file changed since the stamps.
    """
    maps = []
    for rel in rels:
        try:
            rel, _, data = _read(root, rel)
        except MapError:
            continue  # the load reports it
        if found := gestures_mod.links(data):
            maps.append((rel, found, _read_lock(root, rel)))
    return gestures_mod.compare_all(root, maps)


def render_check(results: List[Dict[str, Any]], verbose: bool = False) -> str:
    """
    One block per map: its status and counts, the files a reviewer acts on (with lost labels and line counts),
    then its problems grouped by rule, each group with the YAML that clears it. Hints are counted, not listed,
    unless ``verbose``.
    """
    lines: List[str] = []
    for m in results:
        fr = m["freshness"]
        if fr["status"] == "unreadable":
            p = m["problems"][0]
            lines += [f"{m['file']}: cannot be read", f"  error bad-yaml  {p['message']}"]
            if p.get("fix"):
                lines.append(f"            {p['fix']}")
            lines.append("")
            continue
        a = m["analysis"]["counts"]
        sev: Dict[str, int] = {}
        for p in m["problems"]:
            sev[p["severity"]] = sev.get(p["severity"], 0) + 1
        status = "not linked to code" if fr["status"] == "no-files" else fr["status"]
        head = f"{m['file']}: {status}"
        if fr.get("stamped"):
            head += f" (stamped {fr['stamped'][:16].replace('T', ' ')}{' at ' + fr['commit'][:8] if fr.get('commit') else ''})"
        lines.append(head)
        lines.append(
            f"  {a['surfaces']} surfaces, {a['moves']} moves, {a['scenarios']} scenarios ({a['paths']} paths) · "
            f"{sev.get('error', 0)} errors, {sev.get('warning', 0)} warnings, {sev.get('hint', 0)} hints"
        )
        if m.get("viewport"):
            lines.append(f"  viewport: {viewport_mod.headline(m['viewport'])} (srcly journeys show --viewport --map {m['file']})")
        mm = [p for p in m["problems"] if p.get("code") == "missing-move"]
        if mm:
            moves = {(p["move"]["from"], p["move"]["to"]) for p in mm if p.get("move")}
            lines.append(f"  {len(mm)} step{'' if len(mm) == 1 else 's'} walk {len(moves)} move{'' if len(moves) == 1 else 's'} the map has no transition for")
        counts = ", ".join(f"{n} {state}" for state, n in sorted(fr["counts"].items()))
        if counts and fr["status"] != "no-files":
            lines.append(f"  linked files: {counts}")
        if fr["status"] == "unstamped":
            lines.append(f"  stamp it once reviewed: srcly journeys stamp --map {m['file']}")
        if fr.get("map_edited"):
            lines.append(f"  the map was edited since the stamp; stamp it once reviewed: srcly journeys stamp --map {m['file']}")
        by_path = {f["path"]: f for f in (m.get("drift") or {}).get("files", [])}
        for f in fr["files"]:
            # Unstamped and current files are the normal case; list only what a reviewer acts on.
            if f["state"] in ("changed", "missing"):
                d = by_path.get(f["path"])
                extra = (f"  +{d['added_lines']} −{d['removed_lines']}" if d.get("baseline", True) else "  (not in Git at the stamp commit)") if d else ""
                lines.append(f"  {f['state']:<8} {f['path']}  ({', '.join(f['surfaces'])}){extra}")
        if any(f["state"] in ("changed", "missing") for f in fr["files"]):
            lines.append(f"  what changed, line by line: srcly journeys diff --map {m['file']}")
        if fr.get("gestures"):
            lines += gestures_mod.render_states(fr["gestures"], fr.get("gestures_failed"))
        elsewhere = fr["counts"].get("not-in-repo", 0)
        if elsewhere:
            lines.append(f"  {elsewhere} linked files are not in this repo (a map of another app); srcly cannot check them")
        groups: Dict[tuple, List[Dict[str, Any]]] = {}
        for p in m["problems"]:
            if p["severity"] == "hint" and not verbose:
                continue
            key = (p["severity"], p.get("code", "map"), json.dumps(p.get("move")) if p.get("move") else p["message"] if p.get("code") != "missing-move" else "")
            groups.setdefault(key, []).append(p)
        order = {"error": 0, "warning": 1, "hint": 2}
        for (severity, code, _), ps in sorted(groups.items(), key=lambda kv: (order.get(kv[0][0], 3), -len(kv[1]), kv[0][1])):
            first = ps[0]
            if code == "missing-move" and first.get("move"):
                titles = {x["id"]: x["title"] for x in m["surfaces"]}
                mv = first["move"]
                at = ", ".join(f"{p['scenario']}/{p['path']} step {p['step']}" for p in ps)
                lines.append(f"  {severity:<7} {code}  {titles.get(mv['from'], mv['from'])} → {titles.get(mv['to'], mv['to'])}: {len(ps)} step{'s' if len(ps) != 1 else ''} ({at})")
            else:
                where = f"[{first['proposal']}] " if first.get("proposal") else ""
                lines.append(f"  {severity:<7} {code}  {where}{first['message']}" + (f"  (+{len(ps) - 1} like it)" if len(ps) > 1 else ""))
            if first.get("fix"):
                lines.extend(f"            {ln}" for ln in str(first["fix"]).splitlines())
        if sev.get("hint") and not verbose:
            lines.append(f"  {sev['hint']} hints (--verbose lists them)")
        lines.append("")
    return "\n".join(lines).rstrip() if lines else f"No maps in {MAP_DIR} or elsewhere under docs/."


def _unreadable(rel: str, message: str) -> Dict[str, Any]:
    """A map that could not be read, shaped like a loaded one so the check reports it with the rest."""
    hint = ""
    if "mapping values are not allowed" in message or "expected ',' or '}'" in message or "while parsing a flow" in message:
        hint = "quote any value with a colon, a comma inside { } or [ ], or a leading quote: turn: \"Clicks it, then waits\""
    return {
        "file": rel,
        "freshness": {"status": "unreadable", "counts": {}, "files": [], "stamped": None},
        "problems": [{"severity": "error", "code": "bad-yaml", "message": message, "fix": hint or None}],
        "analysis": {"counts": {}},
        "drift": None,
    }


def run_check(root: Path, files: List[str], fmt: str, strict: bool = False, verbose: bool = False) -> int:
    """
    `srcly journeys check`: exit 1 when a map needs review (a linked file or gesture changed since its stamp) or has an
    error; with ``strict``, warnings fail it too.
    """
    rels = files or find_maps(root)
    links = compare_links(root, rels)
    results = []
    for r in rels:
        try:
            rel = _rel(root, r)
            results.append(_load(root, rel, links=links[rel]) if rel in links else load(root, r))
        except MapError as exc:
            # A map that does not parse is one failing map among the others, not a crash of the whole check.
            results.append(_unreadable(r, str(exc)))
    if fmt == "json":
        print(json.dumps([{"file": m["file"], "freshness": m["freshness"], "problems": m["problems"], "drift": m.get("drift")} for m in results], indent=2, default=str))
    else:
        print(render_check(results, verbose))
    failing = {"error", "warning"} if strict else {"error"}
    why = []
    for m in results:
        if m["freshness"]["status"] == "needs-review":
            why.append(f"{m['file']} needs review")
        n = sum(1 for p in m["problems"] if p["severity"] in failing)
        if n:
            why.append(f"{m['file']} has {n} {'problem' if strict else 'error'}{'' if n == 1 else 's'}")
    if fmt != "json":
        # Several maps share one exit code: say which one failed it, so a clean map is not blamed for another.
        print(f"\nfail: {'; '.join(why)}" if why else "\nok: every map is fresh with no errors" + (" or warnings" if strict else ""))
    return 1 if why else 0
