"""
Background scan jobs with pollable progress, used by the SSE progress API.

A job runs ``analysis.scan_codebase`` on its own thread and records progress
in a snapshot guarded by a lock. Every change bumps ``version``; readers (the
SSE stream, the polling endpoint) compare versions to decide whether there is
anything new to send. Nothing here touches asyncio, so the scan thread never
needs to coordinate with the event loop.
"""

from __future__ import annotations

import gzip
import json
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel
from pydantic_core import PydanticUndefined
from starlette.requests import Request
from starlette.responses import Response

from app.models import Metrics, Node
from app.services import activity, analysis, cache, dataflow_checks, findings
from app.services.dataflow import facts as dataflow_facts
from app.services.dataflow import signals as dataflow_signals
from app.services.dataflow import state as dataflow_state
from app.services.scan_progress import ScanObserver
from app.services.scan_workers import CancelToken, ScanCancelled

ScanPhase = Literal["queued", "discovering", "analyzing", "building", "complete", "failed", "cancelled"]
TERMINAL_PHASES: frozenset[str] = frozenset({"complete", "failed", "cancelled"})

# Finished jobs kept around so late subscribers can still read the outcome and
# fetch the result. Results can be large, so keep this small.
MAX_FINISHED_JOBS = 4
# Most recent per-file failures included in snapshots.
MAX_REPORTED_FAILURES = 20
# Longest-running in-flight files included in snapshots.
MAX_REPORTED_IN_PROGRESS = 5


def serialize_tree(tree: Node) -> bytes:
    """Encode a tree exactly as FastAPI would for ``response_model=Node``."""
    return tree.model_dump_json(by_alias=True).encode()


def _field_defaults(model: type[BaseModel]) -> dict[str, Any]:
    defaults = {}
    for name, info in model.model_fields.items():
        if info.default_factory is not None:
            defaults[name] = info.default_factory()
        elif info.default is not PydanticUndefined:
            defaults[name] = info.default
    return defaults


# What the compact encoding leaves out, straight from the models. The client
# fills the same values back in (client/src/utils/normalizeTree.ts;
# tests/test_payload_defaults.py fails when the two drift apart).
NODE_DEFAULTS: dict[str, Any] = _field_defaults(Node)
METRIC_DEFAULTS: dict[str, Any] = _field_defaults(Metrics)


def child_path_separator(parent_type: str) -> str:
    """How a child's ``path`` extends its parent's: ``/`` in folders, ``::`` in code."""
    return "/" if parent_type == "folder" else "::"


def _is_default(value: Any, default: Any) -> bool:
    # ``type`` guards against 0 == False and 1 == True; 0 and 0.0 are both
    # fine (JSON numbers don't keep the difference).
    return value == default and (type(value) is type(default) or {type(value), type(default)} == {int, float})


def compact_tree(tree: dict[str, Any]) -> dict[str, Any]:
    """
    Shrink a ``Node`` JSON tree for the browser, in place, and return it.

    - Node and metric fields at their model default are left out. Most nodes
      are scopes whose metrics are nearly all N/A (``None``) or 0.
    - A child's ``path`` is left out when it is the parent's path, the
      separator from ``child_path_separator``, and the child's name. Paths
      are absolute, so this is half of what remains. Any other path is kept.

    Only the tree served to the browser is compact: the analysis cache,
    compare and the CLI reports keep the full shape. The client puts
    everything back in ``normalizeTree`` (client/src/utils/normalizeTree.ts),
    and ``expand_tree`` is the server-side inverse.
    """
    stack: list[tuple[dict[str, Any], Optional[str]]] = [(tree, None)]
    while stack:
        node, expected_path = stack.pop()
        path = node.get("path")
        children = node.get("children") or ()
        if children:
            prefix = f"{path}{child_path_separator(node.get('type', ''))}"
            for child in children:
                stack.append((child, prefix + child.get("name", "")))
        if expected_path is not None and path == expected_path:
            del node["path"]
        metrics = node.get("metrics")
        if isinstance(metrics, dict):
            for key in [k for k, v in metrics.items() if k in METRIC_DEFAULTS and _is_default(v, METRIC_DEFAULTS[k])]:
                del metrics[key]
        for key in [k for k, v in node.items() if k in NODE_DEFAULTS and _is_default(v, NODE_DEFAULTS[k])]:
            del node[key]
    return tree


