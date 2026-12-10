"""srcly's ``import-cycle`` rule: files that import each other in a loop when they load.

A cycle makes load order decide whether an import is defined yet (``undefined`` at import time in
JavaScript, a partly loaded module in Python), and it ties the files together so none can move or be
tested alone. The rule takes the value imports of ``services/deps``' graph (``collect_edges``) and
finds each strongly connected component of 2 or more files (Tarjan). It leaves out:

- type imports (``import type``, or names used only as types): the build drops them;
- lazy imports (an ``import()``, ``require`` or Python ``import`` inside a function, or an ``import()``
  the file does not await): they load after the file, which is how a cycle is broken on purpose;
- test and fixture files, and packages outside the repo.

An import through a barrel (``index.ts``, a Python package's ``__init__``) loads the barrel and then
the file that declares the name: it is an edge to each.

One finding per cycle, on the import whose removal leaves the fewest files in cycles (of several, the
first by path and line). Removing an import removes every statement of that file that loads the same
module, and with them every other file those statements load. The message shows the shortest loop through that import and lists the files.
"""

from __future__ import annotations

import re
import time
from collections import deque
from pathlib import Path

from app.services.deps.common import DepEdge, is_test_path, walk_source_files
from app.services.deps.graph import collect_edges
from app.services.deps.typescript_deps import TS_EXTENSIONS
from app.services.findings.model import Finding
from app.services.findings.tools import RepoTool, ToolTimeout, timeout_for

RULE = "import-cycle"
EXTENSIONS = tuple(sorted(TS_EXTENSIONS | {".py"}))
_FIXTURES = re.compile(r"(^|/)(fixtures?|__fixtures__)/")
LISTED = 12  # files named in a message; a bigger cycle says how many more


Graph = dict[Path, dict[Path, list[DepEdge]]]  # file → file it loads → the imports that load it, by line


def kept(repo: Path, p: Path) -> bool:
    """Not a test or fixture file."""
    rel = p.relative_to(repo).as_posix()
    return not is_test_path(rel) and not _FIXTURES.search(rel)


def graph(repo: Path, files: list[Path]) -> Graph:
    """Value imports between repo files, tests left out."""
    edges, _ = collect_edges(repo, files)
    g: Graph = {}
    for e in edges:
        if e.type_only or e.lazy or not isinstance(e.target, Path):
            continue
        # The barrel the import names (`index.ts`, a package's `__init__.py`) loads first, then the file.
        for target in [*e.through[:1], e.target]:
            if target != e.source and kept(repo, e.source) and kept(repo, target):
                g.setdefault(e.source, {}).setdefault(target, []).append(e)
    for out in g.values():
        for target, es in out.items():
            out[target] = sorted({e.line: e for e in es}.values(), key=lambda e: e.line)
    return g


def components(nodes: list[Path], out: dict[Path, list[Path]]) -> list[list[Path]]:
    """Strongly connected components of 2 or more nodes (Tarjan, without recursion)."""
    index: dict[Path, int] = {}
    low: dict[Path, int] = {}
    on: set[Path] = set()
    stack: list[Path] = []
    found: list[list[Path]] = []
    for start in nodes:
        if start in index:
            continue
        work = [(start, iter(out.get(start, ())))]
        index[start] = low[start] = len(index)
        stack.append(start)
        on.add(start)
        while work:
            v, it = work[-1]
            w = next(it, None)
            if w is not None:
                if w not in index:
                    index[w] = low[w] = len(index)
                    stack.append(w)
                    on.add(w)
                    work.append((w, iter(out.get(w, ()))))
                elif w in on:
                    low[v] = min(low[v], index[w])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[v])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                if len(comp) > 1:
                    found.append(sorted(comp))
    return found


