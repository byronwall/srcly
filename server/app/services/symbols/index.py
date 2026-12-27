"""
The symbol index of a root: every language's symbols and references merged,
member references settled, built once and cached by the files' mtimes (like
the dependency graph), and queried for a symbol's neighbourhood.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from concurrent.futures import Future
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePath
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from app.models import SymbolGraph, SymbolGraphEdge, SymbolGraphNode, SymbolIndexInfo, SymbolPath, SymbolSearchHit, SymbolStats, SymbolThrough
from app.services.cache import fingerprint, load_derived, save_derived
from app.services.deps.common import SourceSignature, is_test_path, source_signature, walk_source_files
from app.services.inputs import carry, note, recording, stamp, stamp_changed_since, unchanged
from app.services.deps.typescript_deps import TS_EXTENSIONS
from app.services.dataflow.models import SymbolRefsResult as CheckerResult
from app.services.symbols.checker import LASTING as LASTING_REASONS
from app.services.symbols.checker import current_hash, join, still_missing
from app.services.symbols.checker import query as query_checker
from app.services.symbols.model import BUILTIN_MEMBERS, OUTSIDE, REF_KINDS, DeclaredMember, FileSymbols, PendingMember, RefKind, Reference, Symbol

# Lines kept per merged edge in a response.
MAX_EDGE_LINES = 12
# Nodes a neighbourhood answers with before it reports itself truncated.
MAX_NEIGHBOURHOOD = 400
# Steps a path search gives up after.
MAX_PATH_STEPS = 16


@dataclass
class SymbolIndex:
    root: Path
    symbols: Dict[str, Symbol]
    references: List[Reference]
    out: Dict[str, List[int]] = field(default_factory=lambda: defaultdict(list))
    inc: Dict[str, List[int]] = field(default_factory=lambda: defaultdict(list))
    files: int = 0
    unresolved_members: int = 0
    built_ms: int = 0
    # Client requests matched to a handler, and ones no handler of the index answers.
    http_links: int = 0
    http_unmatched: int = 0
    # member name → ids of every method / field with that name, for name-only resolution
    members_by_name: Dict[str, List[str]] = field(default_factory=lambda: defaultdict(list))
    # Who bound the TypeScript references: "checker" (the data-flow engine) or "tree-sitter", and why not the checker.
    binder: str = "tree-sitter"
    binder_reason: Optional[str] = None
    # Checker mode: unbound references by reason, module declarations no symbol holds, TS files outside the Program.
    unbound: Dict[str, int] = field(default_factory=dict)
    mismatched: List[str] = field(default_factory=list)
    outside_program: int = 0
    program_hash: Optional[str] = None
    # Checker mode: each bound name's span by (file, line), and the files the checker bound
    # (every other file, Python included, keeps tree-sitter's references and lookup).
    positions: Dict[Tuple[str, int], List[Tuple[int, int, str]]] = field(default_factory=dict)
    checked_files: Set[str] = field(default_factory=set)
    # symbol id → the lines where it calls itself. Not in `references`: a self-call is no edge and no use by another symbol.
    self_calls: Dict[str, List[int]] = field(default_factory=dict)
    # Checker mode: symbol id → the declared members it stands in for, with the uses that can reach it (`through_of`).
    # Not in `references`: such a use names the type's member, and any implementation may run.
    through: Dict[str, List[DeclaredMember]] = field(default_factory=dict)
    # Python: a method id → the first line where it calls ``super().__init__(...)``. Which
    # ``__init__`` that runs depends on the class being constructed, so flows resolve it.
    super_inits: Dict[str, int] = field(default_factory=dict)
    _by_line: Optional[Dict[Tuple[str, int], List[int]]] = None

    def __post_init__(self) -> None:
        for i, r in enumerate(self.references):
            self.out[r.source].append(i)
            self.inc[r.target].append(i)

    def is_test(self, sym: Symbol) -> bool:
        return is_test_path(sym.file)

    # ---- queries ----

    def members_of(self, focus: str) -> List[str]:
        """A class's or variable's members, or a module's top-level symbols: drawn with the focus, as its frame."""
        sym = self.symbols.get(focus)
        if sym is None:
            return []
        if sym.kind == "module":
            return [s.id for s in self.symbols.values() if s.file == sym.file and s.kind != "module" and s.container is None]
        return list(sym.members.values())

    def neighbourhood(
        self,
        focus: str,
        hops: int = 1,
        kinds: Optional[Iterable[RefKind]] = None,
        include_tests: bool = True,
        direction: str = "both",
        members: bool = True,
        more: Iterable[str] = (),
    ) -> Optional[SymbolGraph]:
        """
        The focus (with its members at hop 0 when `members`), every symbol within `hops`
        references of them, the one-hop neighbourhoods of the `more` symbols (hops opened
        in place), and the references among them all.
        """
        if focus not in self.symbols:
            return None
        allowed: Set[str] = set(kinds) if kinds else set(REF_KINDS)
        seen: Dict[str, int] = {focus: 0}
        if members:
            for m in self.members_of(focus):
                seen.setdefault(m, 0)
        queue = deque(seen)
        # An opened hop: its own neighbourhood, one hop deep, whatever the focus's hops.
        limit: Dict[str, int] = {}
        truncated = False
        while queue:
            cur = queue.popleft()
            depth = seen[cur]
            if depth >= limit.get(cur, hops):
                if cur in more and cur not in limit:
                    limit[cur] = depth + 1
                else:
                    continue
            nexts: List[str] = []
            if direction in ("both", "out"):
                nexts += [self.references[i].target for i in self.out[cur] if self.references[i].kind in allowed]
            if direction in ("both", "in"):
                nexts += [self.references[i].source for i in self.inc[cur] if self.references[i].kind in allowed]
            for n in nexts:
                if n in seen:
                    continue
                sym = self.symbols.get(n)
                if sym is None or (not include_tests and self.is_test(sym)):
                    continue
                if len(seen) >= MAX_NEIGHBOURHOOD:
                    truncated = True
                    break
                seen[n] = depth + 1
                queue.append(n)
            if truncated:
                break
        for opened in more:
            if opened in seen and opened not in limit and seen[opened] >= hops:
                limit[opened] = seen[opened] + 1
                queue.append(opened)
        while queue:
            cur = queue.popleft()
            depth = seen[cur]
            if depth >= limit.get(cur, hops):
                continue
            nexts = [self.references[i].target for i in self.out[cur] if self.references[i].kind in allowed] + [
                self.references[i].source for i in self.inc[cur] if self.references[i].kind in allowed
            ]
            for n in nexts:
                if n in seen:
                    continue
                sym = self.symbols.get(n)
                if sym is None or (not include_tests and self.is_test(sym)):
                    continue
                if len(seen) >= MAX_NEIGHBOURHOOD:
                    truncated = True
                    break
                seen[n] = depth + 1
            if truncated:
                break
        return self._graph(focus, seen, allowed, truncated)

    def path(self, start: str, end: str, kinds: Optional[Iterable[RefKind]] = None, include_tests: bool = True, max_steps: int = MAX_PATH_STEPS) -> Optional[SymbolPath]:
        """
        The shortest chain of references from `start` to `end`: forward first (start
        references … references end), else backward, else none. Each step's merged
        edge carries its lines; the nodes' `hop` is their position on the chain.
        """
        if start not in self.symbols or end not in self.symbols:
            return None
        allowed: Set[str] = set(kinds) if kinds else set(REF_KINDS)
        for direction in ("forward", "backward"):
            chain = self._shortest(start, end, allowed, include_tests, max_steps, direction)
            if chain is not None:
                nodes = [self._node(self.symbols[sid], i) for i, sid in enumerate(chain)]
                edges: List[SymbolGraphEdge] = []
                for a, b in zip(chain, chain[1:]):
                    source, target = (a, b) if direction == "forward" else (b, a)
                    edges.extend(self._merged_edges(source, target, allowed))
                return SymbolPath(root=str(self.root), start=start, end=end, found=True, direction=direction, steps=len(chain) - 1, nodes=nodes, edges=edges, index=self.info())
        return SymbolPath(root=str(self.root), start=start, end=end, found=False, direction=None, steps=0, nodes=[self._node(self.symbols[start], 0), self._node(self.symbols[end], 0)], edges=[], index=self.info())

    def _shortest(self, start: str, end: str, allowed: Set[str], include_tests: bool, max_steps: int, direction: str) -> Optional[List[str]]:
        """Breadth-first over references in one direction; the chain of ids, or None within `max_steps`."""
        if start == end:
            return [start]
        parent: Dict[str, Optional[str]] = {start: None}
        queue = deque([(start, 0)])
        while queue:
            cur, depth = queue.popleft()
            if depth >= max_steps:
                continue
            refs = self.out[cur] if direction == "forward" else self.inc[cur]
            for i in refs:
                r = self.references[i]
                if r.kind not in allowed:
                    continue
                n = r.target if direction == "forward" else r.source
                if n in parent:
                    continue
                sym = self.symbols.get(n)
                if sym is None or (not include_tests and self.is_test(sym) and n != end):
                    continue
                parent[n] = cur
                if n == end:
                    chain = [n]
                    while parent[chain[-1]] is not None:
                        chain.append(parent[chain[-1]])  # type: ignore[arg-type]
                    return list(reversed(chain))
                queue.append((n, depth + 1))
        return None

    def _merged_edges(self, source: str, target: str, allowed: Set[str]) -> List[SymbolGraphEdge]:
        """Every kind of reference from source to target as one merged edge each."""
        merged: Dict[str, SymbolGraphEdge] = {}
        for i in self.out[source]:
            r = self.references[i]
            if r.target != target or r.kind not in allowed:
                continue
            e = merged.get(r.kind)
            if e is None:
                merged[r.kind] = SymbolGraphEdge(source=source, target=target, kind=r.kind, lines=[r.line], count=1, resolution=r.resolution, via=r.via)
            else:
                e.count += 1
                if r.line not in e.lines and len(e.lines) < MAX_EDGE_LINES:
                    e.lines.append(r.line)
                e.resolution = _weaker(e.resolution, r.resolution)
        for e in merged.values():
            e.lines.sort()
        return list(merged.values())

    def _graph(self, focus: str, chosen: Dict[str, int], allowed: Set[str], truncated: bool) -> SymbolGraph:
        nodes = [self._node(self.symbols[sid], hop) for sid, hop in chosen.items()]
        merged: Dict[Tuple[str, str, str], SymbolGraphEdge] = {}
        for sid in chosen:
            for i in self.out[sid]:
                r = self.references[i]
                if r.target not in chosen or r.kind not in allowed:
                    continue
                key = (r.source, r.target, r.kind)
                e = merged.get(key)
                if e is None:
                    merged[key] = SymbolGraphEdge(source=r.source, target=r.target, kind=r.kind, lines=[r.line], count=1, resolution=r.resolution, via=r.via)
                else:
                    e.count += 1
                    if r.line not in e.lines and len(e.lines) < MAX_EDGE_LINES:
                        e.lines.append(r.line)
                    # One name-only reference makes the merged edge name-only: say the weakest.
                    e.resolution = _weaker(e.resolution, r.resolution)
        for e in merged.values():
            e.lines.sort()
        return SymbolGraph(root=str(self.root), focus=focus, nodes=nodes, edges=list(merged.values()), truncated=truncated or None, index=self.info())

    def through_of(self, sid: str) -> List[Tuple[DeclaredMember, List[Reference]]]:
        """The declared members a symbol stands in for, each with its uses outside the symbol itself."""
        found = [(m, [r for r in m.references if r.source != sid]) for m in self.through.get(sid, [])]
        return [(m, refs) for m, refs in found if refs]

    def refs_of(self, sym: Symbol) -> Optional[str]:
        """
        `none` when nothing references a symbol or a declared member it stands in for, `tests` when only
        test files do; None otherwise, and for modules and test symbols.
        """
        if sym.kind == "module" or self.is_test(sym):
            return None
        sources = {self.references[i].source for i in self.inc.get(sym.id, [])} | {r.source for _, refs in self.through_of(sym.id) for r in refs}
        if not sources:
            return "none"
        if all(is_test_path(self.symbols[s].file) for s in sources if s in self.symbols):
            return "tests"
        return None

    def stats(self, limit: int = 50, hubs: int = 30) -> SymbolStats:
        """Unreferenced symbols (private first, then largest), the test-only ones, and the top hubs."""
        unreferenced: List[Symbol] = []
        test_only: List[Symbol] = []
        for sym in self.symbols.values():
            refs = self.refs_of(sym)
            if refs == "none":
                unreferenced.append(sym)
            elif refs == "tests":
                test_only.append(sym)
        size = lambda s: s.end_line - s.line + 1  # noqa: E731
        unreferenced.sort(key=lambda s: (s.exported, -size(s), s.id))
        test_only.sort(key=lambda s: (-size(s), s.id))
        by_fan_in = sorted(
            (s for s in self.symbols.values() if s.kind != "module"),
            key=lambda s: (-len({self.references[i].source for i in self.inc.get(s.id, [])}), s.id),
        )
        return SymbolStats(
            root=str(self.root),
            unreferenced=[self._hit(s) for s in unreferenced[:limit]],
            unreferenced_count=len(unreferenced),
            unreferenced_private=sum(1 for s in unreferenced if not s.exported),
            test_only=[self._hit(s) for s in test_only[:limit]],
            test_only_count=len(test_only),
            hubs=[self._hit(s) for s in by_fan_in[:hubs] if self.inc.get(s.id)],
            index=self.info(),
        )

    def in_file(self, file: str) -> List[SymbolSearchHit]:
        """The symbols declared in one file (repo-relative), in source order, with incoming sites."""
        out = []
        for s in sorted((s for s in self.symbols.values() if s.file == file and s.kind != "module"), key=lambda s: (s.line, s.id)):
            hit = self._hit(s)
            refs = [self.references[i] for i in self.inc.get(s.id, [])]
            hit.sites = len(refs)
            hit.by_name = sum(1 for r in refs if r.resolution == "name")
            out.append(hit)
        return out

    def _hit(self, s: Symbol) -> SymbolSearchHit:
        return SymbolSearchHit(
            id=s.id,
            name=s.name,
            kind=s.kind,
            file=s.file,
            line=s.line,
            container=s.container,
            in_count=len({self.references[i].source for i in self.inc.get(s.id, [])}),
            out_count=len({self.references[i].target for i in self.out.get(s.id, [])}),
            exported=s.exported,
            lines=s.end_line - s.line + 1,
        )

    def _node(self, sym: Symbol, hop: Optional[int] = None) -> SymbolGraphNode:
        in_refs = self.inc.get(sym.id, [])
        out_refs = self.out.get(sym.id, [])
        return SymbolGraphNode(
            id=sym.id,
            name=sym.name,
            kind=sym.kind,
            file=sym.file,
            line=sym.line,
            end_line=sym.end_line,
            container=sym.container,
            exported=sym.exported or None,
            is_test=self.is_test(sym) or None,
            language=sym.language,
            in_count=len({self.references[i].source for i in in_refs}),
            out_count=len({self.references[i].target for i in out_refs}),
            hop=hop,
            refs=self.refs_of(sym),
            through=[SymbolThrough(member=m.name, file=m.file, line=m.line, uses=len(refs)) for m, refs in self.through_of(sym.id)] or None,
        )

    def search(self, query: str, limit: int = 30, include_tests: bool = True) -> List[SymbolSearchHit]:
        """Symbols whose name or qualified name contains the query, best match first."""
        q = query.strip().lower()
        if not q:
            return []
        scored: List[Tuple[int, int, str, Symbol]] = []
        for sym in self.symbols.values():
            if sym.kind == "module" or (not include_tests and self.is_test(sym)):
                continue
            name = sym.name.lower()
            qualified = sym.qualified.lower()
            if name == q:
                rank = 0
            elif name.startswith(q):
                rank = 1
            elif qualified.startswith(q) or f".{q}" in f".{qualified}":
                rank = 2
            elif q in name:
                rank = 3
            elif q in qualified or q in sym.file.lower():
                rank = 4
            else:
                continue
            refs = len(self.inc.get(sym.id, ())) + len(self.out.get(sym.id, ()))
            scored.append((rank, -refs, sym.id, sym))
        scored.sort()
        return [self._hit(s) for _r, _n, _i, s in scored[:limit]]

    def at(self, file: str, line: int, column: int, name: str) -> Tuple[Optional[str], List[str]]:
        """
        The symbol bound at a source position (1-based line, 1-based UTF-16 column of the
        identifier's first character), and the
        candidates when the index cannot tell. A reference whose span holds the column wins;
        then a declaration of that name whose lines hold the line. A tree-sitter reference has
        no columns, so it matches by line and target name, and several targets stay candidates.
        Never a search by name alone.
        """
        here = [self.references[i] for i in self._refs_on_line().get((file, line), [])]
        if file in self.checked_files:
            # Every bound name the checker saw, edges or not: an import's name, a recursive call.
            bound = sorted({target for start, end, target in self.positions.get((file, line), ()) if start <= column < end})
            if len(bound) == 1:
                return bound[0], []
            if bound:
                return None, bound  # a union's member: one per class
        elif not any(r.column is not None for r in here):
            named = sorted({r.target for r in here if self.symbols[r.target].name == name})
            if len(named) == 1:
                return named[0], []
            if named:
                return None, named
        # A declaration's own name, at its column when the index knows it (TypeScript), else on its line.
        declared = [
            s
            for s in self.symbols.values()
            if s.file == file and s.name == name and s.kind != "module" and ((line, column) in s.names if s.names else s.line == line)
        ]
        if declared:
            return min(declared, key=lambda s: (s.end_line - s.line, -s.line)).id, []
        return None, []

    def _refs_on_line(self) -> Dict[Tuple[str, int], List[int]]:
        if self._by_line is None:
            by_line: Dict[Tuple[str, int], List[int]] = defaultdict(list)
            for i, r in enumerate(self.references):
                src = self.symbols.get(r.source)
                if src is not None:
                    by_line[(src.file, r.line)].append(i)
            self._by_line = by_line
        return self._by_line

    def info(self) -> SymbolIndexInfo:
        return SymbolIndexInfo(
            symbols=sum(1 for s in self.symbols.values() if s.kind != "module"),
            references=len(self.references),
            files=self.files,
            unresolved_members=self.unresolved_members,
            built_ms=self.built_ms,
            http_links=self.http_links,
            http_unmatched=self.http_unmatched,
            binder=self.binder,
            binder_reason=self.binder_reason,
            unbound=dict(self.unbound),
            mismatched=len(self.mismatched),
            outside_program=self.outside_program,
        )