def expand_tree(tree: dict[str, Any]) -> dict[str, Any]:
    """The inverse of ``compact_tree``, in place: every default and path filled back in."""
    stack = [tree]
    while stack:
        node = stack.pop()
        for key, default in NODE_DEFAULTS.items():
            if key not in node:
                node[key] = [] if key == "children" else default
        node["metrics"] = {**METRIC_DEFAULTS, **(node.get("metrics") or {})}
        prefix = f"{node['path']}{child_path_separator(node['type'])}"
        for child in node["children"]:
            child.setdefault("path", prefix + child["name"])
            stack.append(child)
    return tree


def _accepts_gzip(request: Request) -> bool:
    return "gzip" in request.headers.get("accept-encoding", "").lower()


@dataclass
class _Failure:
    path: str
    reason: str
    detail: str


@dataclass
class ScanJob(ScanObserver):
    root_path: Path
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    cancel_token: CancelToken = field(default_factory=CancelToken)

    phase: ScanPhase = "queued"
    files_discovered: int = 0
    files_total: int = 0
    files_done: int = 0
    files_failed: int = 0
    current_path: Optional[str] = None
    error: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    started_monotonic: Optional[float] = None
    finished_monotonic: Optional[float] = None
    result: Optional[Node] = None
    version: int = 0
    # True when the result came from the analysis cache instead of a scan.
    cached: bool = False
    # Fingerprint of the root taken before scanning, for the cache entry.
    fingerprint: Optional[str] = None
    # When the cached result was taken (Unix seconds), for cached jobs.
    cached_at: Optional[float] = None

    _failures: deque = field(default_factory=lambda: deque(maxlen=MAX_REPORTED_FAILURES))
    # path -> monotonic start time, insertion-ordered so the oldest is first.
    _in_progress: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _done: threading.Event = field(default_factory=threading.Event)
    _result_json: Optional[bytes] = None
    _result_json_lock: threading.Lock = field(default_factory=threading.Lock)
    _file_paths: Optional[frozenset[str]] = None
    _projection: Optional[tuple] = None
    # window -> (activity + findings state the bytes were built with, bytes)
    _overlay_json: dict = field(default_factory=dict)
    # window -> (the overlay bytes it compressed, gzip of them)
    _overlay_gzip: dict = field(default_factory=dict)
    # Lint and type checks, run beside the scan (``services/findings``).
    findings_job: Optional[findings.FindingsJob] = None

    # -- state -------------------------------------------------------------

    @property
    def finished(self) -> bool:
        return self.phase in TERMINAL_PHASES

    def _update(self, **changes) -> None:
        with self._lock:
            for key, value in changes.items():
                setattr(self, key, value)
            self.version += 1

    def snapshot(self) -> dict:
        with self._lock:
            now = time.monotonic()
            end = self.finished_monotonic or now
            elapsed = 0.0 if self.started_monotonic is None else end - self.started_monotonic
            return {
                "id": self.id,
                "path": str(self.root_path),
                "phase": self.phase,
                "version": self.version,
                "files_discovered": self.files_discovered,
                "files_total": self.files_total,
                "files_done": self.files_done,
                "files_failed": self.files_failed,
                "current_path": self.current_path,
                "elapsed_seconds": round(elapsed, 3),
                "error": self.error,
                "cached": self.cached,
                "cached_at": self.cached_at,
                "failures": [
                    {"path": f.path, "reason": f.reason, "detail": f.detail} for f in self._failures
                ],
                "in_progress": [
                    {"path": path, "running_seconds": round(now - started, 1)}
                    for path, started in list(self._in_progress.items())[:MAX_REPORTED_IN_PROGRESS]
                ],
            }

    def wait(self, timeout: Optional[float] = None) -> bool:
        """Block until the job finishes. Returns False on timeout."""
        return self._done.wait(timeout)

    def cancel(self) -> None:
        self.cancel_token.cancel()

    def result_json(self) -> bytes:
        """
        The result tree as JSON bytes, encoded once and shared by every reader.

        Large repos produce trees of tens of MB. Letting FastAPI serialize a
        ``Node`` response runs the encoding on the event loop, which stalls
        every other request for seconds. Callers run this in a worker thread
        (a plain ``def`` endpoint) and return the bytes as-is.
        """
        with self._result_json_lock:
            if self._result_json is None:
                if self.result is None:
                    raise ValueError(f"Scan {self.id} has no result (phase: {self.phase})")
                self._result_json = serialize_tree(self.result)
            return self._result_json

    def result_json_overlaid(self, window: Optional[str] = None) -> bytes:
        """
        The result tree with Git activity for ``window`` and the lint/type
        findings laid over it, compacted for the browser (``compact_tree``).

        The analysis cache stores the full tree without either, so a new
        window, HEAD, or finished checks only redo the overlay, never the
        analyzers. Bytes are reused while neither changed.
        """
        return self._overlay(window)[1]

    def result_gzip_overlaid(self, window: Optional[str] = None) -> bytes:
        """``result_json_overlaid`` gzipped, compressed once per overlay (about 0.05 s for 8 MB)."""
        data = self._overlay(window)[1]
        window = activity.normalize_window(window)
        with self._result_json_lock:
            hit = self._overlay_gzip.get(window)
            if hit is not None and hit[0] is data:
                return hit[1]
        compressed = gzip.compress(data, compresslevel=6)
        with self._result_json_lock:
            self._overlay_gzip[window] = (data, compressed)
        return compressed

    def result_response(self, request: Request, window: Optional[str] = None) -> Response:
        """The overlaid tree, gzipped when the request accepts it (every browser does)."""
        if _accepts_gzip(request):
            return Response(
                content=self.result_gzip_overlaid(window),
                media_type="application/json",
                headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"},
            )
        return Response(
            content=self.result_json_overlaid(window),
            media_type="application/json",
            headers={"Vary": "Accept-Encoding"},
        )

    def _overlay(self, window: Optional[str]) -> tuple[tuple, bytes]:
        window = activity.normalize_window(window)
        result = activity.collect(self.root_path, window)
        checks = self.findings_result()
        # Data-flow metrics only from saved runs on these very files: the engine never starts here.
        # With none, each TS file's metrics are N/A with why (never run, running, older source, or the failure).
        facts = dataflow_facts.snapshot(self.root_path, self.fingerprint)
        flow = dataflow_signals.snapshot(self.root_path, self.fingerprint)
        machines = dataflow_state.snapshot(self.root_path, self.fingerprint)
        check = dataflow_checks.latest(self.root_path)
        facts_running = check is not None and check.kind == "facts" and check.status == "running"
        signature = (
            result.status, result.reason, result.note, result.head, result.repo_root, len(result.files),
            checks.status, id(self.findings_job),
            *((r.status, r.reason, r.fingerprint, r.started) for r in (facts, flow, machines)),
            # A check that starts or ends changes the N/A reasons, and its result lands in the saved stores above.
            (check.kind, check.status) if check else None,
        )
        with self._result_json_lock:
            hit = self._overlay_json.get(window)
            if hit is not None and hit[0] == signature:
                return hit
        tree = json.loads(self.result_json())
        activity.apply_to_tree(tree, result, activity.scan_path_mapper(self.root_path, result))
        findings.apply_to_tree(tree, checks, self.findings_projection(checks, facts))
        dataflow_facts.apply_to_tree(tree, facts, running=facts_running)
        dataflow_signals.apply_to_tree(tree, flow)
        dataflow_state.apply_to_tree(tree, machines, running=facts_running)
        # The code viewer sends these back, so its marks come from the runs behind these counts.
        tree["facts_snapshot"] = facts.key()
        tree["state_snapshot"] = machines.key()
        tree["dataflow_check"] = check.snapshot() if check else None
        data = json.dumps(compact_tree(tree), separators=(",", ":")).encode()
        with self._result_json_lock:
            self._overlay_json[window] = (signature, data)
        return signature, data

    def file_paths(self) -> frozenset[str]:
        """
        The scan tree's file paths, from the JSON the overlay counts over (a cached job has only that): the
        Findings view counts a finding only where the tree has its file.
        """
        if self._file_paths is None:
            from app.services.findings.overlay import tree_files

            self._file_paths = tree_files(json.loads(self.result_json()))
        return self._file_paths

    def findings_projection(self, checks: Any, flow: Any) -> Any:
        """
        The one findings projection for this scan's tree, its checks and its data-flow snapshot: the tree's counts,
        the Findings view and the Explorer's rule column all read it. Built again only when the checks or the
        data-flow snapshot change.
        """
        from app.services.findings.projection import Projection

        # A facts check running for this root: its N/A cells are pending, as the facts metric column shows them.
        check = dataflow_checks.latest(self.root_path)
        running = check is not None and check.kind == "facts" and check.status == "running"
        key = (id(checks), checks.status, flow.status, flow.reason, flow.fingerprint, id(flow.result), running)
        with self._result_json_lock:
            hit = self._projection
            if hit is not None and hit[0] == key and hit[1].result is checks:
                return hit[1]
        view = Projection(Path(checks.root), checks, flow, self.file_paths(), running)
        with self._result_json_lock:
            self._projection = (key, view)
        return view

    def start_findings(self) -> None:
        if self.findings_job is None:
            self.findings_job = findings.manager.start(self.root_path, self.fingerprint)

    def findings_result(self) -> findings.FindingsResult:
        if self.findings_job is None:
            return findings.FindingsResult(root=str(self.root_path), status="na", reason="Checks did not start")
        return self.findings_job.result

    # -- ScanObserver --------------------------------------------------------

    def discovering(self, files_found: int, current_dir: str) -> None:
        self._update(phase="discovering", files_discovered=files_found, current_path=current_dir)

    def analyzing(self, files_total: int) -> None:
        self._update(
            phase="analyzing",
            files_discovered=files_total,
            files_total=files_total,
            current_path=None,
        )

    def file_started(self, path: str) -> None:
        with self._lock:
            self._in_progress[path] = time.monotonic()
            self.version += 1

    def file_done(self, files_done, files_total, path, failure_reason, failure_detail="") -> None:
        with self._lock:
            self._in_progress.pop(path, None)
            self.files_done = files_done
            self.files_total = files_total
            self.current_path = path
            if failure_reason is not None:
                self.files_failed += 1
                self._failures.append(_Failure(path, failure_reason, failure_detail))
            self.version += 1

    def building(self) -> None:
        self._update(phase="building", current_path=None)

    # -- execution -----------------------------------------------------------

    @classmethod
    def from_cache(cls, root_path: Path, entry: cache.CachedAnalysis) -> "ScanJob":
        """A job that is already complete, serving a cached result."""
        now = time.monotonic()
        job = cls(
            root_path=root_path,
            phase="complete",
            files_discovered=entry.files_total,
            files_total=entry.files_total,
            files_done=entry.files_total,
            files_failed=entry.files_failed,
            started_monotonic=now,
            finished_monotonic=now,
            cached=True,
            cached_at=entry.created_at,
            fingerprint=entry.fingerprint,
        )
        job._result_json = entry.data
        job._done.set()
        job.start_findings()
        # The data-flow check fills the tree's data-flow metrics in the background; the result never waits for it.
        dataflow_checks.auto_start(job.root_path, job.fingerprint)
        return job

    def run(self) -> None:
        self._update(started_monotonic=time.monotonic())
        try:
            # Taken before scanning: an edit made mid-scan then invalidates
            # the entry instead of being silently baked into it.
            self.fingerprint = cache.fingerprint(self.root_path)
            # Checks run beside the analyzers; the result waits for neither.
            self.start_findings()
            tree = analysis.scan_codebase(
                self.root_path, verbose=False, cancel=self.cancel_token, observer=self
            )
        except ScanCancelled:
            self._finish("cancelled")
        except Exception as exc:  # noqa: BLE001 - surfaced to the client
            self._finish("failed", error=f"{type(exc).__name__}: {exc}")
        else:
            # Before the result is published: the client fetches the tree the moment the scan reports done, and that
            # tree must already say the check runs, or the client never polls it.
            dataflow_checks.auto_start(self.root_path, self.fingerprint)
            self._finish("complete", result=tree)
            self._save_to_cache()

    def _save_to_cache(self) -> None:
        try:
            snapshot = self.snapshot()
            cache.analysis_cache.save(
                self.root_path,
                self.fingerprint,
                self.result_json(),
                files_total=snapshot["files_total"],
                files_failed=snapshot["files_failed"],
                scan_seconds=snapshot["elapsed_seconds"],
            )
        except Exception as exc:  # noqa: BLE001 - the cache is best-effort
            print(f"⚠️  Could not cache analysis of {self.root_path}: {exc}", file=sys.stderr, flush=True)

    def _finish(self, phase: ScanPhase, **changes) -> None:
        with self._lock:
            self._in_progress.clear()
        self._update(phase=phase, current_path=None, finished_monotonic=time.monotonic(), **changes)
        self._done.set()


