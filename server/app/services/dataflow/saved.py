"""
The last engine result per root, kept on disk for batch results the app shows
but never starts itself (``fileSignals``, ``stateSignals``). The app colors the
treemap and marks the code viewer from it while the files still match.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

T = TypeVar("T")

# Saved file → (its mtime, the parsed result): the app reads it on every tree request.
_memo: dict[Path, tuple[float, Any]] = {}


def cache_file(kind: str, root: Path) -> Path:
    from app.services.cache import cache_dir

    digest = hashlib.sha256(str(root).encode()).hexdigest()[:24]
    return cache_dir().parent / kind / f"{digest}.json.gz"


def load(kind: str, root: Path, parse: Callable[[dict[str, Any]], T]) -> Optional[T]:
    """The last finished result for ``root``, whatever its fingerprint."""
    path = cache_file(kind, root.resolve())
    try:
        mtime = path.stat().st_mtime
        hit = _memo.get(path)
        if hit is not None and hit[0] == mtime:
            return hit[1]
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            value = parse(json.load(fh))
    except Exception:  # noqa: BLE001 - a missing or bad entry is a miss
        return None
    _memo[path] = (mtime, value)
    return value


def save(kind: str, root: Path, data: dict[str, Any]) -> None:
    target = cache_file(kind, root)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(f".{os.getpid()}.tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, target)
    except OSError:
        pass  # the cache is best-effort


def latest_for_file(kind: str, path: Path, parse: Callable[[dict[str, Any]], T]) -> Optional[T]:
    """
    The saved result for the nearest folder above ``path`` that has one, when
    the file has not changed since it was computed (so the lines still match).
    """
    path = path.resolve()
    for folder in path.parents:
        hit = load(kind, folder, parse)
        if hit is None:
            continue
        try:
            if path.stat().st_mtime > cache_file(kind, folder).stat().st_mtime:
                return None
        except OSError:
            return None
        return hit
    return None
