"""
Scan jobs with live progress over Server-Sent Events.

    POST   /api/scans               start (or join) a scan    -> snapshot
    GET    /api/scans/{id}          current snapshot (polling fallback)
    GET    /api/scans/{id}/events   SSE stream of snapshots
    GET    /api/scans/{id}/result   analysis tree once complete (``?activity_window=30d|90d|1y|all``)
    GET    /api/scans/{id}/findings lint/type-check status; the result has counts once it isn't running
    DELETE /api/scans/{id}          cancel                    -> snapshot

SSE rather than WebSockets: progress only flows server -> client, cancel is
a plain HTTP call, and EventSource gives reconnects for free. Each stream
sends the full snapshot (not deltas), so a reconnecting client is always
consistent without replay. Snapshots are checked every ``STREAM_TICK_SECONDS``
and sent when the job's version changed (which throttles bursts), or every
``REFRESH_SECONDS`` regardless so elapsed and in-flight timers keep moving
while a slow file holds things up. The refresh doubles as a keep-alive.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.models import Node
from app.routers import analysis as analysis_router
from app.services import dataflow_checks, scan_jobs
from app.services.dataflow import facts as dataflow_facts
from app.services.scan_jobs import TERMINAL_PHASES, ScanJob

router = APIRouter(prefix="/api/scans", tags=["scans"])

STREAM_TICK_SECONDS = 0.1
REFRESH_SECONDS = 1.0
CLIENT_RETRY_MS = 2000


class StartScanRequest(BaseModel):
    path: Optional[str] = None
    # Skip the analysis cache and rescan even if nothing changed.
    force: bool = False


def _job_or_404(job_id: str) -> ScanJob:
    job = scan_jobs.manager.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Scan not found")
    return job


def _sse(event: str, data: dict, event_id: Optional[int] = None) -> str:
    lines = [f"event: {event}"]
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"data: {json.dumps(data, separators=(',', ':'))}")
    return "\n".join(lines) + "\n\n"


@router.post("", status_code=202)
def start_scan(req: StartScanRequest) -> dict:
    target = Path(req.path) if req.path else analysis_router.ROOT_PATH
    if not target.exists():
        raise HTTPException(status_code=404, detail=f"Path not found: {target}")
    return scan_jobs.manager.start(target, force=req.force).snapshot()


@router.get("/{job_id}")
def get_scan(job_id: str) -> dict:
    return _job_or_404(job_id).snapshot()


@router.delete("/{job_id}")
def cancel_scan(job_id: str) -> dict:
    job = _job_or_404(job_id)
    job.cancel()
    return job.snapshot()


@router.get("/{job_id}/result", response_model=Node)
def get_scan_result(job_id: str, request: Request, activity_window: Optional[str] = None):
    job = _job_or_404(job_id)
    if job.phase != "complete":
        raise HTTPException(status_code=409, detail=f"Scan is {job.phase}, not complete")
    # Pre-encoded, compact, gzipped bytes: serializing a large tree on the
    # event loop would block every other request (see ScanJob.result_json).
    return analysis_router.result_response(job, request, activity_window)


@router.get("/{job_id}/findings")
def get_scan_findings(job_id: str) -> dict:
    """The scan's lint/type-check status (``FindingsInfo``); poll until it isn't ``running``."""
    return _job_or_404(job_id).findings_result().info()


_SKIPPED: dict[int, tuple[object, list]] = {}
"""The configured checks each finished result's plan left out (over the limit, no binary), by result."""


def _skipped(result) -> list:
    """The checks ``result``'s root has configured but did not run, worked out once per result."""
    from app.services.analysis import find_repo_root
    from app.services.findings import copied_type_casts, typescript

    hit = _SKIPPED.get(id(result))
    if hit is not None and hit[0] is result:
        return hit[1]
    root = Path(result.root)
    stop = find_repo_root(root)
    skipped = typescript.unscheduled(root, stop) + copied_type_casts.unscheduled(root, stop)
    if len(_SKIPPED) > 16:
        _SKIPPED.clear()
    _SKIPPED[id(result)] = (result, skipped)
    return skipped


