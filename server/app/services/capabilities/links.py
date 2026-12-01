"""
File-to-file links that map authoring reads: the static import graph and Git co-change.

``imports`` is the dependency graph the Imports view draws (TS and Python, barrels passed through),
cut to file → file. ``commits`` lists the file sets of recent commits, for co-change.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Dict, List, Set, Tuple

COMMITS = 1000  # how far back co-change looks
BULK = 40  # a commit that touches more files than this is a sweep (a rename, a format); skip it


def imports(root: Path) -> Dict[str, Set[str]]:
    """Repo-relative file → the repo files it imports (externals and self-imports left out). Every
    file the graph read is a key, so a missing key means its imports are unknown, not empty."""
    return _edges(root)[0]


def through_barrels(root: Path) -> Dict[str, Set[str]]:
    """Repo-relative file → the files it reaches through a barrel or ``__init__`` re-export. The
    graph names the defining file, not the barrel the code wrote in its import."""
    return _edges(root)[1]


def _edges(root: Path) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]]]:
    from app.services.deps.graph import build_dependency_graph

    root = root.resolve()
    graph = build_dependency_graph(root)
    files: Dict[str, str] = {}
    for n in graph.nodes:
        if n.kind == "file" and n.abs_path:
            try:
                files[n.id] = Path(n.abs_path).resolve().relative_to(root).as_posix()
            except ValueError:
                continue
    out: Dict[str, Set[str]] = {rel: set() for rel in files.values()}  # every file the graph read
    barrels: Dict[str, Set[str]] = {}
    for e in graph.edges:
        s, t = e.source.split("#", 1)[0], e.target.split("#", 1)[0]
        if s in files and t in files and s != t:
            out.setdefault(files[s], set()).add(files[t])
            if e.via_barrel:
                barrels.setdefault(files[s], set()).add(files[t])
    return out, barrels


def commits(root: Path, limit: int = COMMITS) -> List[Set[str]]:
    """The file sets of the last ``limit`` non-merge commits, sweeps left out."""
    proc = subprocess.run(
        # quotepath off: a non-ASCII name comes back as the scan spells it, not as "caf\303\251.ts"
        ["git", "-C", str(root), "-c", "core.quotepath=off", "log", "--no-merges", f"-n{limit}", "--name-only", "--format=%x00"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return []
    out = []
    for chunk in proc.stdout.split("\0"):
        files = {line for line in chunk.splitlines() if line.strip()}
        if 1 < len(files) <= BULK:
            out.append(files)
    return out
