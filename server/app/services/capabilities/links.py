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
from typing import Dict, List, Set, Tuple

COMMITS = 1000  # how far back co-change looks
BULK = 40  # a commit that touches more files than this is a sweep (a rename, a format); skip it


def imports(root: Path, language: str | None = None) -> Dict[str, Set[str]]:
    """Repo-relative file → the repo files it imports (externals and self-imports left out). Every
    file the graph read is a key, so a missing key means its imports are unknown, not empty. With
    ``language`` (``py`` or ``ts``), only that one's files, which takes less time to build."""
    return _links(root, language)[0]


def through_barrels(root: Path) -> Dict[str, Set[str]]:
    """Repo-relative file → the files it reaches through a barrel or ``__init__`` re-export. The
    graph names the defining file, not the barrel the code wrote in its import."""
    return edges(root)[1]


def barrels_named(root: Path) -> Dict[str, Set[str]]:
    """Repo-relative file → the barrels and ``__init__`` modules its imports name on the way to
    another file. ``imports`` holds the defining files; these are the modules the code wrote."""
    return _links(root)[2]


def _store(root: Path) -> Path:
    from app.services.cache import cache_dir

    return cache_dir().parent / "links" / f"{hashlib.sha256(str(root).encode()).hexdigest()[:32]}.json"


def edges(root: Path) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]]]:
    """``imports`` and ``through_barrels`` from one read."""
    return _links(root)[:2]


def _links(root: Path, language: str | None = None) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]], Dict[str, Set[str]]]:
    """The file links, from disk while nothing they were built from changed: the scan fingerprint
    (every listed file's stat, srcly's version) and every tsconfig the resolver read, ignored or
    outside the root included. Building the import graph takes seconds on a big repo; the links are small.
    With ``language``, that one's files only, from the whole repo's links when those still hold. Both are parts of one
    file under one key, so an older part never outlives a build for another state of the repo."""
    from app.services import inputs
    from app.services.deps.graph import LANGUAGES

    root = root.resolve()
    key = list(inputs.key(root))
    store = _store(root)
    parts: dict = {}
    try:
        data = json.loads(store.read_text())
        if data["key"] == key:
            parts = dict(data["parts"])
        for name in dict.fromkeys(("all", language or "all")):
            part = parts.get(name)
            if part is not None and inputs.unchanged(part["configs"]):
                inputs.carry(part["configs"])
                return tuple({f: set(ts) for f, ts in part[k].items() if not language or Path(f).suffix in LANGUAGES[language]}
                             for k in ("imports", "barrels", "named"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        parts = {}
    with inputs.recording() as reads:  # stamped when read, so an edit during the build misses next time
        out, barrels, named = _build(root, language)
    parts[language or "all"] = {
        "configs": {str(p): st for p, st in sorted(reads.items())},
        "imports": {f: sorted(ts) for f, ts in out.items()},
        "barrels": {f: sorted(ts) for f, ts in barrels.items()},
        "named": {f: sorted(ts) for f, ts in named.items()},
    }
    try:
        store.parent.mkdir(parents=True, exist_ok=True)
        tmp = store.with_name(f"{store.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps({"key": key, "parts": parts}))
        os.replace(tmp, store)
    except OSError:
        pass
    return out, barrels, named


def _build(root: Path, language: str | None = None) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]], Dict[str, Set[str]]]:
    from app.services.deps.graph import build_dependency_graph

    # Never the in-memory graph: its key is the source files only, so a tsconfig edit would reuse an
    # old graph and save it under the new disk key.
    graph = build_dependency_graph(root, use_cache=False, language=language)
    files: Dict[str, str] = {}
    for n in graph.nodes:
        if n.kind == "file" and n.abs_path:
            try:
                files[n.id] = Path(n.abs_path).resolve().relative_to(root).as_posix()
            except ValueError:
                continue
    unread = {n.id for n in graph.nodes if n.kind == "file" and n.unread}
    out: Dict[str, Set[str]] = {rel: set() for f, rel in files.items() if f not in unread}  # every file the graph read
    barrels: Dict[str, Set[str]] = {}
    named: Dict[str, Set[str]] = {}
    for e in graph.edges:
        s, t = e.source.split("#", 1)[0], e.target.split("#", 1)[0]
        if s in files and t in files and s != t:
            out.setdefault(files[s], set()).add(files[t])
            if e.via_barrel:
                barrels.setdefault(files[s], set()).add(files[t])
        for m in e.through or ():
            if s in files and m in files and s != m:
                named.setdefault(files[s], set()).add(files[m])
    return out, barrels, named


def commits(root: Path, limit: int = COMMITS, prefix: str = "") -> List[Set[str]]:
    """The file sets of the last ``limit`` non-merge commits, sweeps left out. Each checked-out
    submodule adds its own commits, its paths under its folder: the parent's log names only the folder."""
    from app.services.capabilities.check import _index_paths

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
        files = {prefix + line for line in chunk.splitlines() if line.strip()}
        if 1 < len(files) <= BULK:
            out.append(files)
    for sub in sorted(_index_paths(root)[1]):
        out += commits(root / sub, limit, f"{prefix}{sub}/")
    return out