class ScanJobManager:
    """Owns scan jobs: starts them, deduplicates by path, and prunes old ones."""

    def __init__(self, max_finished: int = MAX_FINISHED_JOBS) -> None:
        self._jobs: dict[str, ScanJob] = {}
        self._lock = threading.Lock()
        self._max_finished = max_finished

    def start(self, root_path: Path, force: bool = False) -> ScanJob:
        """
        Start a scan of ``root_path``, or return the one already running for it.

        Unless ``force`` is set, an unchanged cached analysis is returned as an
        already-complete job without scanning.
        """
        resolved = root_path.resolve()
        with self._lock:
            running = self._running_locked(resolved)
            if running is not None:
                return running

        # Checking the cache walks the tree, so do it outside the lock.
        entry = None if force else cache.analysis_cache.load(resolved)

        with self._lock:
            running = self._running_locked(resolved)
            if running is not None:
                return running
            job = ScanJob.from_cache(resolved, entry) if entry else ScanJob(root_path=resolved)
            self._jobs[job.id] = job
            self._prune_locked()

        if not job.finished:
            thread = threading.Thread(target=job.run, name=f"srcly-scan-{job.id}", daemon=True)
            thread.start()
        return job

    def _running_locked(self, resolved: Path) -> Optional[ScanJob]:
        for job in self._jobs.values():
            if job.root_path == resolved and not job.finished and not job.cancel_token.cancelled:
                return job
        return None

    def get(self, job_id: str) -> Optional[ScanJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def cancel(self, job_id: str) -> Optional[ScanJob]:
        job = self.get(job_id)
        if job is not None:
            job.cancel()
        return job

    def cancel_all(self) -> None:
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            job.cancel()

    def _prune_locked(self) -> None:
        finished = sorted(
            (job for job in self._jobs.values() if job.finished),
            key=lambda job: job.created_at,
        )
        for job in finished[: max(0, len(finished) - self._max_finished)]:
            del self._jobs[job.id]


manager = ScanJobManager()
