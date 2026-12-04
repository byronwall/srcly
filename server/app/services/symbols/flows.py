"""
Flows: what a reader must open to follow one entry point through the code.

A flow starts at an entry function and follows its static calls (``call`` and ``instantiate``
references) up to ``DEPTH`` hops. Its files are every file a function of that call tree is
declared in, each with the fewest hops it takes to reach it. Everything the Flows view shows
(the count per flow, the dots on the map, shared files, files that travel together) is counted
from that one list.

The unit is a function or method. A function nested in another one (a callback, a local helper)
is part of the function that holds it, so its calls count as that function's calls.

Entries come in groups:

- ``Entry points``: call-graph roots, functions nothing else calls (outside tests) that call
  something themselves. Works on any repo with no setup: route handlers, pages, scripts.
- Groups named in ``srcly.toml`` ``[flows]``. A list of globs over symbol ids names the entries
  themselves; a table ``{ called_by = [...] }`` names the functions that the matched symbols call,
  for code that registers its entries (``register*Tools`` calling one function per tool).

The call tree is static. Calls through a registry, a map of handlers or any dynamic dispatch are
not followed, so a flow can open more files at run time than it shows here. A call resolved by
name alone can also point at the wrong method. The view says both.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from typing import Callable, Dict, List, Optional, Set, Tuple

from app.services.symbols.index import SymbolIndex

DEPTH = 4
ROOTS = "Entry points"
UNITS = ("function", "method")


@dataclass
class Flow:
    id: str
    name: str
    file: str
    line: int
    functions: int  # distinct functions in the call tree, the entry included
    files: List[Tuple[str, int]]  # (file, fewest hops to reach it), in first-visit order
    cut: int = 0  # calls not followed because the tree stopped at DEPTH


@dataclass
class FlowGroup:
    name: str
    source: str  # "roots" or "config"
    entries: List[str] = field(default_factory=list)
    dropped: int = 0  # entries whose whole call tree stays in one file


def shared_at(flows: int) -> int:
    """A file read by this many flows or more is shared code: 1 flow in 10, at least 3."""
    return max(3, math.ceil(flows / 10))


class CallGraph:
    """Calls between units, in source order, tests left out."""

    def __init__(self, index: SymbolIndex):
        self.index = index
        S = index.symbols
        self.unit: Dict[str, Optional[str]] = {}
        self.calls: Dict[str, List[str]] = defaultdict(list)
        self.callers: Dict[str, Set[str]] = defaultdict(set)
        site: Dict[Tuple[str, str], int] = {}
        for r in index.references:
            if r.kind not in ("call", "instantiate"):
                continue
            a, b = self.unit_of(r.source), self.unit_of(self._callee(r.target))
            if not a or not b or a == b:
                continue
            if index.is_test(S[a]) or index.is_test(S[b]):
                continue
            self.callers[b].add(a)
            key = (a, b)
            if key not in site:
                self.calls[a].append(b)
                site[key] = r.line
            else:
                site[key] = min(site[key], r.line)
        for a, targets in self.calls.items():
            targets.sort(key=lambda t: (site[(a, t)], t))

    def _callee(self, sid: str) -> str:
        """``new X()`` runs X's own constructor (``__init__`` in Python), so a class with one stands
        for it. A class without one stays the callee: its file is still read."""
        s = self.index.symbols.get(sid)
        if s and s.kind == "class":
            ctor = f"{sid}.__init__" if s.file.endswith((".py", ".pyi")) else f"{sid}.constructor"
            if ctor in self.index.symbols:
                return ctor
        return sid

    def unit_of(self, sid: str) -> Optional[str]:
        """The function or method that holds ``sid``: itself, or the outermost function it is nested in."""
        if sid in self.unit:
            return self.unit[sid]
        S = self.index.symbols
        s = S.get(sid)
        # A class is a unit only as the target of ``new``: it has no constructor of its own.
        found = s.id if s and (s.kind in UNITS or (s.kind == "class" and s.id == sid)) else None
        seen = 0
        while s and s.container and s.container in S and seen < 50:
            parent = S[s.container]
            if parent.kind not in UNITS:
                break
            found, s = parent.id, parent
            seen += 1
        self.unit[sid] = found
        return found

    def roots(self) -> List[str]:
        S = self.index.symbols
        return sorted(
            i for i, s in S.items()
            if s.kind in UNITS and self.unit_of(i) == i and not self.index.is_test(s) and not self.callers.get(i) and self.calls.get(i)
        )

    def walk(self, entry: str) -> Flow:
        S = self.index.symbols
        depth: Dict[str, int] = {}
        order: List[str] = []
        seen: Set[str] = set()
        cut = 0
        # Breadth first, so each function (and so each file) gets its fewest hops.
        frontier = [entry]
        seen.add(entry)
        d = 0
        while frontier:
            nxt: List[str] = []
            for i in frontier:
                f = S[i].file
                if f not in depth:
                    depth[f] = d
                    order.append(f)
                for c in self.calls.get(i, ()):
                    if c in seen:
                        continue
                    if d >= DEPTH:
                        cut += 1
                        continue
                    seen.add(c)
                    nxt.append(c)
            frontier = nxt
            d += 1
        e = S[entry]
        return Flow(id=entry, name=e.name, file=e.file, line=e.line, functions=len(seen), files=[(f, depth[f]) for f in order], cut=cut)


def groups(graph: CallGraph, config: Tuple[Tuple[str, object], ...], rel: Callable[[str], str] = lambda p: p) -> List[FlowGroup]:
    """Configured groups in file order, then the call-graph roots. ``rel`` turns a symbol id into
    the Git-root-relative form the ``srcly.toml`` globs are written in."""
    S = graph.index.symbols

    def match(sid: str, globs: List[str]) -> bool:
        # The path part follows the config's pathlib rules (``*`` stays in one folder, ``**`` spans
        # folders); the symbol part after ``#`` is a plain glob.
        file, _, name = sid.partition("#")
        path = PurePosixPath(rel(file))
        for g in globs:
            gfile, _, gname = g.partition("#")
            if path.full_match(gfile) and fnmatchcase(name, gname or "*"):
                return True
        return False

    out: List[FlowGroup] = []
    for name, spec in config:
        if isinstance(spec, dict):
            globs = _globs(spec.get("called_by"))
            # Matched symbols as call units: a nested match stands for the function holding it.
            hosts = {u for i in S if match(i, globs) if (u := graph.unit_of(i))}
            # A host that calls another host (one registrar calling the next) is no entry.
            entries = list(dict.fromkeys(c for h in sorted(hosts) for c in graph.calls.get(h, ()) if c not in hosts and S[c].kind in UNITS))
        else:
            globs = _globs(spec)
            entries = sorted({i for i in S if S[i].kind in UNITS and match(i, globs) and graph.unit_of(i) == i})
        out.append(FlowGroup(name=str(name), source="config", entries=entries))
    out.append(FlowGroup(name=ROOTS, source="roots", entries=graph.roots()))
    return out


def _globs(value: object) -> List[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [g for g in value if isinstance(g, str) and g]
    return []


def flows_of(graph: CallGraph, group: FlowGroup) -> List[Flow]:
    """The group's flows that cross files, most files first."""
    out = []
    for e in group.entries:
        f = graph.walk(e)
        if len(f.files) < 2:
            group.dropped += 1
            continue
        out.append(f)
    out.sort(key=lambda f: (-len(f.files), -f.functions, f.name, f.id))
    return out


def together(flows: List[Flow], shared: int) -> List[Tuple[List[str], int]]:
    """Files no flow reads apart: the same set of flows reads each, and at least ``shared // 2``
    (2 or more) of them do. Shared files are left out; they are hidden, not merged."""
    readers: Dict[str, Set[int]] = defaultdict(set)
    for n, f in enumerate(flows):
        for file, _ in f.files:
            readers[file].add(n)
    least = max(2, shared // 2)
    by_set: Dict[frozenset, List[str]] = defaultdict(list)
    for file, who in readers.items():
        if least <= len(who) < shared:
            by_set[frozenset(who)].append(file)
    out = [(sorted(files), len(who)) for who, files in by_set.items() if len(files) > 1]
    out.sort(key=lambda g: (-(len(g[0]) - 1) * g[1], g[0]))
    return out
