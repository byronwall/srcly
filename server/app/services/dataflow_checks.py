"""
Run the data-flow checks behind unavailable metrics from the app (#877): the implicit-state check
(seconds) or the render-path check (the six other data-flow metrics; minutes on a big project).

One run per scan root at a time. A run asks ``state.collect`` / ``signals.collect`` without a
fingerprint, so nothing is saved until the run is judged: a cancelled or failed run, or one whose
files changed meanwhile, publishes nothing. The scan overlay reads the saved result, so the next
tree request carries the new values.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from app.services import cache
from app.services.dataflow import saved, signals, state
from app.services.dataflow import engine as dataflow_engine

KINDS = ("state", "render")


@dataclass
class Check:
    kind: str
    status: str = "running"  # running | done | failed | cancelled | stale
    message: str = ""
    started: float = field(default_factory=time.time)
    finished: Optional[float] = None
    cancel_requested: bool = False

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


def latest(root: Path) -> Optional[Check]:
    return _checks.get(root.resolve())


def start(root: Path, fingerprint: Optional[str], kind: str, *, registry: Any = None) -> Check:
    """Start a run on a thread. Raises ``RuntimeError`` while one is running for ``root``."""
    root = root.resolve()
    with _lock:
        current = _checks.get(root)
        if current is not None and current.status == "running":
            raise RuntimeError(f"The {current.kind} check is still running")
        check = Check(kind)
        _checks[root] = check
    threading.Thread(target=_run, args=(root, fingerprint, check, registry), daemon=True, name=f"dataflow-check-{kind}").start()
    return check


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
    try:
        if check.kind == "state":
            result = state.collect(root, fingerprint=None, use_cache=False, registry=registry)
            kind = state.KIND
        else:
            result = signals.collect(root, fingerprint=None, use_cache=False, registry=registry)
            kind = signals.KIND
        if check.cancel_requested:
            check.status, check.message = "cancelled", "Cancelled. No result was saved."
        elif result.status != "ok":
            check.status, check.message = "failed", result.reason or "The check did not finish."
        elif fingerprint is None or cache.fingerprint(root) != fingerprint:
            check.status, check.message = "stale", "The source changed while the check ran. Run it again."
        else:
            result.fingerprint = fingerprint
            saved.save(kind, root, result.as_dict())
            check.status = "done"
    except Exception as exc:  # noqa: BLE001 - a run never takes the server down
        check.status, check.message = "failed", f"The check failed: {exc}"
    finally:
        check.finished = time.time()
