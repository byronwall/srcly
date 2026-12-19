"""
Capability facts for the CLI output agents read: the ``## Capabilities`` section of ``report.md``,
``explain --capability``, and the "Capabilities touched" block of ``compare`` and ``changes``.

Every number comes from ``check.check`` (its ``nodes``, ``loc``, ``refs`` and diagnostics); this
module only selects and ranks. A repo with no ``docs/capabilities/*.yaml`` gets no block.
"""

from __future__ import annotations

import difflib
import shlex
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from app.services import analysis
from app.services.capabilities.check import check, code_sizes
from app.services.capabilities.model import AREA_DIR, CODE_ROLES, is_area_file
from app.services.compare.git_refs import run_git

WEAKEST_SHOWN = 10
TOPS_SHOWN = 25
TARGETS_SHOWN = 3


def has_map(root: Path, sha: Optional[str] = None) -> bool:
    """
    Area files the check would read: in commit ``sha``, or in ``root``'s working tree (tracked, or
    untracked and not ignored). A folder with no ``.yaml`` on disk asks Git nothing.
    """
    if sha is None:
        if not any((root / AREA_DIR).glob("*.yaml")):
            return False
        out = run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", AREA_DIR)
        return any(is_area_file(n) and (root / n).is_file() for n in out.split("\0"))
    out = run_git(root, "ls-tree", "-z", "--name-only", sha, f"{AREA_DIR}/")
    return any(is_area_file(n) for n in out.split("\0"))


def _reason(exc: BaseException) -> str:
    return str(exc) or type(exc).__name__


def _code_files(node: Dict[str, Any]) -> Dict[str, int]:
    """Path → LOC of the eligible code a node claims itself. A file emptied to 0 LOC is still eligible: it has a ``loc`` key."""
    return {r["path"]: r["loc"] for r in node["refs"] if r["role"] in CODE_ROLES and r.get("loc") is not None}


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def _density(value: Optional[float]) -> str:
    return "N/A" if value is None else f"{value:g}"


# -- report.md ------------------------------------------------------------------


def report_section(
    root: Path, findings: List[Dict[str, Any]], start_at, *, command: str = "srcly explain .", scan: Optional[Dict[str, Any]] = None
) -> str:
    """
    ``report.md``'s section, or "" with no map. ``findings`` is the report's queue over every ranked
    file (``build_findings`` with no limit), so a capability's top finding is the report's own.
    ``scan`` is the report's own scan tree, so the check does not load it again.
    """
    root = root.resolve()
    lines = ["## Capabilities", ""]
    # An optional section: whatever stops the check, the report is still written.
    try:
        if not has_map(root):
            return ""
        result = check(root, None, sizes=code_sizes(scan, root) if scan is not None else None, graph_rules=False)
    except (Exception, SystemExit) as exc:  # not a repository root, Git failed, or the check did
        return "\n".join([*lines, f"Not checked: {_reason(exc)}", ""])
    if result["status"] != "checked":  # e.g. the only area file's spelling differs from Git's
        return ""
    loc = result["loc"]
    lines.append(
        f"{len(result['nodes'])} capabilities in `{AREA_DIR}/` claim {loc['claimed_pct']}% of the eligible code "
        f"({loc['claimed']:,.0f} of {loc['eligible']:,} LOC, {loc['claimed_files']:,} of {loc['eligible_files']:,} files)."
        + (f" The map has {result['counts']['error']} check errors: run `srcly capabilities check`." if result["counts"]["error"] else "")
        + f" Drill in with `{command} --capability <id>`."
    )
    sized = [n for n in result["nodes"] if n["state"] != "planned" and n["tests"]["lines_per_100_loc"] is not None]
    weakest = sorted(sized, key=lambda n: (n["tests"]["lines_per_100_loc"], -n["loc"]["direct"], n["id"]))[:WEAKEST_SHOWN]
    lines += [
        "",
        "### Weakest tested",
        "",
        "Linked test lines per 100 LOC of the capability's own code: a size of what is linked, not coverage.",
        "",
        "| Capability | Test lines / 100 LOC | Own LOC | Tests resolved |",
        "| --- | ---: | ---: | ---: |",
        *(
            f"| `{n['id']}` {_cell(n['title'])} | {'untested' if n['state'] == 'untested' else _density(n['tests']['lines_per_100_loc'])} | {n['loc']['direct']:,.0f} "
            f"| {n['tests']['resolved']}/{n['tests']['linked']} |"
            for n in weakest
        ),
    ]
    tops: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for n in result["nodes"]:
        own = _code_files(n)
        # A finding names its own file and the byte-identical copies it stands for: it is each one's top finding.
        top = next((f for f in findings if own.keys() & {f["path"], *f.get("copies", ())}), None)
        if top:
            tops.append((n, top))
    tops.sort(key=lambda pair: (-pair[1]["score"], pair[0]["id"]))
    lines += [
        "",
        "### Top finding per capability",
        "",
        f"The highest-scoring file each capability claims, worst first. {len(tops)} capabilities have a ranked file.",
        "",
        "| Capability | Priority | File | Why | Start at |",
        "| --- | --- | --- | --- | --- |",
        *(
            f"| `{n['id']}` | {f['priority']} | `{f['path']}` | {_cell(f['reason'])} | `{start_at(f)}` |"
            for n, f in tops[:TOPS_SHOWN]
        ),
        *([f"| +{len(tops) - TOPS_SHOWN} more | | | `explain --capability <id>` lists each one's targets | |"] if len(tops) > TOPS_SHOWN else []),
    ]
    return "\n".join(lines) + "\n"


