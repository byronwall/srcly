"""
User flow maps ("journeys") of the scanned repo: the list in ``docs/journeys/*.yaml``, one map with its
freshness, stamping a map as reviewed, and the screenshots a map names. See ``app/services/journeys.py``.
"""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse

from app.services import journeys

router = APIRouter(prefix="/api/journeys", tags=["journeys"])

# How often an open stream reads the map's version: modification times only.
EVENTS_TICK_SECONDS = 2.0
RETRY_MS = 2000
# Set by the shutdown signal handler: without it Ctrl+C waits out the grace period for every open stream.
stopping = threading.Event()


def _root(path: str) -> Path:
    root = Path(path)
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Path not found")
    return root


@router.get("")
def list_journeys(path: str) -> Dict[str, Any]:
    """Every map: ``docs/journeys/*.yaml``, then any map-shaped YAML under ``docs/``; empty when there are none."""
    return {"folder": journeys.MAP_DIR, "maps": journeys.list_maps(_root(path))}


async def version_events(root: Path, file: str, sent: str, request: Request, tick: float = EVENTS_TICK_SECONDS) -> AsyncIterator[str]:
    """``sent`` at once, then each new version of the map, with a comment on every tick it has not moved."""
    yield f"retry: {RETRY_MS}\n\ndata: {sent}\n\n"
    while True:
        due = time.monotonic() + tick
        while time.monotonic() < due:
            if stopping.is_set() or await request.is_disconnected():
                return
            await asyncio.sleep(min(0.25, tick))
        try:
            now = await asyncio.to_thread(journeys.version, root, file)
        except (journeys.MapError, OSError):
            now = sent  # a map being replaced may be gone for a moment
        yield f"data: {now}\n\n" if now != sent else ": keep-alive\n\n"
        sent = now


@router.get("/events")
async def map_events(path: str, file: str, request: Request) -> StreamingResponse:
    """
    A stream of the map's version: a token that changes when the map, its lock or a linked file changes. An open
    view reloads the map (which carries its own ``version``) when the two differ.
    """
    root = _root(path)
    try:
        first = await asyncio.to_thread(journeys.version, root, file)
    except journeys.MapError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return StreamingResponse(
        version_events(root, file, first, request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/files")
def journey_files(path: str) -> Dict[str, Any]:
    """Each file a map links → the maps and surfaces that name it (the code viewer's "In journeys")."""
    return {"files": journeys.file_index(_root(path))}


@router.get("/map")
def get_map(path: str, file: str, proposal: Optional[str] = None) -> Dict[str, Any]:
    """
    One map by repo-relative path: any ``.yaml`` in the repo, so a throwaway map opens too. ``proposal`` picks the
    selection: ``today``, a proposal's id, or ``all`` (the default when the map has proposals).
    """
    try:
        return journeys.load(_root(path), file, proposal=proposal)
    except journeys.MapError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/stamp")
def stamp_map(path: str, file: str, reason: Optional[str] = None) -> Dict[str, Any]:
    """
    Write ``<map>.lock.json``: every linked file's hash and the commit, as reviewed now. Replies with the map.
    409 when linked files changed and the map did not, unless ``reason`` says why the map still holds.
    """
    try:
        return journeys.stamp(_root(path), file, reason=reason)
    except journeys.StampRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except journeys.MapError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/asset")
def get_asset(path: str, file: str, src: str) -> FileResponse:
    """A screenshot the map names, relative to the map's folder."""
    found = journeys.asset(_root(path), file, src)
    if found is None:
        raise HTTPException(status_code=404, detail="Not an image in this repo")
    return FileResponse(found, media_type=journeys.IMAGE_TYPES[found.suffix.lower()])
