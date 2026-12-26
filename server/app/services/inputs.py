"""
What a cached result was built from, and whether it still holds: the one question every cache asks.

A cache entry keeps two things:

- a key taken before the build: srcly's own code (``cache.code_stamp``, which an edit in a checkout
  changes where the version does not) and the root's scan fingerprint (``cache.fingerprint``: every
  listed file's path, mtime, size and mode);
- the stamps of every other path the build read or looked for (``note``): a config outside the
  listing, a declaration under ``node_modules``, a path that did not exist yet (stamped ``None``, so
  creating it later is a change), or ``<folder>/*.html`` for the set of pages under a folder. Each
  stamp is taken just before the read, so an edit during the build misses next time.

``recording()`` collects the stamps of a block, threads included when they start through ``bound``;
``unchanged()`` checks them on a hit. A stamp costs one ``stat`` (about 3 µs: 3,136 ``.d.ts`` files
took 10 ms on a Mac).
"""

from __future__ import annotations

import contextvars
import functools
import hashlib
import os
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from stat import S_ISDIR, S_ISLNK
from typing import Any, Callable, Iterable, Iterator, Optional

reads: ContextVar[Optional[dict]] = ContextVar("reads", default=None)
"""The collector of the innermost ``recording()``: path → ``stamp(path)``."""
CONFIG_GLOB = "tsconfig*.json"
PAGES = "*.html"
"""The name of the path that stands for the set of HTML pages under its folder (``html_pages``)."""
MAX_PAGE_FOLDERS = 10_000
"""Folders a ``PAGES`` stamp walks, nearest first: it is taken on every cached hit. A page added past them is not seen."""


def html_pages(folder: Path, limit: Optional[int] = None) -> Iterator[Path]:
    """The HTML pages under ``folder``, nearest first, outside ``node_modules`` and hidden folders."""
    todo = deque([str(folder)])
    walked = 0
    while todo and (limit is None or walked < limit):
        walked += 1
        try:
            entries = sorted(os.scandir(todo.popleft()), key=lambda e: e.name)
        except OSError:
            continue
        for e in entries:
            if e.is_dir(follow_symlinks=False):
                if e.name != "node_modules" and not e.name.startswith("."):
                    todo.append(e.path)
            elif e.name.endswith((".html", ".htm")):
                yield Path(e.path)


def stamp(path: Path) -> object:
    """A file's ``[mtime, size, mode]`` (a lost read permission is a change); for a folder, the tsconfig
    names in it (the resolver searches folders for configs); for ``<folder>/*.html``, a hash of the paths of
    the pages under the folder; None when missing. A link also has the path it leads to: two versions of a
    package can hold the same bytes at the same time stamps (#1216)."""
    if path.name == PAGES:
        return hashlib.sha256("\n".join(map(str, html_pages(path.parent, MAX_PAGE_FOLDERS))).encode("utf-8", "surrogateescape")).hexdigest()
    try:
        st = path.lstat()
        target = []
        if S_ISLNK(st.st_mode):
            st = path.stat()
            target = [os.path.realpath(path)]
        if S_ISDIR(st.st_mode):
            return sorted(f.name for f in path.glob(CONFIG_GLOB)) + target
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_size, st.st_mode, *target]


def note(path: Path) -> None:
    """Stamp a file the build reads or looks for, or a folder it searches, for the caller that is ``recording``."""
    if (collected := reads.get()) is not None and path not in collected:
        collected[path] = stamp(path)


@contextmanager
def recording() -> Iterator[dict]:
    """Collect the stamps of the block's reads; an outer collector also gets them."""
    outer = reads.get()
    collected: dict = {}
    token = reads.set(collected)
    try:
        yield collected
    finally:
        reads.reset(token)
        if outer is not None:
            for path, st in collected.items():
                outer.setdefault(path, st)


def bound(fn: Callable[..., Any]) -> Callable[..., Any]:
    """``fn`` run in a copy of this context, so a thread that runs it notes into this ``recording``."""
    return functools.partial(contextvars.copy_context().run, fn)


CHANGED_DURING_BUILD = ["changed during the build"]
"""A stamp no file has: the entry misses next time."""


def note_read(path: Path, since_ns: int) -> None:
    """Stamp a file a child process already read (it says so only when done). A file written at or after
    ``since_ns`` may have changed during the build, so it gets a stamp that never matches."""
    if (collected := reads.get()) is None or path in collected:
        return
    collected[path] = stamp(path)
    stamp_changed_since(since_ns, [path])


def stamp_changed_since(since_ns: int, paths: Iterable[Path] | None = None) -> None:
    """Give each recorded file (or each of ``paths``) written at or after ``since_ns`` a stamp that never matches:
    another process that works at the same time may have read the file before the change."""
    collected = reads.get() or {}
    for path in list(collected) if paths is None else paths:
        st = collected[path]
        if isinstance(st, list) and st and isinstance(st[0], int) and st[0] >= since_ns:
            collected[path] = CHANGED_DURING_BUILD


def carry(stamps: dict) -> None:
    """Pass a cached value's stamps, or those of another process, to the caller that is ``recording``: a hit read the
    same files as its build. Two stamps of one path that differ mean it changed between the reads: no stamp holds."""
    if (collected := reads.get()) is not None:
        for path, st in stamps.items():
            if collected.setdefault(Path(path), st) != st:
                collected[Path(path)] = CHANGED_DURING_BUILD


def unchanged(stamps: dict) -> bool:
    """Whether every path in ``stamps`` still has the stamp it had when read."""
    return all(stamp(Path(p)) == st for p, st in stamps.items())


def key(root: Path) -> tuple[str, str]:
    """The part of every key taken before a build: srcly's code and the root's scan fingerprint."""
    from app.services import cache

    return cache.code_stamp(), cache.fingerprint(root)