# -- explain --capability ---------------------------------------------------------


def explain(root: Path, cid: str, ranked: List[Dict[str, Any]], brief) -> Dict[str, Any]:
    """
    One capability. ``ranked`` is ``rank_nodes`` over files; ``brief`` renders one as a target.
    Refactor targets come from the capability's own code and its descendants'.
    """
    root = root.resolve()
    result = check(root, None) if has_map(root) else None
    if result is None or result["status"] != "checked":
        raise LookupError(f"No area files under {AREA_DIR}/ in {root}; --capability needs a capabilities map.")
    nodes = {n["id"]: n for n in result["nodes"]}
    node = nodes.get(cid)
    if node is None:
        close = difflib.get_close_matches(cid, nodes, n=5, cutoff=0.4) or sorted(nodes)[:8]
        raise LookupError(f"No capability {cid!r} in {AREA_DIR}/. Closest: {', '.join(close)}. `srcly capabilities check` lists all.")

    subtree, stack = set(), [cid]
    while stack:
        current = nodes[stack.pop()]
        subtree.update(_code_files(current))
        stack.extend(current["children"])
    targets = [item for item in ranked if item["path"] in subtree and item["file_class"] == "code"]
    return {
        "kind": "capability",
        "id": cid,
        "file": node["file"],
        "title": node["title"],
        "promise": node["promise"],
        "state": node["state"],
        "parent": node["parent"],
        "children": [
            {"id": c, "title": nodes[c]["title"], "loc": nodes[c]["loc"], "tests": nodes[c]["tests"]} for c in node["children"]
        ],
        "loc": node["loc"],
        "tests": node["tests"],
        "files": [r for r in node["refs"] if r["role"] in CODE_ROLES],
        "test_files": [r for r in node["refs"] if r["role"] == "tests"],
        "docs": node["docs"],
        "refactor_targets": [brief(item) for item in targets[:TARGETS_SHOWN]],
        "diagnostics": [d for d in result["diagnostics"] if d.get("node") == cid],
    }


def _ref_line(ref: Dict[str, Any]) -> str:
    parts = [ref["role"]]
    if "loc" in ref:
        parts.append(f"{ref['loc']:,} LOC in the file")
    if ref.get("only"):
        parts.append("only " + ", ".join(a["name"] for a in ref["only"]))
    if not ref["resolves"]:
        parts.append("does not resolve")
    line = f"- `{ref['path']}`: {'; '.join(parts)}"
    if ref.get("description"):
        return f"{line}. {ref['description']}"
    if ref.get("summary"):
        s = ref["summary"]
        return f"{line}. Generated{', may be stale' if s['stale'] else ''}: {s['text']}"
    return line


