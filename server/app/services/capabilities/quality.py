"""
Map quality: warnings that say a valid map is not yet a good one, and the next fixes to make.

- ``oversized-leaf``: a node with no children has more than ``LEAF_LOC`` allocated LOC or
  ``LEAF_FILES`` files. Split it into steps.
- ``unrelated-test``: a linked unit test imports none of the code the node or its descendants
  claim, directly or through one file (the static import graph; the hop lets an integration test
  reach the code through the server or module it drives). A borrowed test makes the coverage numbers lie. End-to-end tests
  (``e2e/``, ``playwright/``, ``cypress/``) drive the app, not its files, so they are left out, and
  so is a test that imports no repo file or whose imports Srcly cannot read. An import through a
  barrel counts for the barrel as well as the file that defines the name.
- ``shared-file``: a code file claimed whole by several nodes. Narrow it with ``only:``, or give it
  to the parent. A file every owner narrows with ``only:`` is shared on purpose.
- ``long-promise``: a promise outside 1 to 2 sentences.

All are warnings: they never fail the check. ``next_fixes`` takes the worst of each rule in turn
(borrowed tests, then oversized leaves, shared files and long promises), largest LOC first.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services.capabilities.model import CODE_ROLES, CapabilityMap, Diagnostic

LEAF_LOC = 3000
LEAF_FILES = 30
NEXT_FIXES = 10
E2E_DIRS = {"e2e", "playwright", "cypress"}
RULES = ("unrelated-test", "oversized-leaf", "shared-file", "long-promise")  # next-fix order

# A sentence ends at . ! or ?, maybe closed by a quote or a parenthesis, before a space. The next
# sentence may start in lower case ("iOS shows ..."); an abbreviation does not end one.
_SENTENCE_END = re.compile(r"(?<=[.!?])[\"'\u201d\u2019)]*\s+")
# Never the end of a sentence: a title before a name, or an abbreviation inside a clause.
_NEVER_ENDS = re.compile(r"\b(?:e\.g|i\.e|vs|approx|incl|Dr|Mr|Mrs|Ms|Prof|St)\.$", re.IGNORECASE)
# Ends a sentence only when the next part starts with a capital: "PDF, CSV, etc. Open it."
_MAY_END = re.compile(r"\b(?:etc|Inc|Ltd)\.$", re.IGNORECASE)


def sentences(text: str) -> int:
    parts = [p for p in _SENTENCE_END.split(text.strip()) if p]
    count = 0
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if last or not (_NEVER_ENDS.search(part) or (_MAY_END.search(part) and not parts[i + 1][:1].isupper())):
            count += 1
    return count


def _graph(root: Path) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]]]:
    from app.services.capabilities import links

    try:
        return links.imports(root), links.through_barrels(root)
    except Exception:  # the graph is a hint here; a parser failure must not fail the check
        return {}, {}


def assess(
    root: Path,
    cmap: CapabilityMap,
    nodes_json: Dict[str, Dict[str, Any]],
    claimants: Dict[str, List[str]],
    sizes: Dict[str, int],
) -> tuple[List[Diagnostic], List[Dict[str, Any]]]:
    """The quality warnings, and the next fixes. Sets each node's ``quality`` in ``nodes_json``."""
    diags: List[Diagnostic] = []
    impact: Dict[int, float] = {}  # id(diagnostic) → LOC behind it, to rank the fixes

    def add(d: Diagnostic, loc: float) -> None:
        diags.append(d)
        impact[id(d)] = loc

    deps: Optional[Dict[str, Set[str]]] = None
    barrels: Dict[str, Set[str]] = {}
    users: Dict[str, Set[str]] = {}
    subtree: Dict[str, Set[str]] = {}

    def code_below(cid: str) -> Set[str]:
        if cid not in subtree:
            n = cmap.nodes[cid]
            subtree[cid] = set(n.code_paths()).union(*(code_below(c) for c in n.children))
        return subtree[cid]

    for cid, n in cmap.nodes.items():
        js = nodes_json[cid]
        loc = js["loc"]
        if not n.children and (loc["direct"] > LEAF_LOC or loc["files"] > LEAF_FILES):
            add(
                Diagnostic(
                    "oversized-leaf",
                    "warning",
                    f"{loc['direct']:,.0f} LOC in {loc['files']} files with no children (over {LEAF_LOC:,} LOC or {LEAF_FILES} files)",
                    file=n.file,
                    node=cid,
                    suggestion="split it into child capabilities, one per step or screen",
                ),
                loc["direct"],
            )
        count = sentences(n.promise) if n.promise else 1
        if count > 2:
            add(
                Diagnostic(
                    "long-promise",
                    "warning",
                    f"the promise has {count} sentences; keep it to 1 or 2",
                    file=n.file,
                    node=cid,
                    suggestion="move the mechanism to how:, and keep what a person can do or see",
                ),
                0,
            )
        own = code_below(cid)
        tests = [r for r in js["refs"] if r["role"] == "tests" and r["resolves"] and r.get("class") == "test"]
        unit = [r for r in tests if not E2E_DIRS & set(r["path"].split("/")[:-1])]
        if own and unit:
            if deps is None:
                deps, barrels = _graph(root)
                for src, targets in deps.items():
                    for t in targets:
                        users.setdefault(t, set()).add(src)
            for r in unit:
                direct = deps.get(r["path"])
                if not direct:
                    continue  # unread, or imports no repo file: nothing to judge
                reach = direct.union(*(deps.get(x, set()) for x in direct))
                # An import through a barrel names its defining file; the barrel the test wrote may be the claimed entry.
                reach |= {b for t in barrels.get(r["path"], ()) for b in users.get(t, ())}
                if not reach & own:
                    add(
                        Diagnostic(
                            "unrelated-test",
                            "warning",
                            f"tests: {r['path']} imports none of the code this capability claims, directly or through one file",
                            file=n.file,
                            node=cid,
                            path=r["path"],
                            suggestion="link the test that exercises this code, or state: untested with a reason",
                        ),
                        loc["direct"],
                    )

    owners_whole: Dict[str, List[str]] = {}
    for cid, n in cmap.nodes.items():
        for r in n.refs:
            if r.role in CODE_ROLES and r.only is None and r.path in sizes:
                owners_whole.setdefault(r.path, []).append(cid)
    for p, owners in sorted(claimants.items()):
        if p in sizes and len(owners) > 1 and p in owners_whole:
            add(
                Diagnostic(
                    "shared-file",
                    "warning",
                    f"{p} ({sizes[p]:,} LOC) has {len(owners)} owners: {', '.join(owners)}",
                    file=cmap.nodes[owners[0]].file,
                    node=owners[0],
                    path=p,
                    suggestion="narrow each claim with only:, or claim it once on the shared parent",
                ),
                sizes[p],
            )

    per_node: Dict[str, List[str]] = {cid: [] for cid in cmap.nodes}
    for d in diags:
        if d.rule == "shared-file":
            for cid in claimants[d.path]:
                per_node[cid].append(d.rule)
        else:
            per_node[d.node].append(d.rule)
    for cid, rules in per_node.items():
        nodes_json[cid]["quality"] = {"issues": len(rules), "rules": sorted(set(rules))}

    queues = [sorted((d for d in diags if d.rule == rule), key=lambda d: (-impact[id(d)], d.node or "", d.path or "")) for rule in RULES]
    ranked: List[Diagnostic] = []
    while len(ranked) < NEXT_FIXES and any(queues):
        ranked += [q.pop(0) for q in queues if q][: NEXT_FIXES - len(ranked)]
    fixes = [{**d.to_json(), "loc": round(impact[id(d)])} for d in ranked]
    return diags, fixes