_ORDER = {"exact": 0, "typed": 1, "name": 2}


def _weaker(a: str, b: str) -> str:
    return a if _ORDER.get(a, 0) >= _ORDER.get(b, 0) else b


# ---- building ----


def assemble(root: Path, parts: List[FileSymbols], checker: Optional[CheckerResult] = None) -> SymbolIndex:
    """
    Merge every file's symbols, settle member references, drop references to nothing.
    With a checker result, the TypeScript files it covers take their references from it
    (no member guesses); the rest keep tree-sitter's.
    """
    started = time.monotonic()
    symbols: Dict[str, Symbol] = {}
    for part in parts:
        for sym in part.symbols:
            symbols.setdefault(sym.id, sym)
    # A class the checker covers takes its bases from the checker's `extends` edges only (below).
    covered = {f.file for f in checker.files} if checker is not None else set()
    for part in parts:
        if part.file in covered:
            continue
        for cls, bases in part.bases.items():
            if cls in symbols:
                symbols[cls].bases = [b for b in bases if b in symbols]
    members_by_name: Dict[str, List[str]] = defaultdict(list)
    for sym in symbols.values():
        if sym.kind in ("method", "field"):
            members_by_name[sym.name].append(sym.id)

    bound = join(checker, symbols) if checker is not None else None
    checked = bound.files if bound is not None else set()
    bound_parts = [p for p in parts if p.file in checked]
    parts = [p for p in parts if p.file not in checked]

    references: List[Reference] = []
    self_calls: Dict[str, Set[int]] = defaultdict(set)
    for sid, line in [c for p in parts for c in p.self_calls] + (bound.self_calls if bound is not None else []):
        if sid in symbols:
            self_calls[sid].add(line)
    unresolved = 0
    if bound is not None:
        for r in bound.references:
            if r.target in symbols and r.source in symbols:
                references.append(r)
                _note_base(r, symbols)
    for part in parts:
        for r in part.references:
            if r.target in symbols and r.source in symbols:
                if r.kind == "call" and symbols[r.target].kind == "class":
                    r.kind = "instantiate"  # Python: a class called is a class instantiated
                references.append(r)
                _note_base(r, symbols)
    # Bases written as members (`class Sub(models.Node)`) settle before anything that walks bases.
    for part in parts:
        for p in part.pending:
            if p.kind == "extends":
                settled = _settle(p, symbols, members_by_name)
                if settled is not None:
                    _note_base(settled, symbols)
    # `self.a, self.b = f()` where a base has `a`: the write is to the inherited one.
    for sid in [s for p in parts for s in p.unpacked if s in symbols]:
        name, cls = symbols[sid].name, symbols.get(symbols[sid].container or "")
        if cls is not None and _member_of(cls, name, symbols, skip_self=True) not in (None, sid):
            del symbols[sid], cls.members[name]
            members_by_name[name].remove(sid)
    runtime = _runtime_members([s for p in parts for s in p.stubs if s in symbols], symbols)
    for sid in runtime:
        members_by_name[symbols[sid].name].remove(sid)
    super_inits: Dict[str, int] = {}
    for part in parts:
        for p in part.pending:
            if p.receiver_note == "super" and p.member == "__init__" and p.kind == "call" and p.source in symbols:
                super_inits[p.source] = min(p.line, super_inits.get(p.source, p.line))
            settled = _settle(p, symbols, members_by_name)
            held = symbols.get(p.receiver or "")
            if settled is not None and held is not None and held.kind == "variable" and held.language == "py" and not p.through and p.receiver_note == "":
                # `settings.SECRET` uses the module variable `settings` too.
                if p.source in symbols and held.id not in (p.source, settled.target):
                    references.append(Reference(p.source, held.id, _demote(p.kind), p.line, "exact"))
            if settled is not None and settled.target in runtime:
                # The type checker reads the declaration, and the program runs the member.
                if settled.source in symbols:
                    references.append(replace(settled, kind="type"))
                settled.target = runtime[settled.target]
            if settled is not None and settled.kind == "call" and symbols[settled.target].kind == "class" and symbols[settled.target].language == "py":
                settled.kind = "instantiate"  # `models.Node()`, as `Node()` above
            if settled is None:
                # Only a member some symbol of the index has is "unresolved"; `console.log` is a library.
                if p.member in members_by_name:
                    unresolved += 1
            elif settled.source in symbols and settled.source != settled.target:
                references.append(settled)
            elif settled.source in symbols and settled.kind in ("call", "instantiate") and settled.resolution != "name":
                # `this.visit()` in visit. A guess by member name alone (`self.proc.kill()` in kill) is no recursion.
                self_calls[settled.source].add(settled.line)

    http_links, http_unmatched = _link_http(parts + bound_parts, symbols, references)
    index = SymbolIndex(root=root, symbols=symbols, references=references, files=len(parts) + len(bound_parts), unresolved_members=unresolved)
    if bound is not None:
        index.binder = "checker"
        index.unbound = dict(bound.unbound)
        index.mismatched = bound.mismatched
        index.program_hash = bound.program_hash
        index.positions = dict(bound.positions)
        index.checked_files = set(bound.files)
        index.through = bound.through
        index.outside_program = sum(1 for p in parts if Path(p.file).suffix in TS_EXTENSIONS)
    index.members_by_name = members_by_name
    index.self_calls = {sid: sorted(lines) for sid, lines in self_calls.items()}
    index.super_inits = super_inits
    index.http_links, index.http_unmatched = http_links, http_unmatched
    index.built_ms = int((time.monotonic() - started) * 1000)
    return index


