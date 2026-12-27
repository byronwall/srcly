"""
The last engine result per root, kept on disk for batch results the app shows
but does not wait for (``fileFacts``, ``stateSignals``, ``fileSignals``). The
app colors the treemap and marks the code viewer from it while the files still
match.

``Report`` and the functions below it are the one freshness rule for the
tier-1 results (``facts.py`` and ``state.py``): which saved run belongs to a
scan (root and fingerprint), which run a tree was drawn from (``key``), and
whether a file still has the bytes the run read (``started`` and ``digests``).
The fingerprint covers the files git lists; ``declarations`` covers the rest of
what the Program read, such as a package's ``.d.ts`` files (#1146) and the links
that led to them (#1216). ``code`` is srcly's own code: an engine edit in a checkout
leaves the version, so the fingerprint, as it was.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, ClassVar, Optional, TypeVar

from app.services import inputs

T = TypeVar("T")
R = TypeVar("R", bound="Report")

TS_SUFFIXES = (".ts", ".tsx", ".mts", ".cts")
# The N/A reason of a tier-1 metric while the data-flow check (facts and state) runs for the root.
RUNNING = "Calculating: the data-flow check is running"
# The N/A reason every data-flow metric gives a `.d.ts` file.
DECLARATION = "Declaration files hold no code to check"

# Bump when a saved ``Report`` records something new about what its run read: an older one is a miss.
FORMAT = 2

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


def code_stamp() -> str:
    from app.services.cache import code_stamp

    return code_stamp()


def save(kind: str, root: Path, data: dict[str, Any], at_ns: int | None = None) -> None:
    """``at_ns``: the time the file gets, when its content was read before now."""
    target = cache_file(kind, root)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(f".{os.getpid()}.tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(data, fh)
        if at_ns is not None:
            os.utime(tmp, ns=(at_ns, at_ns))
        os.replace(tmp, target)
    except OSError:
        pass  # the cache is best-effort


# -- one tier-1 run, and whether it still holds --------------------------------


@dataclass
class Report:
    """
    One run of a tier-1 engine op for a root. Subclasses name the op and its
    result model, and which files the result says the op read.
    """

    root: str
    """The engine root, absolute; result paths are relative to it."""
    status: str
    """``ok`` or ``na``."""
    reason: str = ""
    result: Optional[Any] = None
    fingerprint: Optional[str] = None
    started: float = 0.0
    """When the engine began reading the files: a file changed after it has lines this result does not match."""
    digests: dict[str, str] = field(default_factory=dict)
    """Absolute path → digest of each file the op read, taken when it finished: the code viewer marks a file only while its bytes match."""
    declarations: dict[str, Any] = field(default_factory=dict)
    """Absolute path → stamp (``inputs.stamp``) of each file the Program read beyond the project's own source, and of
    each link that led to one."""
    code: str = field(default_factory=code_stamp)
    """The stamp of srcly's code that ran the op (``cache.code_stamp``)."""

    KIND: ClassVar[str]
    OP: ClassVar[str]
    MODEL: ClassVar[Any]
    NOT_RUN: ClassVar[str]
    STALE: ClassVar[str]

    def read_files(self) -> list[str]:
        """The files the op read, relative to ``root``."""
        raise NotImplementedError

    def holds(self) -> bool:
        """Whether srcly's code, and what the Program read beyond the project's own source, are the same now. A saved
        result is used for a scan only when they are."""
        return self.code == code_stamp() and inputs.unchanged(self.declarations)

    def packages_hold(self) -> bool:
        """``holds`` for the packages alone: a declaration file of the project itself is an edit to its source."""
        # The stamp of a link ends in the folder it leads to; a workspace package is there, in the project.
        linked = [st[-1] for st in self.declarations.values() if st and isinstance(st[-1], str) and os.path.isabs(st[-1])]

        def package(path: str) -> bool:
            folders = Path(path).parents
            return "node_modules" in Path(path).parts or Path(self.root) not in folders or any(Path(link) in folders for link in linked)

        return inputs.unchanged({p: st for p, st in self.declarations.items() if package(p)})

    def key(self) -> Optional[str]:
        """Which result this is: the tree carries it, so the code viewer marks from this very result or not at all.
        A refresh that finds the same things keeps the key, so the open tree keeps its marks."""
        if self.status != "ok" or not self.fingerprint or self.result is None:
            return None
        found = json.dumps(self.result.model_dump(exclude_unset=True), sort_keys=True)
        return f"{self.fingerprint}@{hashlib.sha256(found.encode()).hexdigest()[:16]}"

    def path(self, rel: str) -> str:
        """An engine path (``/``-separated, relative to the root) as the scan spells absolute paths."""
        return os.path.normpath(os.path.join(self.root, rel))

    def as_dict(self) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "root": self.root,
            "status": self.status,
            "reason": self.reason,
            "fingerprint": self.fingerprint,
            "started": self.started,
            "digests": self.digests,
            "declarations": self.declarations,
            "code": self.code,
            "result": self.result.model_dump(exclude_unset=True) if self.result else None,
        }

    @classmethod
    def from_dict(cls: type[R], data: dict[str, Any]) -> R:
        if data.get("format") != FORMAT:
            raise ValueError("saved by an older srcly")
        result = data.get("result")
        return cls(
            root=data["root"],
            status=data["status"],
            reason=data.get("reason", ""),
            fingerprint=data.get("fingerprint"),
            started=data.get("started", 0.0),
            digests=data.get("digests") or {},
            declarations=data.get("declarations") or {},
            code=data.get("code", ""),
            result=cls.MODEL.model_validate(result) if result else None,
        )


