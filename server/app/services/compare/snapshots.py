"""
Turn a resolved ref into a scanned side: a metrics tree plus a dependency graph.

A commit is checked out with ``git worktree add --detach`` into srcly's cache
directory (never inside the repo), scanned with the normal pipeline, and
removed again, so the user's checkout, branch, index, and stash are never
touched. A commit never changes, so its result is cached by SHA with no
fingerprint walk. The working tree is scanned in place and uses the regular
path + mtime analysis cache.

Every path in a side is repo-relative (POSIX), so the two sides line up even
though they were scanned from different directories.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from app.services import analysis, cache, findings
from app.services.compare.git_refs import GitError, ResolvedRef, run_git
from app.services.deps.graph import build_dependency_graph
from app.services.scan_progress import NULL_OBSERVER, ScanObserver
from app.services.scan_workers import CancelToken

SIDE_FORMAT = 2
MAX_SIDE_ENTRIES = 40
# Snapshot checkouts older than this are leftovers from a killed process.
STALE_SNAPSHOT_SECONDS = 3600


@dataclass
class Side:
    ref: ResolvedRef
    tree: dict[str, Any]
    """Metrics tree (``Node`` JSON) with repo-relative paths."""
    graph: dict[str, Any]
    """Dependency graph JSON (``DepGraph``, by alias) with repo-relative ids."""
    files_total: int
    scan_seconds: float
    cached: bool


def _repo_key(repo: Path) -> str:
    return hashlib.sha256(str(repo.resolve()).encode()).hexdigest()[:16]


class SideCache:
    """Gzipped side JSON keyed by repo + commit SHA + srcly version + the analysis tree's format."""

    def __init__(self, directory: Optional[Path] = None) -> None:
        self._directory = directory
        self._lock = threading.Lock()

    @property
    def directory(self) -> Path:
        return self._directory or cache.cache_dir().parent / "compare"

    def _path(self, repo: Path, sha: str) -> Path:
        version = cache._srcly_version()
        key = hashlib.sha256(f"{repo.resolve()}\0{sha}\0{version}\0{SIDE_FORMAT}\0{cache.CACHE_FORMAT}".encode()).hexdigest()[:32]
        return self.directory / f"{key}.json.gz"

    def load(self, repo: Path, ref: ResolvedRef) -> Optional[Side]:
        if ref.sha is None:
            return None
        path = self._path(repo, ref.sha)
        try:
            payload = json.loads(gzip.decompress(path.read_bytes()))
            if payload.get("format") != SIDE_FORMAT or payload.get("sha") != ref.sha:
                return None
            os.utime(path)  # keep recently used entries through pruning
        except (OSError, ValueError, EOFError, gzip.BadGzipFile):
            return None
        return Side(
            ref=ref,
            tree=payload["tree"],
            graph=payload["graph"],
            files_total=int(payload.get("files_total", 0)),
            scan_seconds=float(payload.get("scan_seconds", 0.0)),
            cached=True,
        )

    def save(self, repo: Path, side: Side) -> None:
        if side.ref.sha is None:
            return
        path = self._path(repo, side.ref.sha)
        payload = {
            "format": SIDE_FORMAT,
            "sha": side.ref.sha,
            "tree": side.tree,
            "graph": side.graph,
            "files_total": side.files_total,
            "scan_seconds": side.scan_seconds,
        }
        try:
            with self._lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
                tmp.write_bytes(gzip.compress(json.dumps(payload).encode(), compresslevel=1))
                os.replace(tmp, path)
                entries = sorted(path.parent.glob("*.json.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
                for old in entries[MAX_SIDE_ENTRIES:]:
                    old.unlink(missing_ok=True)
        except OSError as exc:
            print(f"⚠️  Could not cache compare side {side.ref.label}: {exc}", file=sys.stderr, flush=True)


side_cache = SideCache()

# One scan per (repo, commit) at a time: a compare that needs a side being
# pre-warmed waits for it and then reads the cache instead of scanning twice.
_side_locks: dict[tuple[str, str], threading.Lock] = {}
_side_locks_guard = threading.Lock()


def _side_lock(repo: Path, sha: str) -> threading.Lock:
    with _side_locks_guard:
        return _side_locks.setdefault((str(repo), sha), threading.Lock())


def is_cached(repo: Path, ref: ResolvedRef, side_cache_: Optional[SideCache] = None) -> bool:
    return ref.sha is not None and (side_cache_ or side_cache)._path(repo.resolve(), ref.sha).exists()


def snapshots_dir() -> Path:
    # Resolved, as the scan's file paths are: a file outside the root it was given is dropped from the tree.
    return (cache.cache_dir().parent / "snapshots").resolve()


@contextmanager
def snapshot_checkout(repo: Path, sha: str) -> Iterator[Path]:
    """A detached, temporary checkout of ``sha``; removed on exit, even on error."""
    base = snapshots_dir()
    base.mkdir(parents=True, exist_ok=True)
    _prune_stale_snapshots(repo, base)
    target = base / f"{_repo_key(repo)}-{sha[:12]}-{os.getpid()}-{threading.get_ident()}"
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    # Hooks off: a post-checkout hook (husky, lefthook) must not run for a snapshot.
    run_git(repo, "-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", "--quiet", str(target), sha)
    try:
        yield target
    finally:
        _remove_checkout(repo, target)


def _remove_checkout(repo: Path, target: Path) -> None:
    try:
        run_git(repo, "worktree", "remove", "--force", str(target))
    except GitError:
        shutil.rmtree(target, ignore_errors=True)
        try:
            run_git(repo, "worktree", "prune")
        except GitError:
            pass


def _prune_stale_snapshots(repo: Path, base: Path) -> None:
    prefix = f"{_repo_key(repo)}-"
    now = time.time()
    stale = False
    for entry in base.iterdir():
        if not entry.name.startswith(prefix):
            continue
        try:
            age = now - entry.stat().st_mtime
        except OSError:
            continue
        if age > STALE_SNAPSHOT_SECONDS:
            _remove_checkout(repo, entry)
            stale = True
    if stale:
        try:
            run_git(repo, "worktree", "prune")
        except GitError:
            pass


def relativize_tree(tree: dict[str, Any], root: Path, name: str) -> dict[str, Any]:
    """Rewrite every ``path`` in a ``Node`` JSON tree to be relative to ``root``."""
    root_str = str(root.resolve())

    def rel(path: str) -> str:
        if path == root_str:
            return ""
        if path.startswith(root_str + os.sep):
            return path[len(root_str) + 1 :].replace(os.sep, "/")
        return path

    def walk(node: dict[str, Any]) -> None:
        node["path"] = rel(node.get("path", ""))
        for child in node.get("children") or []:
            walk(child)

    walk(tree)
    tree["name"] = name
    return tree


def graph_json(root: Path, *, keep_abs_paths: bool, use_cache: bool) -> dict[str, Any]:
    graph = build_dependency_graph(root, use_cache=use_cache).model_dump(
        mode="json", by_alias=True, exclude_none=True
    )
    if not keep_abs_paths:
        for node in graph["nodes"]:
            node.pop("absPath", None)
    return graph


def _with_checks(tree_json: dict[str, Any], root: Path, *, fingerprint: Optional[str]) -> dict[str, Any]:
    """
    Lay findings over a side's tree (paths still absolute). Compare uses only
    the portable checkers (ruff and srcly's TS rules): a snapshot checkout has
    no ``node_modules``, and both sides must be checked by the same tools or
    the diff would compare tsc on one side with nothing on the other.
    """
    result = findings.collect(root, fingerprint=fingerprint, portable=True)
    return findings.apply_to_tree(tree_json, result)


def with_dataflow(repo: Path, side: Side, then: Optional[Callable[[Path, Any, Any, bool], None]] = None) -> None:
    """
    Lay data-flow metrics over a loaded side (``compare --dataflow``): the
    file facts (impossible defenses, repeated forks and the rest) and the
    render-path report. A
    commit side gets its own throwaway checkout, since the side cache keeps no
    files; its engine is closed after. Like compare's checks, a checkout has
    no ``node_modules``, so both sides use srcly's bundled TypeScript.
    ``then(root, signals, facts, close)`` runs while the side's files are still on
    disk (the data-flow changes read flow signatures there); ``close`` says
    the checkout is a throwaway whose engines it must stop.
    """
    from app.services.dataflow import engine as dataflow_engine
    from app.services.dataflow import facts, signals

    def apply(root: Path, *, fingerprint: Optional[str], close: bool) -> None:
        found = facts.collect(root, fingerprint=fingerprint)
        result = signals.collect(root, fingerprint=fingerprint, close_after=close and then is None)
        root_str = str(root.resolve())
        path_of = lambda p: os.path.join(root_str, p) if p else root_str  # noqa: E731
        facts.apply_to_tree(side.tree, found, path_of)
        signals.apply_to_tree(side.tree, result, path_of)
        if then is None:
            return
        try:
            then(root, result, found, close)
        finally:
            if close:
                dataflow_engine.registry.close(root)

    if side.ref.is_worktree or side.ref.sha is None:
        root = side.ref.root(repo)
        apply(root, fingerprint=cache.fingerprint(root), close=False)
        return
    with snapshot_checkout(repo, side.ref.sha) as checkout:
        apply(checkout, fingerprint=None, close=True)


def load_side(
    repo: Path,
    ref: ResolvedRef,
    *,
    cancel: Optional[CancelToken] = None,
    observer: ScanObserver = NULL_OBSERVER,
    force: bool = False,
    side_cache_: Optional[SideCache] = None,
    on_step: Callable[[Optional[str]], None] = lambda _step: None,
) -> Side:
    """
    Scan one side, from cache when possible. ``on_step`` hears each step as it
    starts (``cache``, ``checkout``, ``scan``, ``graph``, ``cleanup``) so callers
    can time where a cold side spends its time.
    """
    store = side_cache_ or side_cache
    repo = repo.resolve()
    if ref.is_worktree:
        # Another worktree is scanned in place, like the repo's own working
        # tree; the analysis cache is keyed by its absolute path.
        return _load_worktree(
            ref.root(repo), ref, cancel=cancel, observer=observer, force=force, on_step=on_step, name=repo.name
        )

    with _side_lock(repo, ref.sha):
        if not force:
            on_step("cache")
            hit = store.load(repo, ref)
            if hit is not None:
                return hit
        return _scan_commit(repo, ref, store, cancel=cancel, observer=observer, on_step=on_step)


def _scan_commit(
    repo: Path,
    ref: ResolvedRef,
    store: SideCache,
    *,
    cancel: Optional[CancelToken],
    observer: ScanObserver,
    on_step: Callable[[Optional[str]], None],
) -> Side:
    started = time.monotonic()
    on_step("checkout")
    with snapshot_checkout(repo, ref.sha) as checkout:
        on_step("scan")
        tree_json = json.loads(analysis.scan_codebase_json(checkout, verbose=False, cancel=cancel, observer=observer))
        files_total = int(tree_json["metrics"]["file_count"])
        on_step("checks")
        tree_json = _with_checks(tree_json, checkout, fingerprint=None)
        on_step("graph")
        graph = graph_json(checkout, keep_abs_paths=False, use_cache=False)
        tree_json = relativize_tree(tree_json, checkout, repo.name)
        on_step("cleanup")
    side = Side(
        ref=ref,
        tree=tree_json,
        graph=graph,
        files_total=files_total,
        scan_seconds=round(time.monotonic() - started, 3),
        cached=False,
    )
    store.save(repo, side)
    return side


def _load_worktree(
    repo: Path,
    ref: ResolvedRef,
    *,
    cancel: Optional[CancelToken],
    observer: ScanObserver,
    force: bool,
    on_step: Callable[[Optional[str]], None] = lambda _step: None,
    name: Optional[str] = None,
) -> Side:
    started = time.monotonic()
    on_step("cache")
    entry = None if force else cache.analysis_cache.load(repo)
    if entry is not None:
        tree_json = json.loads(entry.data)
        files_total, cached = entry.files_total, True
        fingerprint = entry.fingerprint
    else:
        fingerprint = cache.fingerprint(repo)
        on_step("scan")
        data = analysis.scan_codebase_json(repo, verbose=False, cancel=cancel, observer=observer)
        tree_json, cached = json.loads(data), False
        files_total = int(tree_json["metrics"]["file_count"])
        cache.analysis_cache.save(
            repo,
            fingerprint,
            cache.pack(data),
            files_total=files_total,
            files_failed=int(tree_json["metrics"].get("analysis_failed_count") or 0),
            scan_seconds=time.monotonic() - started,
        )
    on_step("checks")
    tree_json = _with_checks(tree_json, repo, fingerprint=fingerprint)
    on_step("graph")
    graph = graph_json(repo, keep_abs_paths=True, use_cache=True)
    return Side(
        ref=ref,
        tree=relativize_tree(tree_json, repo, name or repo.name),
        graph=graph,
        files_total=files_total,
        scan_seconds=round(time.monotonic() - started, 3),
        cached=cached,
    )