@router.get("/{job_id}/findings/rows")
def get_findings_rows(job_id: str, at: str = "") -> dict:
    """
    Every finding of this scan's own checks, ranked as ``srcly findings`` ranks them, in folder ``at``
    (relative to the scan root; empty is the whole scan): the Findings view's rows, rules and checks.
    """
    from app.services.findings import surface

    job = _job_or_404(job_id)
    view = _projection(job)
    return surface.payload(view, _skipped(view.result) if view.result.status == "ok" else [], at.strip("/"))


@router.get("/{job_id}/findings/counts")
def get_findings_counts(job_id: str, rule: str = "", stakes: str = "") -> dict:
    """
    How many findings of ``rule`` (and ``stakes``) each file and folder holds, relative to the scan root, each
    finding once per folder: the Explorer's column for a pick in the Findings view, from the scan's findings
    projection. Null while the checks run or when they did not. ``na``: where nothing measured ``rule`` (N/A,
    with why), never 0. ``partial``: counted, but the rule was checked in part.
    """
    view = _projection(_job_or_404(job_id))
    if view.result.status != "ok":
        return {"status": view.result.status, "counts": None, "na": {}, "partial": {}}
    cells = view.cells(rule, stakes)
    return {"status": "ok", "counts": cells["counts"], "na": cells["na"], "partial": cells["partial"]}


def _projection(job: ScanJob):
    """
    The scan's findings projection, read as still running until the scan has a tree: the views count only the
    tree's files.
    """
    from app.services.findings.model import FindingsResult
    from app.services.findings.projection import Projection

    if job.phase != "complete":
        if job.phase in TERMINAL_PHASES:
            result = FindingsResult(root=str(job.root_path), status="na", reason=f"The scan did not finish ({job.phase})")
        else:
            result = FindingsResult(root=str(job.root_path), status="running")
        return Projection(job.root_path, result)
    return job.findings_projection(job.findings_result(), dataflow_facts.snapshot(job.root_path, job.fingerprint))


class ChecksRequest(BaseModel):
    kind: str


@router.get("/{job_id}/checks")
def get_checks(job_id: str) -> dict:
    """The data-flow check last started for the scan's root, or ``{"status": "idle"}``."""
    check = dataflow_checks.latest(_job_or_404(job_id).root_path)
    return check.snapshot() if check else {"status": "idle"}


@router.post("/{job_id}/checks", status_code=202)
def start_checks(job_id: str, req: ChecksRequest) -> dict:
    """Run a data-flow check for the scan's own files: ``facts`` (file facts and implicit state, seconds) or ``render`` (minutes on a big project)."""
    job = _job_or_404(job_id)
    if req.kind not in dataflow_checks.KINDS:
        raise HTTPException(status_code=422, detail=f"Unknown check: {req.kind}")
    if job.phase != "complete":
        raise HTTPException(status_code=409, detail=f"Scan is {job.phase}, not complete")
    try:
        return dataflow_checks.start(job.root_path, job.fingerprint, req.kind).snapshot()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/{job_id}/checks")
def cancel_checks(job_id: str) -> dict:
    check = dataflow_checks.cancel(_job_or_404(job_id).root_path)
    return check.snapshot() if check else {"status": "idle"}


@router.get("/{job_id}/events")
async def stream_scan(job_id: str, request: Request) -> StreamingResponse:
    job = _job_or_404(job_id)

    async def events():
        yield f"retry: {CLIENT_RETRY_MS}\n\n"
        sent_version = -1
        last_write = time.monotonic()
        while True:
            snapshot = job.snapshot()
            stale = time.monotonic() - last_write >= REFRESH_SECONDS
            if snapshot["version"] != sent_version or stale:
                sent_version = snapshot["version"]
                last_write = time.monotonic()
                if snapshot["phase"] in TERMINAL_PHASES:
                    yield _sse(snapshot["phase"], snapshot, sent_version)
                    return
                yield _sse("progress", snapshot, sent_version)

            if await request.is_disconnected():
                return
            await asyncio.sleep(STREAM_TICK_SECONDS)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # Disable proxy buffering (nginx and friends) so events flush immediately.
            "X-Accel-Buffering": "no",
        },
    )