def _link_http(parts: List[FileSymbols], symbols: Dict[str, Symbol], references: List[Reference]) -> Tuple[int, int]:
    """
    Join each client request to the handler whose method and path answer it. A handler's
    full path is its router's mount chain, the router's prefix, then its own path; a
    `{param}` or `<param>` segment matches anything, a client `*` segment too.
    """
    routers: Dict[str, str] = {}
    mounts: Dict[str, Tuple[str, str]] = {}  # child router → (parent router, prefix it is mounted under)
    for part in parts:
        routers.update(part.routers)
        for parent, child, prefix in part.includes:
            mounts[child] = (parent, prefix)

    def mounted(router: str, depth: int = 0) -> str:
        if depth > 8 or router not in mounts:
            return ""
        parent, prefix = mounts[router]
        return mounted(parent, depth + 1) + routers.get(parent, "") + prefix

    handlers: List[Tuple[Symbol, str, List[str]]] = []
    for sym in symbols.values():
        if sym.http_path is None:
            continue
        router = sym.http_router or ""
        full = (mounted(router) + routers.get(router, "") + sym.http_path) or "/"
        handlers.append((sym, full, _segments(full)))

    def matches(method: str, segments: List[str]) -> List[Tuple[Symbol, str]]:
        """The handlers answering a request; a literal segment beats a parameter, as the router would resolve it."""
        found: List[Tuple[int, Symbol, str]] = []
        for sym, full, pattern in handlers:
            if method not in sym.http_methods or len(pattern) != len(segments):
                continue
            # Cost: a literal to literal or parameter to wildcard segment is exact; a parameter
            # taking a literal, or a wildcard standing for a literal, is one step looser.
            cost = 0
            ok = True
            for p, c in zip(pattern, segments):
                param = p.startswith("{") or p.startswith("<")
                if p == c or (param and c == "*"):
                    continue
                if param or c == "*":
                    cost += 1
                    continue
                ok = False
                break
            if ok:
                found.append((cost, sym, full))
        if not found:
            return []
        best = min(cost for cost, _s, _f in found)
        return [(sym, full) for cost, sym, full in found if cost == best]

    linked = unmatched = 0
    for part in parts:
        if not part.requests:
            continue
        # A method-only hint (`fetch(url, {method: "DELETE"})`) names the method of a pathless request in the same symbol.
        hints: Dict[str, Set[str]] = defaultdict(set)
        for req in part.requests:
            if req.path is None and req.method:
                hints[req.source].add(req.method)
        for req in part.requests:
            if req.path is None:
                continue
            method = req.method or (next(iter(hints[req.source])) if len(hints[req.source]) == 1 else "GET")
            found = matches(method, _segments(req.path))
            if not found:
                unmatched += 1
                continue
            linked += 1
            for sym, full in found:
                references.append(Reference(req.source, sym.id, "http", req.line, "exact" if len(found) == 1 else "name", via=f"{method} {full}"))
    return linked, unmatched


