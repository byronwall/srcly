"""
Run the data-flow checks behind the data-flow metrics from the app (#877): the data-flow check
(``facts``: file facts and implicit state, seconds) or the render-path check (``render``: the
four render-path metrics; minutes on a big project).

The app starts the data-flow check by itself after each scan (``auto_start``), once per root and
fingerprint; ``SRCLY_DATAFLOW_AUTO=0`` turns that off. One run per scan root at a time. A run asks
``collect`` without a fingerprint, so nothing is saved until the run is judged: a cancelled run, or
one whose files changed meanwhile, publishes nothing, and each result is saved only when it is
``ok``. The scan overlay reads the saved results, so the next tree request carries the new values.

An engine that was open before the run (the Data flow tab's) is rebuilt first when its Program is
older than the files, and a result is saved only when the Program that gave it matches the files
now. A scan that ends while a run is going starts no run of its own: it leaves its fingerprint
pending for the root, and the run starts the auto check for it when it ends. With no scan
meanwhile, a run starts nothing more, so files that keep changing cost at most one run per scan.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from app.services import cache
from app.services.dataflow import facts, saved, signals, state
from app.services.dataflow import engine as dataflow_engine

KINDS = ("facts", "render")


def auto_enabled() -> bool:
    """``SRCLY_DATAFLOW_AUTO``: on unless ``0``. The tests turn it off, so no test starts Node by accident."""
    return os.environ.get("SRCLY_DATAFLOW_AUTO", "1") != "0"


@dataclass
class Check:
    kind: str
    status: str = "running"  # running | done | failed | cancelled | stale
    message: str = ""
    started: float = field(default_factory=time.time)
    finished: Optional[float] = None
    cancel_requested: bool = False
    auto: bool = False
    """Started by the app after a scan, not by a click."""

    def snapshot(self) -> dict[str, Any]:
        end = self.finished or time.time()
        return {
            "kind": self.kind,
            "status": self.status,
            "message": self.message,
            "elapsed_seconds": round(end - self.started, 1),
        }


_lock = threading.Lock()
_checks: dict[Path, Check] = {}
# Root → the fingerprint an auto run was last started for: a run that did not finish is not retried on every scan.
_auto_tried: dict[Path, str] = {}
# Root → the fingerprint of the last scan that ended while a run was going: that run checks it when it ends.
_pending: dict[Path, str] = {}


def latest(root: Path) -> Optional[Check]:
    return _checks.get(root.resolve())


def start(
    root: Path, fingerprint: Optional[str], kind: str, *, registry: Any = None, auto: bool = False, pending: Optional[str] = None
) -> Check:
    """
    Start a run on a thread. Raises ``RuntimeError`` while one is running for
    ``root``; then ``pending``, if given, is left for that run to check when it
    ends, in the same lock step as the test, so no scan's files are lost.
    """
    root = root.resolve()
    with _lock:
        current = _checks.get(root)
        if current is not None and current.status == "running":
            if pending is not None:
                _pending[root] = pending
            raise RuntimeError(f"The {current.kind} check is still running")
        check = Check(kind, auto=auto)
        _checks[root] = check
    threading.Thread(target=_run, args=(root, fingerprint, check, registry), daemon=True, name=f"dataflow-check-{kind}").start()
    return check


def auto_start(root: Path, fingerprint: Optional[str], registry: Any = None) -> Optional[Check]:
    """
    Start the data-flow check after a scan when its results for these files
    are missing: auto runs are on, no check runs for the root, this
    fingerprint was not tried yet, and the root is a TypeScript project the
    engine can read. Never raises; the scan never waits for it.
    """
    try:
        if not auto_enabled() or fingerprint is None:
            return None
        root = root.resolve()
        with _lock:
            current = _checks.get(root)
            if current is not None and current.status == "running":
                _pending[root] = fingerprint
                return None
        # A run that finished for these files but no longer holds read a package that changed since: run again.
        if _auto_tried.get(root) == fingerprint and not (current is not None and current.status == "done"):
            return None
        if facts.snapshot(root, fingerprint).status == "ok" and state.snapshot(root, fingerprint).status == "ok":
            return None
        found = (registry or dataflow_engine.registry).probe(root)
        if not found.available or found.language != "typescript":
            return None
        # Marked once the run starts. If another run began since the test above, start leaves this fingerprint
        # pending for that run's end (break-it X17) and raises.
        check = start(root, fingerprint, "facts", registry=registry, auto=True, pending=fingerprint)
        _auto_tried[root] = fingerprint
        return check
    except Exception:  # noqa: BLE001 - a scan never fails for its background check
        return None


def cancel(root: Path, *, registry: Any = None) -> Optional[Check]:
    root = root.resolve()
    check = _checks.get(root)
    if check is None or check.status != "running":
        return check
    check.cancel_requested = True
    engine = (registry or dataflow_engine.registry).get(root)
    if engine is not None:
        engine.cancel_all()
    return check


def _status(engines: Any, root: Path) -> Optional[dict[str, Any]]:
    """The live engine's status for ``root``; None when no engine answers. Never starts one."""
    engine = engines.get(root)
    if engine is None:
        return None
    try:
        return engine.request("status", timeout=5.0)
    except dataflow_engine.EngineError:
        return None


