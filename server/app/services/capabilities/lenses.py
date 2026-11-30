"""
Git input for the Capabilities view's "Changed since" lens: the lines changed per file between a
base and a head (the working tree by default). The view turns it into a share of each capability's
allocated code, from the map it already has, so a lens never runs the map check again.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from app.services.compare.git_refs import GitError, default_branch, run_git


def _resolve_base(root: Path, base: str, head: Optional[str]) -> Tuple[str, str]:
    """``(sha, label)`` for a preset or a ref. ``pr``: the merge base with the default branch; ``commit``: the head's parent."""
    tip = head or "HEAD"
    if base == "pr":
        branch = default_branch(root)
        return run_git(root, "merge-base", branch, tip).strip(), branch
    if base == "commit":
        return run_git(root, "rev-parse", "--verify", "--quiet", f"{tip}^{{commit}}^").strip(), "the last commit"
    if base == "week":
        sha = run_git(root, "rev-list", "-1", "--first-parent", "--before=7 days ago", tip).strip()
        if not sha:
            raise GitError("no commit is older than 7 days")
        return sha, "7 days ago"
    try:
        return run_git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").strip(), base
    except GitError:
        raise GitError(f"{base} is not a commit in this repository") from None


def changed_files(root: Path, base: str = "pr", head: Optional[str] = None) -> Dict[str, Any]:
    """``{status: ok, base, head, files: {path: [added, deleted]}}``, or ``unavailable`` with the reason.

    Binary files are left out. Renames count as a delete and an add, so a moved file reads as
    rewritten. Untracked files are not in a working-tree diff.
    """
    try:
        sha, label = _resolve_base(root, base, head)
        if not sha:
            raise GitError(f"{base} is not a commit")
        out = run_git(root, "diff", "--numstat", "--no-renames", sha, *([head] if head else []))
        subject = run_git(root, "log", "-1", "--format=%s", sha).strip()
    except (GitError, subprocess.SubprocessError, OSError) as exc:
        return {"status": "unavailable", "lens": "changed", "reason": str(exc).strip() or f"Git could not compare with {base}"}
    files: Dict[str, list] = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0] != "-":
            files[parts[2]] = [int(parts[0]), int(parts[1])]
    return {
        "status": "ok",
        "lens": "changed",
        "base": {"ref": base, "label": label, "sha": sha, "subject": subject},
        "head": head,
        "files": files,
    }