def _segments(path: str) -> List[str]:
    """`/api/items/{id}/` → [api, items, {id}] (an `HttpRequest` path is split the same way)."""
    return [s for s in path.strip("/").split("/") if s]


def _note_base(r: Reference, symbols: Dict[str, Symbol]) -> None:
    if r.kind == "extends":
        cls = symbols.get(r.source)
        if cls is not None and cls.kind == "class" and r.target not in cls.bases:
            cls.bases.append(r.target)


def _member_of(cls: Symbol, name: str, symbols: Dict[str, Symbol], skip_self: bool = False, depth: int = 0) -> Optional[str]:
    """A member by name on a class or on the classes it extends."""
    if depth > 12:
        return None
    if not skip_self and name in cls.members:
        return cls.members[name]
    for base in cls.bases:
        b = symbols.get(base)
        if b is not None:
            hit = _member_of(b, name, symbols, False, depth + 1)
            if hit:
                return hit
    return None


def _runtime_members(stubs: List[str], symbols: Dict[str, Symbol]) -> Dict[str, str]:
    """
    Each member declared for the type checker only → the one that runs in its place: what every class made
    from its class, down to the last subclass, has without the stubs. A stub with no such one member is left out.
    """
    if not stubs:
        return {}
    subclasses: Dict[str, List[Symbol]] = defaultdict(list)
    for sym in symbols.values():
        for base in sym.bases:
            subclasses[base].append(sym)
    holders = {sid: symbols[symbols[sid].container or ""] for sid in stubs}
    declared = {cls.id: cls.members for cls in holders.values()}
    for cls in holders.values():
        cls.members = {name: sid for name, sid in cls.members.items() if sid not in holders}
    found: Dict[str, str] = {}
    for sid, cls in holders.items():
        seen, queue, runs = {cls.id}, [cls], set()
        while queue:
            at = queue.pop()
            if at.id not in subclasses:
                runs.add(_member_of(at, symbols[sid].name, symbols))
            fresh = [s for s in subclasses.get(at.id, []) if s.id not in seen]
            seen.update(s.id for s in fresh)
            queue.extend(fresh)
        real = runs.pop() if len(runs) == 1 else None
        if real is not None:
            found[sid] = real
    for cls in holders.values():
        cls.members = declared[cls.id]
    return found


