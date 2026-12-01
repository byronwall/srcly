"""
A warning when a command writes its output into a Git worktree that does not ignore it.

Agents follow the documented commands (`--out .srcly`, `--out tmp/...`) literally. In a repo
that ignores neither folder, the output shows up as untracked files that are easy to commit.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def warn_if_not_ignored(path: Path, *, is_dir: bool = False) -> None:
    """Print a warning to stderr when ``path`` is inside a Git worktree and Git does not ignore it."""
    path = path.resolve()
    # Git answers for a path that does not exist yet, but a folder pattern (`tmp/`) only
    # matches a missing folder through a path inside it.
    probe = path / "srcly-output" if is_dir else path
    cwd = next((p for p in probe.parents if p.is_dir()), None)
    if cwd is None:
        return
    try:
        proc = subprocess.run(["git", "-C", str(cwd), "check-ignore", "-q", str(probe)], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return
    if proc.returncode != 1:  # 0: ignored; 128: not in a Git worktree, or Git failed
        return
    top = path if is_dir else path.parent
    print(
        f"Warning: {path} is inside a Git worktree and not ignored, so the output shows up as untracked files. "
        f"Add `{top.name}/` to .gitignore, or pass --out to a folder outside the repo.",
        file=sys.stderr,
    )
