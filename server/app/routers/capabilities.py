"""
The capabilities map of a repo (``docs/capabilities/*.yaml``) for the snapshot view: every
capability with its promise, resolved files and tests, allocated LOC and diagnostics. The same
result as ``srcly capabilities check --no-base --format json``.
"""

from __future__ import annotations

import copy
from pathlib import Path
import subprocess
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services import srcly_config
from app.services.capabilities import anchors, lenses, summaries
from app.services.capabilities.check import _index_paths, check, disk_paths
from app.services.capabilities.model import AREA_DIR, is_area_file

router = APIRouter(prefix="/api/capabilities", tags=["capabilities"])


@router.get("")
def get_capabilities(path: str) -> Dict[str, Any]:
    """`status` is `checked`, `no-map` (the repo has no area files: show normal Srcly), or `unavailable` with a `reason`."""
    root = Path(path)
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Path not found")
    key = _tree_key(root)
    if key is not None and _cache.get(str(root), (None,))[0] == key:
        # The map is reused; summary freshness is not: it depends on bytes and a store Git does not see.
        # Each response gets its own copy, so a slower request never rewrites a newer one's answer.
        out = copy.deepcopy(_cache[str(root)][1])
        summaries.annotate(root, out)
        return out
    try:
        # A snapshot reads one tree, so the rules that compare with a base do not apply.
        result = check(root, None)
    except SystemExit as exc:  # not a Git repository root, or Git failed
        return {"status": "unavailable", "reason": str(exc.code), "ok": False, "nodes": [], "diagnostics": []}
    _add_test_outlines(root, result)
    if key is not None:
        _cache[str(root)] = (key, result)
    return result


@router.get("/present")
def get_present(path: str) -> Dict[str, bool]:
    """Whether the repo has an area file at all, with no scan read: the view asks before it waits for the whole map."""
    folder = Path(path) / AREA_DIR
    return {"map": folder.is_dir() and any(is_area_file(f"{AREA_DIR}/{p.name}") for p in folder.iterdir())}


# The last result per repo, reused while the tree is the same: about 0.9 s on Visual Notes, and the
# view asks again on every visit and rescan. One entry per root; a changed tree replaces it.
_cache: Dict[str, Tuple[Tuple[str, ...], Dict[str, Any]]] = {}


def _tree_key(root: Path) -> Optional[Tuple[str, ...]]:
    """
    HEAD, plus every changed or untracked path with its size and mtime, so any edit misses the cache.
    Each checked-out submodule adds its own key, whatever the parent's status shows (a status
    `ignore` setting, a submodule checked out or removed), so an edit inside one misses too.
    """
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip()
        status = subprocess.run(
            ["git", "-C", str(root), "--no-optional-locks", "status", "--porcelain", "-z", "--untracked-files=all", "--ignore-submodules=all"],
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout
        tracked, links = _index_paths(root)
    except (OSError, subprocess.SubprocessError):
        return None
    if not head:
        return None
    # srcly.toml changes classes and layers even when Git ignores it or it is committed unchanged in status.
    parts = [head, repr(srcly_config.fingerprint(root))]
    # Git status can stay clean after a case-only rename. The map requires exact spelling.
    disk = disk_paths(root, tracked)
    parts.append(repr(sorted(p for p in tracked if disk.get(p) != p)))
    for sub in sorted(links):
        parts.extend(f"{sub}/{part}" for part in _tree_key(root / sub) or ("?",))
    for entry in filter(None, status.split("\0")):
        path = entry[3:]
        try:
            st = (root / path).stat()
            parts.append(f"{entry}:{st.st_size}:{st.st_mtime_ns}")
        except OSError:
            parts.append(entry)
    return tuple(parts)


def _add_test_outlines(root: Path, result: Dict[str, Any]) -> None:
    """Each linked TS/JS test file's suites and cases, so the view can say what is tested. Read once per file."""
    seen: Dict[str, Any] = {}
    for node in result.get("nodes", []):
        for ref in node.get("refs", []):
            path = ref["path"]
            if ref["role"] != "tests" or not ref.get("exists") or path.endswith(".py"):
                continue
            if path not in seen:
                data = summaries.read_bytes(root, path)  # a link out of the repository is not read
                try:
                    seen[path] = None if data is None else anchors.test_outline(data.decode("utf-8"), path)
                except UnicodeDecodeError:
                    seen[path] = None
            if seen[path] is not None:
                ref["outline"] = seen[path]


@router.get("/changed")
def get_changed(path: str, base: str = "pr", head: Optional[str] = None) -> Dict[str, Any]:
    """Lines changed per file since `base` (`pr`: merge base with the default branch, `commit`: the last commit, `week`, or a ref), for the Changed since lens."""
    root = Path(path)
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Path not found")
    return lenses.changed_files(root, base, head)


@router.get("/history")
def get_history(path: str, days: int = 90) -> Dict[str, Any]:
    """Lines changed per file and per author over the last `days` (non-merge commits, mailmap applied), for the
    Changes window (30 or 90 days) and the Ownership lens. The view caches it per root and window."""
    root = Path(path)
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Path not found")
    return lenses.history(root, days)


@router.get("/edges")
def get_edges(path: str) -> Dict[str, Any]:
    """Capability edges derived from the import graph (`from` imports `to`), for Uses / Used by and Blast radius.

    The graph takes seconds on a big repo the first time; it is cached by file signature after that.
    """
    result = get_capabilities(path)
    if result.get("status") != "checked":
        return {"status": "unavailable", "lens": "edges", "reason": result.get("reason") or "the repo has no capabilities map"}
    return lenses.capability_edges(Path(path).resolve(), result["nodes"])


@router.get("/together")
def get_together(path: str) -> Dict[str, Any]:
    """Recent first-parent commits as the capabilities each touched (mass commits dropped), for Changes with…."""
    result = get_capabilities(path)
    if result.get("status") != "checked":
        return {"status": "unavailable", "lens": "together", "reason": result.get("reason") or "the repo has no capabilities map"}
    return lenses.co_changes(Path(path).resolve(), result["nodes"], [u["path"] for u in result.get("unclaimed") or []])


@router.get("/declarations")
def get_declarations(path: str, file: str) -> Dict[str, Any]:
    """A code file's declarations that an `only:` can name, each with the capabilities that claim it, for the inspector."""
    from app.services.capabilities import authoring

    root = Path(path)
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Path not found")
    try:
        return authoring.file_declarations(root, file)
    except SystemExit as exc:
        raise HTTPException(status_code=400, detail=str(exc.code))


class ClaimNames(BaseModel):
    path: str
    id: str
    file: str
    names: List[str]


@router.post("/claim")
def post_claim(body: ClaimNames) -> Dict[str, Any]:
    """Assign declarations of a file to a capability: writes them into its `only:` list in the area file."""
    from app.services.capabilities import authoring

    root = Path(body.path)
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Path not found")
    if not body.names:
        raise HTTPException(status_code=400, detail="name at least one declaration")
    try:
        return {"ok": True, "message": authoring.claim_names(root, body.id, body.file, body.names)}
    except SystemExit as exc:
        raise HTTPException(status_code=400, detail=str(exc.code))
