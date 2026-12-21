"""
Run the data-flow checks behind the data-flow metrics from the app (#877): the data-flow check
(``facts``: file facts and implicit state, seconds) or the render-path check (``render``: the
four render-path metrics; minutes on a big project).

The app starts the data-flow check by itself after each scan (``auto_start``), once per root and
fingerprint; ``SRCLY_DATAFLOW_AUTO=0`` turns that off. One run per scan root at a time. A run asks
``collect`` without a fingerprint, so nothing is saved until the run is judged: a cancelled run, or
one whose files changed meanwhile, publishes nothing, and each result is saved only when it is
``ok``. The scan overlay reads the saved results, so the next tree request carries the new values.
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
# Root → the fingerprint an auto run was last started for: a failed run is not retried on every scan.
_auto_tried: dict[Path, str] = {}


def latest(root: Path) -> Optional[Check]:
    return _checks.get(root.resolve())


def start(root: Path, fingerprint: Optional[str], kind: str, *, registry: Any = None, auto: bool = False) -> Check:
    """Start a run on a thread. Raises ``RuntimeError`` while one is running for ``root``."""
    root = root.resolve()
    with _lock:
        current = _checks.get(root)
        if current is not None and current.status == "running":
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
        current = _checks.get(root)
        if current is not None and current.status == "running":
            return None
        if _auto_tried.get(root) == fingerprint:
            return None
        if facts.snapshot(root, fingerprint).status == "ok" and state.snapshot(root, fingerprint).status == "ok":
            return None
        found = (registry or dataflow_engine.registry).probe(root)
        if not found.available or found.language != "typescript":
            return None
        _auto_tried[root] = fingerprint
        return start(root, fingerprint, "facts", registry=registry, auto=True)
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


def _run(root: Path, fingerprint: Optional[str], check: Check, registry: Any) -> None:
    engines = registry or dataflow_engine.registry
    # An auto run closes the engine only when it started it; an engine the user opened stays open.
    opened = engines.get(root) is None
    try:
        if check.kind == "facts":
            # One engine session: the file facts, then the implicit state.
            results = [facts.collect(root, fingerprint=None, use_cache=False, registry=registry)]
            if not check.cancel_requested:
                results.append(state.collect(root, fingerprint=None, use_cache=False, registry=registry))
        else:
            results = [signals.collect(root, fingerprint=None, use_cache=False, registry=registry)]
        failed = next((r for r in results if r.status != "ok"), None)
        if check.cancel_requested:
            check.status, check.message = "cancelled", "Cancelled. No result was saved."
        elif fingerprint is None or cache.fingerprint(root) != fingerprint:
            check.status, check.message = "stale", "The source changed while the check ran. Run it again."
        else:
            for result in results:
                if result.status == "ok":
                    result.fingerprint = fingerprint
                    saved.save(result.KIND, root, result.as_dict())
            if failed is not None:
                check.status, check.message = "failed", failed.reason or "The check did not finish."
            else:
                check.status = "done"
    except Exception as exc:  # noqa: BLE001 - a run never takes the server down
        check.status, check.message = "failed", f"The check failed: {exc}"
    finally:
        if check.auto and opened:
            engines.close(root)
        check.finished = time.time()
