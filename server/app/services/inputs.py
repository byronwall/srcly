"""
What a cached result was built from, and whether it still holds: the one question every cache asks.

A cache entry keeps two things:

- a key taken before the build: srcly's own code (``cache.code_stamp``, which an edit in a checkout
  changes where the version does not) and the root's scan fingerprint (``cache.fingerprint``: every
  listed file's path, mtime, size and mode);
- the stamps of every other path the build read or looked for (``note``): a config outside the
  listing, a declaration under ``node_modules``, a path that did not exist yet (stamped ``None``, so
  creating it later is a change). Each stamp is taken just before the read, so an edit during the
  build misses next time.

``recording()`` collects the stamps of a block, threads included when they start through ``bound``;
``unchanged()`` checks them on a hit. A stamp costs one ``stat`` (about 3 µs: 3,136 ``.d.ts`` files
took 10 ms on a Mac).
"""

from __future__ import annotations

import contextvars
import functools
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

reads: ContextVar[Optional[dict]] = ContextVar("reads", default=None)
"""The collector of the innermost ``recording()``: path → ``stamp(path)``."""
CONFIG_GLOB = "tsconfig*.json"


def stamp(path: Path) -> object:
    """A file's ``[mtime, size, mode]`` (a lost read permission is a change); for a folder, the tsconfig
    names in it (the resolver searches folders for configs); None when missing."""
    try:
        if path.is_dir():
            return sorted(f.name for f in path.glob(CONFIG_GLOB))
        st = path.stat()
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_size, st.st_mode]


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
    st = stamp(path)
    collected[path] = CHANGED_DURING_BUILD if isinstance(st, list) and isinstance(st[0], int) and st[0] >= since_ns else st


def carry(stamps: dict) -> None:
    """Pass a cached value's stamps to the caller that is ``recording``: a hit read the same files as its build."""
    if (collected := reads.get()) is not None:
        for path, st in stamps.items():
            collected.setdefault(Path(path), st)


def unchanged(stamps: dict) -> bool:
    """Whether every path in ``stamps`` still has the stamp it had when read."""
    return all(stamp(Path(p)) == st for p, st in stamps.items())


def key(root: Path) -> tuple[str, str]:
    """The part of every key taken before a build: srcly's code and the root's scan fingerprint."""
    from app.services import cache

    return cache.code_stamp(), cache.fingerprint(root)
