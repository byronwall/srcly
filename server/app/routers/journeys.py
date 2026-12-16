"""
User flow maps ("journeys") of the scanned repo: the list in ``docs/journeys/*.yaml``, one map with its
freshness, stamping a map as reviewed, and the screenshots a map names. See ``app/services/journeys.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.services import journeys

router = APIRouter(prefix="/api/journeys", tags=["journeys"])


def _root(path: str) -> Path:
    root = Path(path)
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Path not found")
    return root


@router.get("")
def list_journeys(path: str) -> Dict[str, Any]:
    """Every map: ``docs/journeys/*.yaml``, then any map-shaped YAML under ``docs/``; empty when there are none."""
    return {"folder": journeys.MAP_DIR, "maps": journeys.list_maps(_root(path))}


@router.get("/version")
def map_version(path: str, file: str) -> Dict[str, str]:
    """A token that changes when the map, its lock or a linked file changes; an open view polls it to reload."""
    try:
        return {"version": journeys.version(_root(path), file)}
    except journeys.MapError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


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