def render_explain(payload: Dict[str, Any], *, command: str = "srcly explain .") -> str:
    loc, tests = payload["loc"], payload["tests"]
    lines = [f"# srcly explain {payload['id']} (capability)", "", f"**{payload['title']}** ({payload['state']}, {payload['file']})", ""]
    if payload["promise"]:
        lines += [f"Promise: {' '.join(payload['promise'].split())}", ""]
    lines.append(
        f"Own code: {loc['direct']:,.0f} allocated LOC in {loc['files']} files"
        + (f" ({loc['total']:,.0f} with its children)" if payload["children"] else "")
        + f". Tests: {tests['resolved']} of {tests['linked']} resolve, {tests['unit_lines']:,} unit and {tests['e2e_lines']:,} end-to-end lines; "
        f"{_density(tests['lines_per_100_loc'])} test lines per 100 LOC."
    )
    if payload["parent"]:
        lines.append(f"Parent: `{payload['parent']}`.")
    if payload["diagnostics"]:
        lines += ["", "## Check findings", "", *(f"- {d['severity']} [{d['rule']}] {d['message']}" for d in payload["diagnostics"])]
    if payload["children"]:
        lines += ["", "## Children", "", "| Capability | LOC | Test lines / 100 LOC |", "| --- | ---: | ---: |"]
        lines += [
            f"| `{c['id']}` {_cell(c['title'])} | {c['loc']['total']:,.0f} | {_density(c['tests']['lines_per_100_loc'])} |"
            for c in payload["children"]
        ]
    lines += ["", "## Files", "", *([_ref_line(r) for r in payload["files"]] or ["None of its own."])]
    inherited = [i for i in tests.get("inherited_from", []) if i["resolves"]]
    lines += ["", "## Tests", "", *([_ref_line(r) for r in payload["test_files"]] or ["None of its own."])]
    if inherited:
        lines += [
            "",
            f"Covered end to end by {tests['inherited_lines']:,} inherited lines (an ancestor's `scope: subtree` tests; not in the density):",
            *(f"- `{i['path']}` from `{i['node']}`" for i in inherited),
        ]
    if payload["docs"]:
        lines += ["", "## Docs", "", *(f"- `{d}`" for d in payload["docs"])]
    scope = "its own and its children's files" if payload["children"] else "its files"
    lines += ["", f"## Top refactor targets in {scope}", ""]
    if payload["refactor_targets"]:
        lines += ["| Score | Start at | Why |", "| ---: | --- | --- |"]
        lines += [f"| {t['score']} | `{t['start_at']}` | {_cell(t['why'])} |" for t in payload["refactor_targets"]]
    else:
        lines.append("No ranked code files.")
    if payload.get("analysis_line"):
        lines += ["", payload["analysis_line"]]
    if payload["refactor_targets"]:
        lines += ["", f"Next: `{command} --at {shlex.quote(payload['refactor_targets'][0]['path'])}`"]
    return "\n".join(lines) + "\n"


# -- compare and changes ----------------------------------------------------------


def file_share(added: int, deleted: int, loc: int) -> float:
    """A file's changed share: changed lines over its LOC, at most all of it (``fileShare`` in the UI)."""
    return min(1.0, (added + deleted) / max(1, loc))


def changed_shares(nodes: Iterable[Dict[str, Any]], lines: Dict[str, Tuple[int, int]]) -> Dict[str, Tuple[float, List[str]]]:
    """
    ID → (share of its allocated code that changed, its changed files). The Capabilities view's
    "Changed since" rule (``changedShares`` in ``client/src/viz/capabilities/model.ts``): a shared
    file counts toward each claimant by its allocated part; a capability with no changed file is absent.
    """
    nodes = list(nodes)
    claimants: Dict[str, int] = {}
    for n in nodes:
        for p in _code_files(n):
            claimants[p] = claimants.get(p, 0) + 1
    out: Dict[str, Tuple[float, List[str]]] = {}
    for n in nodes:
        own = _code_files(n)
        hit = [p for p in own if p in lines]
        if not hit:
            continue
        total = sum(loc / claimants[p] for p, loc in own.items())
        # A capability whose code is all 0 LOC has nothing allocated: a zero share, but it still lists the file.
        share = sum(file_share(*lines[p], own[p]) * own[p] / claimants[p] for p in hit) / total if total else 0.0
        out[n["id"]] = (share, sorted(hit, key=lambda p: (-sum(lines[p]), p)))
    return out


