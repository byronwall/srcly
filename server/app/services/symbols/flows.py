"""
Flows: what a reader must open to follow one entry point through the code.

A flow starts at an entry function and follows its static calls (``call`` and ``instantiate``
references) up to ``DEPTH`` hops. Its files are every file a function of that call tree is
declared in, each with the fewest hops it takes to reach it. Everything the Flows view shows
(the count per flow, the dots on the map, shared files, files that travel together) is counted
from that one list.

The unit is a function or method. A function nested in another one (a callback, a local helper)
is part of the function that holds it, so its calls count as that function's calls.

``new X()`` runs X's constructor: its own one, with the calls of X's instance field initializers,
or the class itself when it declares none. A class with no constructor of its own then runs the
one it inherits. A call a function makes to itself is no edge: the reader shows it as a row, and
no count changes. So is a call a nested helper makes to itself, shown under the function that holds it.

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
from collections import defaultdict, deque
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
class TreeRow:
    """One line of a flow read in call order: a function, or a call to one shown elsewhere."""

    id: str
    depth: int
    # "open": the function is read here. "again": it was read above. "later": it is read below,
    # under the caller that reaches it in fewer hops. "recursion": it is one of this row's own
    # callers. "cut": the tree stopped at DEPTH, so it is not read at all.
    state: str
    at: List[int]  # the lines in the caller that call it; empty for the entry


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
        # (caller, callee) -> the caller's lines that make the call.
        self.sites: Dict[Tuple[str, str], List[int]] = defaultdict(list)
        # unit -> the lines where it calls itself. No edge: only the reader shows them.
        self.recursion: Dict[str, List[int]] = defaultdict(list)
        # unit -> a function nested in it -> the lines where that function calls itself.
        self.inner: Dict[str, Dict[str, List[int]]] = defaultdict(lambda: defaultdict(list))
        # A constructor with its class's field initializers: the lines a reader needs for it.
        self.spans: Dict[str, Tuple[int, int]] = {}
        # Python class id -> its method resolution order (None: no consistent order).
        self.mros: Dict[str, Optional[List[str]]] = {}
        # (class, base constructor): a class with no constructor of its own runs its base's at once,
        # so the step costs no hop. Each class still costs one when it has code to read.
        self.free: Set[Tuple[str, str]] = set()
        for r in index.references:
            if r.kind in ("call", "instantiate"):
                self._add(r.source, r.target, r.line)
        for sid, lines in index.self_calls.items():
            for line in lines:
                self._add(sid, sid, line)
        # A class with no constructor of its own runs the one it inherits.
        for s in list(S.values()):
            if s.kind == "class" and self._callee(s.id) == s.id:
                base = self._inherited(s.id)
                if base:
                    at = next((r.line for r in (index.references[n] for n in index.out.get(s.id, ())) if r.kind == "extends" and r.target == base), s.line)
                    self._add(s.id, base, at)
                    self.free.add((s.id, self._callee(base)))
        # Python: `super().__init__()` runs the next class with an `__init__` in the constructed
        # class's order, which can be a sibling base (`P(Mixin, Task)`: Mixin's reaches Task's).
        for s in list(S.values()):
            if s.kind == "class" and s.language == "py":
                self._super_inits(s.id)
        for lines in [*self.sites.values(), *self.recursion.values(), *(ls for d in self.inner.values() for ls in d.values())]:
            lines[:] = sorted(set(lines))
        for a, targets in self.calls.items():
            targets.sort(key=lambda t: (self.sites[(a, t)][0], t))

    def _add(self, source: str, target: str, line: int) -> None:
        S = self.index.symbols
        callee = self._callee(target)
        a, b = self._caller(source), self.unit_of(callee)
        if not a or not b:
            return
        if self.index.is_test(S[a]) or self.index.is_test(S[b]):
            return
        if a != self.unit_of(source):
            # A field initializer is outside its constructor's lines.
            lo, hi = self.span(a)
            self.spans[a] = (min(lo, line), max(hi, line))
        if a == b:
            # A call back into the function itself. A call to a helper nested in it is not one,
            # unless it comes from inside that helper: the helper calls itself.
            if callee == a:
                self.recursion[a].append(line)
            elif self._inside(source, callee):
                self.inner[a][callee].append(line)
            return
        self.callers[b].add(a)
        if (a, b) not in self.sites:
            self.calls[a].append(b)
        self.sites[(a, b)].append(line)

    def _inside(self, sid: str, holder: str) -> bool:
        """Whether ``sid`` is ``holder`` or nested in it."""
        S = self.index.symbols
        for _ in range(50):
            if sid == holder:
                return True
            s = S.get(sid)
            if not s or not s.container:
                return False
            sid = s.container
        return False

    def span(self, unit: str) -> Tuple[int, int]:
        """The lines to read for a unit: every line that makes one of its calls is inside."""
        s = self.index.symbols[unit]
        return self.spans.get(unit, (s.line, s.end_line))

    def _callee(self, sid: str) -> str:
        """``new X()`` runs X's own constructor (``__init__`` in Python), so a class with one stands
        for it. A class without one stays the callee: its file is still read."""
        S = self.index.symbols
        s = S.get(sid)
        if s and s.kind == "class":
            ctor = S.get(f"{sid}.__init__" if s.language == "py" else f"{sid}.constructor")
            # `static constructor() {}` is a method with that name, not the constructor.
            if ctor is not None and ctor.kind == "method" and not ctor.static:
                return ctor.id
        return sid

    def _caller(self, sid: str) -> Optional[str]:
        """The unit a reference's source runs in. An instance field's initializer runs when its
        class is constructed; a static one runs once, when the class is declared."""
        S = self.index.symbols
        s = S.get(sid)
        cls = S.get(s.container or "") if s else None
        if s and cls and s.kind == "field" and cls.kind == "class":
            if s.language == "py":
                # A Python class body runs where the class is defined: in the function that holds it, else at import.
                holder = self.unit_of(cls.id)
                return holder if holder != cls.id else None
            if not s.static:
                return self.unit_of(self._callee(cls.id))
        return self.unit_of(sid)

    def _inherited(self, sid: str) -> Optional[str]:
        """The base class whose constructor runs for a class that declares none. TypeScript: the
        class it extends. Python: the first class after it in its method resolution order that has
        an ``__init__`` of its own."""
        S = self.index.symbols
        if S[sid].language != "py":
            bases = [b for b in S[sid].bases if b in S and S[b].kind == "class"]
            return bases[0] if bases else None
        return next((c for c in (self._mro(sid) or [])[1:] if self._callee(c) != c), None)

    def _super_inits(self, sid: str) -> None:
        """For each ``__init__`` in ``sid``'s order that calls ``super().__init__()``, an edge to
        the next ``__init__`` in that order. True for this class; a call graph without class
        context keeps it as a call that may run."""
        mro = self._mro(sid) or []
        for i, c in enumerate(mro):
            init = self._callee(c)
            line = self.index.super_inits.get(init) if init != c else None
            if line is None:
                continue
            nxt = next((n for n in mro[i + 1 :] if self._callee(n) != n), None)
            if nxt is not None:
                self._add(init, nxt, line)

    def _mro(self, sid: str, seen: Tuple[str, ...] = ()) -> Optional[List[str]]:
        """Python's C3 order over the classes of the index (a base from outside it is left out).
        None when the bases cycle or have no consistent order."""
        if sid in self.mros:
            return self.mros[sid]
        S = self.index.symbols
        if sid in seen or len(seen) > 50:
            return None
        bases = [b for b in S[sid].bases if b in S and S[b].kind == "class"]
        seqs: List[List[str]] = []
        for b in bases:
            m = self._mro(b, (*seen, sid))
            if m is None:
                self.mros[sid] = None
                return None
            seqs.append(list(m))
        seqs.append(list(bases))
        out = [sid]
        while seqs := [q for q in seqs if q]:
            head = next((q[0] for q in seqs if not any(q[0] in r[1:] for r in seqs)), None)
            if head is None:
                out = None
                break
            out.append(head)
            seqs = [q[1:] if q[0] == head else q for q in seqs]
        self.mros[sid] = out
        return out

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

    def _reach(self, entry: str) -> Tuple[Dict[str, int], Dict[str, str], int]:
        """Breadth first from ``entry``, so each function gets its fewest hops: the hops of every
        function reached (in visit order), the caller that reached each first, and the calls not
        followed because the tree stopped at DEPTH. A ``free`` step costs no hop."""
        hops: Dict[str, int] = {entry: 0}
        parent: Dict[str, str] = {}
        cut = 0
        queue = deque([entry])
        while queue:
            i = queue.popleft()
            d = hops[i]
            for c in self.calls.get(i, ()):
                free = (i, c) in self.free
                h = d if free else d + 1
                if c in hops and hops[c] <= h:
                    continue
                if h > DEPTH:
                    cut += 1
                    continue
                hops[c] = h
                parent[c] = i
                queue.appendleft(c) if free else queue.append(c)
        return hops, parent, cut

    def walk(self, entry: str) -> Flow:
        S = self.index.symbols
        hops, _, cut = self._reach(entry)
        files: Dict[str, int] = {}
        for i, d in hops.items():
            files[S[i].file] = min(d, files.get(S[i].file, d))
        e = S[entry]
        return Flow(id=entry, name=e.name, file=e.file, line=e.line, functions=len(hops), files=list(files.items()), cut=cut)

    def tree(self, entry: str) -> List[TreeRow]:
        """The same walk as ``walk``, laid out to read: each function once, under the caller that
        reaches it in the fewest hops, callees in source order. Every other call to it is a row
        that points at where it is read."""
        hops, parent, _ = self._reach(entry)
        rows: List[TreeRow] = []
        done: Set[str] = set()
        path: Set[str] = set()

        # A row's depth is its place in the tree, one under its caller, also after a free step.
        def visit(i: str, at: List[int], depth: int) -> None:
            rows.append(TreeRow(id=i, depth=depth, state="open", at=at))
            done.add(i)
            path.add(i)
            own = {**({i: self.recursion[i]} if self.recursion.get(i) else {}), **self.inner.get(i, {})}
            first = lambda c: (own[c] if c in own else self.sites[(i, c)])[0]  # noqa: E731
            for c in sorted([*self.calls.get(i, ()), *own], key=lambda c: (first(c), c)):
                if c in own:
                    rows.append(TreeRow(id=c, depth=depth + 1, state="recursion", at=own[c]))
                    continue
                lines = self.sites[(i, c)]
                if parent.get(c) == i:
                    visit(c, lines, depth + 1)
                    continue
                state = "cut" if c not in hops else "recursion" if c in path else "again" if c in done else "later"
                rows.append(TreeRow(id=c, depth=depth + 1, state=state, at=lines))
            path.discard(i)

        visit(entry, [], 0)
        return rows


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
