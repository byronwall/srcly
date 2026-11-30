"""
The capabilities map of a repo (``docs/capabilities/*.yaml``) for the snapshot view: every
capability with its promise, resolved files and tests, allocated LOC and diagnostics. The same
result as ``srcly capabilities check --no-base --format json``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException

from app.services.capabilities import anchors, lenses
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
        result = check(root, None)
    except SystemExit as exc:  # not a Git repository root, or Git failed
        return {"status": "unavailable", "reason": str(exc.code), "ok": False, "nodes": [], "diagnostics": []}
    _add_test_outlines(root, result)
    return result


def _add_test_outlines(root: Path, result: Dict[str, Any]) -> None:
    """Each linked TS/JS test file's suites and cases, so the view can say what is tested. Read once per file."""
    seen: Dict[str, Any] = {}
    for node in result.get("nodes", []):
        for ref in node.get("refs", []):
            path = ref["path"]
            if ref["role"] != "tests" or not ref.get("exists") or path.endswith(".py"):
                continue
            if path not in seen:
                try:
                    seen[path] = anchors.test_outline((root / path).read_text(encoding="utf-8"), path)
                except (OSError, UnicodeDecodeError):
                    seen[path] = None
            if seen[path] is not None:
                ref["outline"] = seen[path]


@router.get("/changed")
def get_changed(path: str, base: str = "pr", head: Optional[str] = None) -> Dict[str, Any]:
    """Lines changed per file since `base` (`pr`: merge base with the default branch, `week`, or a ref), for the Changed since lens."""
    root = Path(path)
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Path not found")
    return lenses.changed_files(root, base, head)
