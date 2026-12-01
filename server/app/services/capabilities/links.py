"""
File-to-file links that map authoring reads: the static import graph and Git co-change.

``imports`` is the dependency graph the Imports view draws (TS and Python, barrels passed through),
cut to file → file. ``commits`` lists the file sets of recent commits, for co-change.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

COMMITS = 1000  # how far back co-change looks
BULK = 40  # a commit that touches more files than this is a sweep (a rename, a format); skip it


def imports(root: Path) -> Dict[str, Set[str]]:
    """Repo-relative file → the repo files it imports (externals and self-imports left out). Every
    file the graph read is a key, so a missing key means its imports are unknown, not empty."""
    return edges(root)[0]


def through_barrels(root: Path) -> Dict[str, Set[str]]:
    """Repo-relative file → the files it reaches through a barrel or ``__init__`` re-export. The
    graph names the defining file, not the barrel the code wrote in its import."""
    return edges(root)[1]


def _store(root: Path) -> Path:
    from app.services.cache import cache_dir

    return cache_dir().parent / "links" / f"{hashlib.sha256(str(root).encode()).hexdigest()[:32]}.json"


def _stat(path: str) -> Any:
    """A config file's ``[mtime, size]``; for a folder the resolver searched, the config names in it."""
    from app.services.deps.tsconfig import CONFIG_GLOB

    p = Path(path)
    try:
        if p.is_dir():
            return sorted(f.name for f in p.glob(CONFIG_GLOB))
        st = p.stat()
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_size]


def edges(root: Path) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]]]:
    """The file links, from disk while nothing they were built from changed: the scan fingerprint
    (every listed file's stat, srcly's version) and every tsconfig the resolver read, ignored or
    outside the root included. Building the import graph takes seconds on a big repo; the links are small."""
    from app.services.cache import fingerprint

    root = root.resolve()
    key = fingerprint(root)
    store = _store(root)
    try:
        data = json.loads(store.read_text())
        if data["key"] == key and all(_stat(p) == st for p, st in data["configs"].items()):
            return {f: set(ts) for f, ts in data["imports"].items()}, {f: set(ts) for f, ts in data["barrels"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    from app.services.deps.tsconfig import config_reads

    reads: Set[Path] = set()
    token = config_reads.set(reads)
    try:
        out, barrels = _build(root)
    finally:
        config_reads.reset(token)
    try:
        store.parent.mkdir(parents=True, exist_ok=True)
        tmp = store.with_name(f"{store.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(
            json.dumps(
                {
                    "key": key,
                    "configs": {str(p): _stat(str(p)) for p in sorted(reads)},
                    "imports": {f: sorted(ts) for f, ts in out.items()},
                    "barrels": {f: sorted(ts) for f, ts in barrels.items()},
                }
            )
        )
        os.replace(tmp, store)
    except OSError:
        pass
    return out, barrels


def _build(root: Path) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]]]:
    from app.services.deps.graph import build_dependency_graph

    # Never the in-memory graph: its key is the source files only, so a tsconfig edit would reuse an
    # old graph and save it under the new disk key.
    graph = build_dependency_graph(root, use_cache=False)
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