def _read_current_files(engines: Any, root: Path, results: list[Any]) -> bool:
    """
    Whether each result came from a Program built on the files as they are
    now: its ``programHash`` equals the engine's hash of those files today.
    With no engine left to ask, the fingerprint check stands alone.
    """
    status = _status(engines, root)
    if status is None:
        return True
    hashes = {getattr(r.result, "programHash", None) for r in results if r.status == "ok" and r.result is not None}
    return not status.get("stale") and hashes <= {status.get("currentHash")}


def _run(root: Path, fingerprint: Optional[str], check: Check, registry: Any) -> None:
    engines = registry or dataflow_engine.registry
    # An auto run closes the engine only when it started it and nobody else used it meanwhile; an engine the
    # user opened (the Data flow tab, a route graph) stays open.
    opened = engines.get(root) is None and not engines.warming(root)
    used = engines.used(root)
    status, message = "failed", ""
    try:
        # An engine that was open before this run still holds the Program from before the edit: rebuild it first.
        status = None if opened else _status(engines, root)
        if status is not None and status.get("stale"):
            engines.query(root, "refresh", {}, timeout=dataflow_engine.BUILD_TIMEOUT)
        if check.kind == "facts":
            # One engine session: the file facts, then the implicit state.
            results = [facts.collect(root, fingerprint=None, use_cache=False, registry=registry)]
            if not check.cancel_requested:
                results.append(state.collect(root, fingerprint=None, use_cache=False, registry=registry))
        else:
            results = [signals.collect(root, fingerprint=None, use_cache=False, registry=registry)]
        failed = next((r for r in results if r.status != "ok"), None)
        if check.cancel_requested:
            status, message = "cancelled", "Cancelled. No result was saved."
        elif fingerprint is None or cache.fingerprint(root) != fingerprint or not _read_current_files(engines, root, results):
            status, message = "stale", "The source changed while the check ran. Run it again."
        else:
            for result in results:
                if result.status == "ok":
                    result.fingerprint = fingerprint
                    saved.save(result.KIND, root, result.as_dict())
            if failed is not None:
                status, message = "failed", failed.reason or "The check did not finish."
            else:
                status = "done"
    except Exception as exc:  # noqa: BLE001 - a run never takes the server down
        status, message = "failed", f"The check failed: {exc}"
    finally:
        if check.auto and opened and engines.used(root) == used:
            engines.close(root)
        # Under the lock: a scan that ends now either sees this run going and leaves its fingerprint, or starts its own.
        with _lock:
            check.status, check.message, check.finished = status, message, time.time()
            pending = _pending.pop(root, None)
    # A scan that ended during this run started none: check its files now. Without such a scan, start nothing.
    if pending is not None and status != "cancelled":
        auto_start(root, pending, registry)
