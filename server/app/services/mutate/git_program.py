"""The git that ``srcly mutate`` runs. A run starts it about a dozen times, so what a start costs counts."""

from __future__ import annotations

import functools
import os
import shutil
import subprocess
import sys

LAUNCHER = "/usr/bin/git"
CHOSEN = "/var/db/xcode_select_link"  # the developer tools' folder, as `xcode-select` keeps it
XCODE, TOOLS = "/Applications/Xcode.app", "/Library/Developer/CommandLineTools"  # the folders it takes with none chosen


@functools.cache
def git() -> str:
    """
    ``git``, as ``PATH`` finds it. On macOS ``/usr/bin/git`` is a launcher that looks up the developer tools' git each
    time it starts, which takes 20 ms, or half a second on a busy machine, where git itself takes 5. srcly looks where
    the launcher looks, and asks it once when git is not there.
    """
    if sys.platform != "darwin" or shutil.which("git") != LAUNCHER or "GIT_EXEC_PATH" in os.environ:
        return "git"
    tools = os.environ.get("DEVELOPER_DIR")
    if not tools:
        try:
            tools = os.readlink(CHOSEN)
        except OSError:
            tools = None if os.path.exists(XCODE) else TOOLS
    if tools and os.access(real := os.path.join(tools, "usr", "bin", "git"), os.X_OK):
        return real
    try:
        folder = subprocess.run([LAUNCHER, "--exec-path"], capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, OSError):
        return "git"
    real = os.path.join(folder, "git")
    return real if folder and os.access(real, os.X_OK) else "git"
