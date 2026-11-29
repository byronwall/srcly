"""
The capabilities map of a repo (``docs/capabilities/*.yaml``) for the snapshot view: every
capability with its promise, resolved files and tests, allocated LOC and diagnostics. The same
result as ``srcly capabilities check --no-base --format json``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, HTTPException

from app.services.capabilities.check import check

router = APIRouter(prefix="/api/capabilities", tags=["capabilities"])


@router.get("")
def get_capabilities(path: str) -> Dict[str, Any]:
    """`status` is `checked`, `no-map` (the repo has no area files: show normal Srcly), or `unavailable` with a `reason`."""
    root = Path(path)
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Path not found")
    try:
        # A snapshot reads one tree, so the rules that compare with a base do not apply.
        return check(root, None)
    except SystemExit as exc:  # not a Git repository root, or Git failed
        return {"status": "unavailable", "reason": str(exc.code), "ok": False, "nodes": [], "diagnostics": []}