def _follow(path: str, symbols: Dict[str, Symbol], depth: int = 0) -> Tuple[Optional[Symbol], bool]:
    """Python: the value that a path (`Symbol.typed_as`) leads to: a class and True for an instance of it, or a symbol itself and False."""
    file, _, steps = path.partition("#")
    if file == OUTSIDE.id:
        return OUTSIDE, True
    at, instance = symbols.get(file) if depth <= 12 else None, False
    owner: Optional[Symbol] = None  # the class that the last member was read on
    for step in steps.split(".") if steps else ():
        called = step in ("()", "await()")
        if at is None or (instance and called):  # what a call of an instance gives is not known
            return None, False
        if called and at.kind == "class":
            at, instance = at if step == "()" else None, True
            continue
        if called:
            said = at.returns if step == "()" else at.awaited
        else:
            owner = at if at.kind == "class" else None
            at = symbols.get((_member_of(at, step, symbols) if owner is not None else f"{at.id}#{step}" if at.kind == "module" else at.members.get(step)) or "")
            instance = False
            if at is None or (at.kind not in ("variable", "field") and at.typed_as is None):
                continue
            said = at.typed_as
        if said == "Self":
            at, instance = owner, True
        else:
            at, instance = _follow(said or "", symbols, depth + 1)
    return at, instance