def digest(path: str) -> Optional[str]:
    """A file's content digest, or None when it cannot be read."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def file_digests(report: Report) -> dict[str, str]:
    """The digest of every file the op read, by absolute path."""
    return {p: d for p in (report.path(f) for f in report.read_files()) if (d := digest(p)) is not None}


def declaration_stamps(engines: Any, root: Path, started: float) -> dict[str, Any]:
    """
    The stamps of the other files the live engine's Program read, and of the links to them. One written
    after ``started`` gets a stamp that never matches, so the next run reads it;
    so does every one when the Program is already older than its files.
    """
    from app.services.dataflow.engine import EngineError

    engine = engines.get(root)
    if engine is None:
        return {}
    try:
        status = engine.request("status", {"declarations": True}, timeout=5.0)
    except EngineError:
        return {}
    declarations = status.get("declarations") or []
    if status.get("stale"):
        return {path: inputs.CHANGED_DURING_BUILD for path in declarations}
    with inputs.recording() as stamps:
        for path in declarations:
            inputs.note_read(Path(path), int(started * 1e9))
    return {str(path): stamp for path, stamp in stamps.items()}


def cached(cls: type[R], root: Path) -> Optional[R]:
    """The last saved result for ``root``; an entry from before ``started`` was recorded is a miss, so the next run recomputes it."""
    hit = load(cls.KIND, root, cls.from_dict)
    return hit if hit is not None and hit.started else None


def snapshot(cls: type[R], root: Path, fingerprint: Optional[str]) -> R:
    """
    The saved result for exactly this scan root and these files, or N/A with
    how to get one. The tree and the code viewer both read it, so a result
    saved for a nested folder never stands in for the scan's own.
    """
    hit = cached(cls, root)
    if hit is None or fingerprint is None:
        return cls(str(root.resolve()), "na", cls.NOT_RUN)
    if hit.fingerprint != fingerprint or not hit.holds():
        return cls(str(root.resolve()), "na", cls.STALE)
    return hit


def for_marks(cls: type[R], file_path: Path, scan_root: Optional[str], key: Optional[str]) -> Optional[R]:
    """
    The saved run the scan's tree was drawn from (its ``key``), while
    ``file_path`` still has the bytes that run read and the packages it read are
    the same (#1217); else None. A newer run for the root (a rescan, a refresh)
    marks nothing until the tree reloads, so a count and its marks never come
    from different runs. An edit to another file of the project keeps the marks:
    else each edit would clear them everywhere.
    """
    report = cached(cls, Path(scan_root)) if scan_root and key else None
    if report is None or report.key() != key:
        return None
    try:
        # A file changed after the engine read it: its lines may have moved.
        if file_path.stat().st_mtime > report.started:
            return None
    except OSError:
        return None
    # A restore can bring other bytes with an older mtime: the bytes must be the ones read.
    path = str(file_path.resolve())
    if digest(path) != report.digests.get(path):
        return None
    return report if report.packages_hold() else None


def collect(
    cls: type[R],
    root: Path,
    *,
    params: dict[str, Any],
    timeout: float,
    fingerprint: Optional[str],
    use_cache: bool,
    registry: Any,
    not_typescript: str,
    failed: str,
) -> R:
    """
    Run ``cls.OP`` on ``root``. Never raises: no Node, no engine, a Python
    root, a crash or a timeout comes back N/A with the reason. Reuses the saved
    result when ``fingerprint`` matches it, and saves a new one when given one.
    """
    from app.services.dataflow import engine as dataflow_engine
    from app.services.dataflow.engine import EngineError

    root = root.resolve()
    if use_cache and fingerprint:
        hit = cached(cls, root)
        if hit is not None and hit.fingerprint == fingerprint and hit.status == "ok" and hit.holds():
            return hit
    registry = registry or dataflow_engine.registry
    # Both taken before the run: an edit during it must miss next time.
    started, code = time.time(), code_stamp()
    try:
        found = registry.probe(root)
        if not found.available:
            report = cls(str(root), "na", found.message or found.reason or "The data-flow engine is unavailable")
        elif found.language != "typescript":
            report = cls(str(root), "na", not_typescript)
        else:
            raw = registry.query(root, cls.OP, params, timeout=dataflow_engine.timeout_override() or timeout)
            report = cls(str(root), "ok", result=cls.MODEL.model_validate(raw))
    except EngineError as exc:
        report = cls(str(root), "na", f"{failed}: {exc.message}")
    report.fingerprint, report.started, report.code = fingerprint, started, code
    # Taken after the run: a file written during it fails the viewer's mtime check instead.
    report.digests = file_digests(report)
    if report.status == "ok":
        report.declarations = declaration_stamps(registry, root, started)
    # An N/A result is saved too, so the app can say why the count is missing; the next run tries again.
    if fingerprint:
        save(cls.KIND, root, report.as_dict())
    return report