def touched(
    repo: Path,
    base: str,
    head_sha: Optional[str],
    changes: Callable[[], Iterable[Tuple[str, Optional[str], int, int]]],
    *,
    head_tree: Optional[Dict[str, Any]] = None,
    on_start: Callable[[], None] = lambda: None,
) -> Optional[Dict[str, Any]]:
    """
    The capabilities a change touches, or None when the head has no map. ``base`` is the commit or
    tree the command diffs from, and ``changes`` that diff as ``(path, old path, added, deleted)``,
    read only for a mapped head. The map and sizes are the head's: ``head_sha`` is checked out for
    the check, None means ``repo``'s working tree. ``head_tree`` is the head's scan tree when the
    caller already has it.

    A capability is listed when code it claims changed, or when a linked test was deleted
    in a file the change touches (``deleted-test``). A failure gives an ``unavailable`` block,
    never a failed command.
    """
    from app.services.compare.snapshots import snapshot_checkout

    try:
        if not has_map(repo, head_sha):
            return None
        on_start()
        diff = list(changes())
        if head_sha is None:
            result = _check_head(repo, base, head_tree)
        else:
            # Always a checkout: the live folder can differ from the commit in ways Git status hides.
            with snapshot_checkout(repo, head_sha) as checkout:
                # Scanned here, not through ``check``, so a temporary folder gets no analysis cache entry.
                tree = head_tree or analysis.scan_codebase(checkout, verbose=False).model_dump(mode="json", by_alias=True)
                result = _check_head(checkout, base, tree)
        if result["status"] != "checked":
            return None
        return {"status": "ok", "touched": _rows(result, diff)}
    except (Exception, SystemExit) as exc:
        return {"status": "unavailable", "reason": _reason(exc), "touched": []}


def _rows(result: Dict[str, Any], changes: List[Tuple[str, Optional[str], int, int]]) -> List[Dict[str, Any]]:
    lines = {path: (added, deleted) for path, _old, added, deleted in changes}
    paths: Set[str] = {p for path, old, *_ in changes for p in (path, old) if p}
    deleted: Dict[str, List[Dict[str, str]]] = {}
    for d in result["diagnostics"]:
        if d["rule"] == "deleted-test" and d["path"] in paths:
            deleted.setdefault(d["node"], []).append({"path": d["path"], "message": d["message"]})
    nodes = {n["id"]: n for n in result["nodes"]}
    shares = changed_shares(nodes.values(), lines)
    rows = []
    # A capability the base map had and the head dropped still lists its deleted tests, with no size.
    for cid in {*shares, *deleted}:
        node = nodes.get(cid)
        share, files = shares.get(cid, (0.0, []))
        rows.append(
            {
                "id": cid,
                "title": node["title"] if node else None,
                "promise": node["promise"] if node else None,
                "changedShare": round(share, 4) if node else None,
                "changedFiles": files,
                "testLinesPer100Loc": node["tests"]["lines_per_100_loc"] if node else None,
                "deletedTests": deleted.get(cid, []),
            }
        )
    rows.sort(key=lambda r: (-(r["changedShare"] or 0), r["id"]))
    return rows


def _check_head(root: Path, base: str, tree: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    sizes = None if tree is None else code_sizes(tree, root.resolve())
    return check(root, base, sizes=sizes, exact_base=True)


def _percent(share: float) -> str:
    return "<1%" if 0 < share < 0.01 else f"{round(share * 100)}%"


def render_touched(block: Dict[str, Any]) -> str:
    """The block as Markdown that drops into a PR body."""
    lines = ["## Capabilities touched", ""]
    if block["status"] != "ok":
        return "\n".join([*lines, f"Not checked: {block['reason']}", ""])
    if not block["touched"]:
        return "\n".join([*lines, "No capability's code changed.", ""])
    for row in block["touched"]:
        if row["title"] is None:
            lines.append(f"- `{row['id']}`: no longer in the map")
        else:
            density = row["testLinesPer100Loc"]
            tests = "test lines per 100 LOC N/A" if density is None else f"{density:g} test lines per 100 LOC"
            lines.append(f"- **{row['title']}** (`{row['id']}`): {_percent(row['changedShare'])} of its code changed · {tests}")
            if row["promise"]:
                lines.append(f"  - Promise: {' '.join(row['promise'].split())}")
        lines.extend(f"  - Review (`deleted-test`): {d['message']}" for d in row["deletedTests"])
    return "\n".join(lines) + "\n"