def _class_of(sym: Optional[Symbol], symbols: Dict[str, Symbol]) -> Optional[Symbol]:
    """The class that has a symbol's members: a class itself, or the one a variable or field holds."""
    if sym is not None and sym.kind in ("variable", "field"):
        sym = _follow(sym.typed_as or "", symbols)[0] if sym.language == "py" else symbols.get(sym.typed_as or "")
    return sym if sym is not None and sym.kind == "class" else None


def _held_class(p: PendingMember, symbols: Dict[str, Symbol]) -> Optional[Symbol]:
    """Python: the class that has `p.member` in a chain (`form.data.dump`, `make().dump`)."""
    if not p.receiver or p.receiver_note == "super":
        return None
    first, *others = p.receiver.split("|")
    held = [_follow(".".join([path, *p.through]) if "#" in path else f"{path}#{'.'.join(p.through)}", symbols)[0] for path in (first, *others)]
    if p.receiver_note == "mixed" and not (others and all(at is held[0] for at in held)):
        made = symbols.get(first.removesuffix(".()"))
        if made is None or made.kind != "class":
            return None  # one of the values is what a function gives, and the others can be anything
    return held[0] if held[0] is not None and held[0].kind == "class" else None


def _extends(cls: Symbol, base: str, symbols: Dict[str, Symbol], depth: int = 0) -> bool:
    return depth <= 12 and any(b == base or (b in symbols and _extends(symbols[b], base, symbols, depth + 1)) for b in cls.bases)


