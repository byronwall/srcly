"""srcly's ``import-cycle`` rule: files that import each other in a loop when they load.

A cycle makes load order decide whether an import is defined yet (``undefined`` at import time in
JavaScript, a partly loaded module in Python), and it ties the files together so none can move or be
tested alone. The rule takes the value imports of ``services/deps``' graph (``collect_edges``) and
finds each strongly connected component of 2 or more files (Tarjan). It leaves out:

- type imports (``import type``, or names used only as types): the build drops them;
- lazy imports (``import()``, a ``require`` or Python ``import`` inside a function): they load when the
  code runs, which is how a cycle is broken on purpose;
- test and fixture files, and packages outside the repo.

One finding per cycle, on the import whose removal leaves the fewest files in cycles (of several, the
first by path and line). The message shows the shortest loop through that import and lists the files.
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


Graph = dict[Path, dict[Path, DepEdge]]


def graph(repo: Path, files: list[Path]) -> Graph:
    """Value imports between repo files, one edge (the first line) per pair, tests left out."""
    edges, _ = collect_edges(repo, files)

    def kept(p: Path) -> bool:
        rel = p.relative_to(repo).as_posix()
        return not is_test_path(rel) and not _FIXTURES.search(rel)

    g: Graph = {}
    for e in edges:
        if e.type_only or e.lazy or not isinstance(e.target, Path) or e.target == e.source:
            continue
        if not kept(e.source) or not kept(e.target):
            continue
        out = g.setdefault(e.source, {})
        if e.target not in out or e.line < out[e.target].line:
            out[e.target] = e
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


def _left(comp: list[Path], g: Graph, cut: DepEdge) -> int:
    """Files still in cycles once ``cut`` is removed."""
    members = set(comp)
    out = {v: [w for w in g[v] if w in members and not (v == cut.source and w == cut.target)] for v in comp}
    return sum(len(c) for c in components(comp, out))


def _loop(comp: list[Path], g: Graph, cut: DepEdge) -> list[Path]:
    """The shortest loop through ``cut``: its source, its target, ..., back to its source."""
    members = set(comp)
    prev = {cut.target: None}
    queue = deque([cut.target])
    while queue:
        v = queue.popleft()
        if v == cut.source:
            break
        for w in sorted(g[v]):
            if w in members and w not in prev:
                prev[w] = v
                queue.append(w)
    path = [cut.source]
    v = prev[cut.source]
    while v is not None:
        path.append(v)
        v = prev[v]
    return [cut.source, *reversed(path[1:]), cut.source]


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
        cuts = sorted((e for v in comp for w, e in g[v].items() if w in members), key=lambda e: (rel(e.source), e.line, rel(e.target)))
        best, left = cuts[0], len(comp)
        for e in cuts:
            if time.monotonic() > deadline:
                raise ToolTimeout("while choosing where to break a cycle")
            n = _left(comp, g, e)
            if n < left:
                best, left = e, n
            if n == 0:
                break
        loop = " → ".join(rel(p) for p in _loop(comp, g, best))
        after = "breaks it" if left == 0 else f"leaves {left} of them in cycles"
        shown = ", ".join(rel(p) for p in comp[:LISTED]) + (f" and {len(comp) - LISTED} more" if len(comp) > LISTED else "")
        text = f'{len(comp)} files import each other in a cycle: {loop}. Removing this import of "{best.spec}" {after}. Files: {shown}.'
        findings.append(Finding(str(best.source), best.line, best.line, 1, RULE, text, "warning", tool_id))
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
        return [f for f in findings if self.inside(f.path)], [str(p) for p in files if self.inside(p)]
