"""
The run's reaper: a small process that cleans up after a ``srcly mutate`` that was killed (#800).

No process can catch SIGKILL, so srcly cannot clean up after it itself. The reaper runs beside srcly, in its own
session, reading lines on its stdin, a pipe from srcly: ``+<pgid>`` when srcly starts a test process group,
``-<pgid>`` when srcly has killed it, ``done`` when the run ended through its own end. At end of file without
``done`` (srcly died) it kills every group still listed, with their descendants, and removes the run's scratch
folder. Standard library only, and run by path, so it starts in about 30 ms.

``tree`` is here so ``runners`` and the reaper kill the same set of processes.
"""

from __future__ import annotations

import collections
import os
import shutil
import signal
import subprocess
import sys
import time


def tree(pgid: int) -> set[int]:
    """
    The processes in process group ``pgid`` and all their descendants, in any group or session: a test's helper
    that called ``setsid`` is still its child (#719). Read before the kill, since a killed parent's children move
    to init. A helper that forked away from its parent before the kill (a daemon) is not found.
    """
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "pgid="], capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    kids: dict[int, list[int]] = collections.defaultdict(list)
    found: set[int] = set()
    for line in out.splitlines():
        try:
            pid, ppid, group = map(int, line.split())
        except ValueError:
            continue
        kids[ppid].append(pid)
        if group == pgid:
            found.add(pid)
    todo = list(found)
    while todo:
        for kid in kids[todo.pop()]:
            if kid not in found:
                found.add(kid)
                todo.append(kid)
    return found - {os.getpid()}


def _signal(groups: set[int], pids: set[int], sig: int) -> None:
    for g in groups:
        try:
            os.killpg(g, sig)
        except (ProcessLookupError, PermissionError):
            pass
    for pid in pids:
        try:
            os.kill(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass


def main() -> None:
    scratch = sys.argv[1]
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # a Ctrl+C is srcly's to handle; it says done
    groups: set[int] = set()
    for line in sys.stdin:
        line = line.strip()
        if line == "done":
            return
        if line[:1] in "+-" and line[1:].isdigit():
            (groups.add if line[0] == "+" else groups.discard)(int(line[1:]))
    # srcly is gone without saying done.
    pids = set().union(*(tree(g) for g in groups)) if groups else set()
    _signal(groups, pids, signal.SIGTERM)
    time.sleep(2 if groups else 0)
    _signal(groups, pids, signal.SIGKILL)
    shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