def _settle(p: PendingMember, symbols: Dict[str, Symbol], members_by_name: Dict[str, List[str]]) -> Optional[Reference]:
    if p.through or (p.receiver and p.receiver_note in ("expression", "mixed")):
        held = _held_class(p, symbols)
        hit = _member_of(held, p.member, symbols) if held is not None else None
        if hit:
            return Reference(p.source, hit, p.kind, p.line, "typed")
        guess = _settle(replace(p, receiver=None, receiver_note="expression", through=()), symbols, members_by_name)
        if guess is None or held is None:
            return guess
        # The type is known and has no such member: only a subclass (`isinstance` narrows to it) can.
        owner = symbols.get(symbols[guess.target].container or "")
        return guess if owner is not None and _extends(owner, held.id, symbols) else None
    receiver = symbols.get(p.receiver) if p.receiver else None
    split = receiver is not None and receiver.kind == "type" and receiver.id.endswith("@type")
    if split and receiver.typed_as in symbols and p.kind != "type":
        # `x: A` where the split `type A = B` or `type A = InstanceType<typeof A>`: the members are B's, or the value A's.
        return _settle(replace(p, receiver=receiver.typed_as, receiver_note="typed"), symbols, members_by_name)
    if receiver is not None:
        resolution = "typed" if p.receiver_note == "typed" else "exact"
        if receiver.kind == "module":
            # `ns.A` in a type names the type A of a file that also has a value A (`file#A@type`);
            # a class's `extends ns.A` is code, so it names the value.
            hit = (symbols.get(f"{receiver.id}#{p.member}@type") if p.kind == "type" else None) or symbols.get(
                f"{receiver.id}#{p.member}"
            )
            if hit is not None:
                return Reference(p.source, hit.id, p.kind, p.line, resolution)
            return None
        if receiver.kind == "class":
            hit = _member_of(receiver, p.member, symbols, skip_self=p.receiver_note == "super")
            if hit:
                return Reference(p.source, hit, p.kind, p.line, resolution)
            if p.receiver_note in ("this", "super"):
                return None  # an inherited member from outside the index, or a library base
        elif receiver.kind in ("variable", "field"):
            if p.member in receiver.members:
                return Reference(p.source, receiver.members[p.member], p.kind, p.line, resolution)
            cls = _class_of(receiver, symbols)
            if cls is not None:
                hit = _member_of(cls, p.member, symbols)
                if hit:
                    return Reference(p.source, hit, p.kind, p.line, "typed")
            elif receiver.typed_as is None and p.receiver_note == "":
                # An untyped import or module variable: reading a property is a read of it.
                return Reference(p.source, receiver.id, _demote(p.kind), p.line, resolution)
        elif receiver.kind == "enum":
            return Reference(p.source, receiver.id, "read", p.line, resolution)
        elif receiver.kind in ("function", "type"):
            return Reference(p.source, receiver.id, _demote(p.kind), p.line, resolution)
    # `x = new Alias()` where `const Alias = Store`: the variable holds some class, which the index does not name.
    unknown = receiver is None or (receiver.kind == "variable" and p.receiver_note == "typed")
    # By name alone, and only when the receiver is unknown: a call (not a property read, which `.id` or
    # `.name` would match everywhere) of a member no builtin has, when exactly one symbol of the index has it.
    if unknown and p.kind in ("call", "instantiate") and p.member not in BUILTIN_MEMBERS:
        candidates = members_by_name.get(p.member, [])
        if len(candidates) == 1 and _can_import(p.file, symbols[candidates[0]].file):
            return Reference(p.source, candidates[0], p.kind, p.line, "name")
    if receiver is not None and receiver.kind in ("variable", "class") and p.receiver_note == "":
        # `DEFAULTS.window` where `DEFAULTS: Options`, or `Model.dump()` where a library base has it:
        # the member is no symbol, but the variable or class is read.
        return Reference(p.source, receiver.id, _demote(p.kind), p.line, "exact")
    return None


def _can_import(file: str, other: str) -> bool:
    """False for another Python file whose name is no module name, such as the migration `0002_add_index.py`."""
    return file == other or not other.endswith(".py") or PurePath(other).stem.isidentifier()


def _demote(kind: RefKind) -> RefKind:
    """A property of a non-class symbol: `helper.calls = 2` writes helper; `helper.calls()` reads it."""
    return "write" if kind == "write" else "read"


_cache: Dict[Tuple[Path, str], Tuple[Tuple[SourceSignature, Optional[SourceSignature]], dict, SymbolIndex]] = {}
"""(root, binder) → (source signature, the stamps of every other file the build read, index)."""
_lock = threading.Lock()

SOURCE_EXTENSIONS = TS_EXTENSIONS | {".py"}
# Files a package manager rewrites on each install: the checker reads the types under node_modules.
_INSTALL_MARKERS = (".modules.yaml", ".package-lock.json", ".yarn-integrity", ".yarn-state.yml")


def _config_files(root: Path) -> List[Path]:
    return [p for p in walk_source_files(root, {".json"}) if p.name.startswith(("tsconfig", "jsconfig"))]