def _dropped(g: Graph, cut: tuple[Path, Path]) -> set[tuple[Path, Path]]:
    """The file pairs that go once the import statements from ``cut[0]`` of ``cut[1]`` are removed.

    One statement can load several files (``from pkg import a, b`` loads ``pkg/__init__``, ``a`` and
    ``b``), so a pair goes when all of its statements are among those removed.
    """
    v, w = cut
    lines = {e.line for e in g[v][w]}
    return {(v, x) for x, es in g[v].items() if all(e.line in lines for e in es)}


def _left(comp: list[Path], g: Graph, cut: tuple[Path, Path]) -> int:
    """Files still in cycles once the import statements from ``cut[0]`` of ``cut[1]`` are removed."""
    members = set(comp)
    drop = _dropped(g, cut)
    out = {v: [w for w in g[v] if w in members and (v, w) not in drop] for v in comp}
    return sum(len(c) for c in components(comp, out))


def _loop(comp: list[Path], g: Graph, cut: tuple[Path, Path]) -> list[Path]:
    """The shortest loop through ``cut``: its source, its target, ..., back to its source."""
    source, target = cut
    members = set(comp)
    prev = {target: None}
    queue = deque([target])
    while queue:
        v = queue.popleft()
        if v == source:
            break
        for w in sorted(g[v]):
            if w in members and w not in prev:
                prev[w] = v
                queue.append(w)
    path = [source]
    v = prev[source]
    while v is not None:
        path.append(v)
        v = prev[v]
    return [source, *reversed(path[1:]), source]


def analyze(repo: Path, deadline: float = float("inf"), tool_id: str = RULE) -> tuple[list[Finding], list[Path]]:
    files = walk_source_files(repo, set(EXTENSIONS))
    if time.monotonic() > deadline:
        raise ToolTimeout("while listing files")
    g = graph(repo, files)
    if time.monotonic() > deadline:
        raise ToolTimeout("while building the import graph")
    rel = lambda p: p.relative_to(repo).as_posix()  # noqa: E731
    findings = []
    for comp in components(sorted(g), {v: sorted(ws) for v, ws in g.items()}):
        members = set(comp)
        cuts = sorted(((v, w) for v in comp for w in g[v] if w in members), key=lambda c: (rel(c[0]), g[c[0]][c[1]][0].line, rel(c[1])))
        best, left = cuts[0], len(comp)
        for cut in cuts:
            if time.monotonic() > deadline:
                raise ToolTimeout("while choosing where to break a cycle")
            n = _left(comp, g, cut)
            if n < left:
                best, left = cut, n
            if n == 0:
                break
        loop = " → ".join(rel(p) for p in _loop(comp, g, best))
        after = "breaks it" if left == 0 else f"leaves {left} of them in cycles"
        shown = ", ".join(rel(p) for p in comp[:LISTED]) + (f" and {len(comp) - LISTED} more" if len(comp) > LISTED else "")
        first, *more = g[best[0]][best[1]]
        also = f" (and the one{'s' if len(more) > 1 else ''} on line{'s' if len(more) > 1 else ''} {', '.join(str(e.line) for e in more)})" if more else ""
        text = f'{len(comp)} files import each other in a cycle: {loop}. Removing this import of "{first.spec}"{also} {after}. Files: {shown}.'
        findings.append(Finding(str(first.source), first.line, first.line, 1, RULE, text, "warning", tool_id))
    findings.sort(key=lambda f: (f.path, f.line))
    return findings, files


class ImportCycleTool(RepoTool):
    rules = (RULE,)

    def __init__(self, root: Path) -> None:
        super().__init__(
            id="srcly-import-cycles",
            tool="srcly-import-cycles",
            label="srcly import cycles",
            source="srcly defaults",
            root=root,
            extensions=EXTENSIONS,
            timeout=timeout_for("srcly-import-cycles"),
        )

    def check(self):
        deadline = time.monotonic() + self.timeout
        findings, files = analyze(self.repo, deadline, self.id)
        # A cycle that crosses the folder is listed when its finding's import sits inside it.
        checked = [str(p) for p in files if self.inside(p) and kept(self.repo, p)]
        return [f for f in findings if self.inside(f.path)], checked