def inputs(root: Path, binder: str) -> Tuple[List[Path], Tuple[Any, Any]]:
    """The source files of a root and the signature its index is keyed by: their stats, and for the checker every tsconfig and jsconfig."""
    files = walk_source_files(root, SOURCE_EXTENSIONS)
    # The checker's answer also depends on every tsconfig, an extended base included.
    configs = source_signature(_config_files(root)) if binder == "checker" else None
    return files, (source_signature(files), configs)


def read_stamps(root: Path, binder: str) -> list:
    """The current stamps of the files the cached index of ``root`` read beyond its listed sources (an ``extends``
    base, ``node_modules`` markers), so a version token moves when one changes; empty before any build."""
    with _lock:
        hit = _cache.get((root.resolve(), binder))
    return [(str(p), stamp(Path(p))) for p in sorted(hit[1], key=str)] if hit else []


def _still_current(root: Path, index: SymbolIndex, registry) -> bool:
    """A cached checker index while its Program is the engine's current one; a cached fallback while the checker is still missing."""
    if index.binder == "checker":
        return current_hash(root, registry) == index.program_hash
    if index.binder_reason in ("python-root", "asked"):
        return True
    return still_missing(root, registry)


def _on_thread(call: Callable[[], Any]) -> Future:
    """``call`` on a daemon thread: when the caller stops first (Ctrl+C, an error), nothing waits for the engine's answer."""
    out: Future = Future()

    def run() -> None:
        try:
            out.set_result(call())
        except BaseException as exc:
            out.set_exception(exc)

    threading.Thread(target=run, name="symbol-checker", daemon=True).start()
    return out


def build_symbol_index(root: Path, use_cache: bool = True, binder: str = "tree-sitter", registry=None, again: bool = False) -> SymbolIndex:
    """
    The index of a root. ``binder="checker"`` binds TypeScript references with the data-flow
    engine when it can, and falls back to tree-sitter with the reason; ``"tree-sitter"`` never
    starts the engine. ``registry`` is the engine registry to use (the server's by default).
    ``again`` is the one rebuild after a file changed during the build.
    """
    root = root.resolve()
    files, sig = inputs(root, binder)
    refresh = again
    if use_cache:
        with _lock:
            hit = _cache.get((root, binder))
        # A config the build read outside the listed ones (a base it `extends`) is checked too.
        fresh = hit is not None and hit[0] == sig and unchanged(hit[1])
        if fresh and _still_current(root, hit[2], registry):
            carry(hit[1])
            return hit[2]
        # A source or config changed since the cached index: rebuild the engine's Program too.
        # Its own hash covers only the files it holds, so a new file that changes where an
        # import resolves, or an extended config, would not mark it stale.
        refresh = again or (hit is not None and not fresh)
        # A new process (a CLI command) gets the index saved by an earlier one, with no engine.
        root_fingerprint = fingerprint(root)
        stored = load_derived("symbols", root, (binder, sig), root_fingerprint)
        if stored is not None:
            with _lock:
                _cache[(root, binder)] = (sig, stored[1], stored[0])
            carry(stored[1])
            return stored[0]
    parts: List[FileSymbols] = []
    ts_files = [f for f in files if f.suffix in TS_EXTENSIONS]
    checked: Optional[CheckerResult] = None
    reason: Optional[str] = None
    # An engine already running (the server's, after Data Flow) answers from the Program it built then,
    # which misses a file added since: that answer is fine for this request but is not saved for later ones.
    current_program = True
    asked: Optional[Future] = None
    started = time.time_ns()
    if ts_files and binder == "checker":
        from app.services.dataflow.engine import registry as shared

        current_program = refresh or (registry if registry is not None else shared).get(root) is None
        # The engine is a process of its own: it builds its Program while this one reads the files.
        asked = _on_thread(lambda: query_checker(root, registry, refresh=refresh))
    with recording() as reads:
        if ts_files:
            from app.services.symbols.typescript import extract_ts

            ts_parts, program = extract_ts(root, ts_files)
            parts.extend(ts_parts)
            if binder == "checker":
                for d in {root, *root.parents, *program.resolver.packages}:
                    for marker in _INSTALL_MARKERS:
                        note(d / "node_modules" / marker)
        py_files = [f for f in files if f.suffix == ".py"]
        if py_files:
            from app.services.symbols.python import extract_py

            py_parts, _py_program = extract_py(root, py_files)
            parts.extend(py_parts)
        if asked is not None:
            stamp_changed_since(started)
    if asked is not None:
        checked, reason = asked.result()
        # The checker's references join tree-sitter's symbols by position: a file edited between the
        # two reads loses some. Read both once more; after a second edit, answer with what was read.
        if checked is not None and not again and source_signature(files) != sig[0]:
            return build_symbol_index(root, use_cache, binder, registry, again=True)
    index = assemble(root, parts, checked)
    if index.binder != "checker":
        index.binder_reason = reason if binder == "checker" else "asked"
    # A fallback for a passing cause (a crash, a timeout, the memory limit) is not kept: the next request tries the checker again.
    if use_cache and (index.binder == binder or reason in LASTING_REASONS):
        with _lock:
            _cache[(root, binder)] = (sig, reads, index)
    # A fallback is never saved, nor an index that reaches outside the root, where the fingerprint does not look.
    if use_cache and current_program and index.binder == binder and not any(f.startswith(("../", "/")) for f in index.checked_files):
        save_derived("symbols", root, (binder, sig), reads, index, root_fingerprint)
    return index
