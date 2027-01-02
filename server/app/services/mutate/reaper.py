"""
The run's reaper: a small process that cleans up after a ``srcly mutate`` that was killed (#800).

No process can catch SIGKILL, so srcly cannot clean up after it itself. The reaper runs beside srcly, in its own
session, reading lines on its stdin, a pipe from srcly: ``+<pgid>`` when srcly starts a test process group,
``-<pgid>`` when srcly has killed it, ``done`` when the run ended through its own end. At end of file without
``done`` (srcly died) it kills every group still listed, with their descendants, and removes the run's scratch
folder. Standard library only, and run by path, so it starts in about 30 ms.

What may be signalled is decided here, so ``runners`` and the reaper follow the same rules:

- ``tree``: a running test's process group and every descendant of it.
- ``left_group``: the group of a test process that has ended, while it still holds processes.
- ``strays``: what left that group and lost its parent, found by its working folder in the run's scratch folder.
"""

from __future__ import annotations

import collections
import ctypes
import os
import shutil
import signal
import subprocess
import sys
import threading
import time


def tree(pgid: int) -> set[int]:
    """
    The processes in process group ``pgid`` and all their descendants, in any group or session: a test's helper
    that called ``setsid`` is still its child (#719). Read before the kill, since a killed parent's children move
    to init. A helper that forked away from its parent before the kill (a daemon) is left to ``strays``.
    """
    rows = _table()
    members = {pid for pid, _, group in rows if group == pgid}
    return (members | _below(members, rows)) - {os.getpid()}


def _table() -> list[tuple[int, int, int]]:
    """``(pid, parent id, group id)`` of every process."""
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "pgid="], capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = []
    for line in out.splitlines():
        try:
            pid, ppid, group = map(int, line.split())
        except ValueError:
            continue
        rows.append((pid, ppid, group))
    return rows


def _below(pids: set[int], rows: list[tuple[int, int, int]] | None = None) -> set[int]:
    """Every descendant of ``pids``."""
    kids: dict[int, list[int]] = collections.defaultdict(list)
    for pid, ppid, _ in _table() if rows is None else rows:
        kids[ppid].append(pid)
    found: set[int] = set()
    todo = list(pids)
    while todo:
        for kid in kids[todo.pop()]:
            if kid not in found:
                found.add(kid)
                todo.append(kid)
    return found - {os.getpid()}


def left_group(pgid: int) -> set[int] | None:
    """
    What is left of the group of a test process srcly has reaped, with its descendants; None when the group is gone.
    While a group holds a
    process, its id is not given to a new one. So a process with that id now means the group emptied and the id
    was reused: nothing in it is srcly's.
    """
    try:
        os.kill(pgid, 0)
        return None
    except ProcessLookupError:
        pass
    except PermissionError:
        return None
    try:
        os.killpg(pgid, 0)
    except (ProcessLookupError, PermissionError):
        return None
    return tree(pgid)  # empty when `ps` does not run: the group is still signalled


def _procs():
    """``(pid, working folder)`` for each process this user can read."""
    if sys.platform == "darwin":
        # libproc, not `ps` (which has no folder) or `lsof` (about 100 times slower): 2 to 5 ms for 900 processes.
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        size = lib.proc_listallpids(None, 0) + 256
        pids = (ctypes.c_int * size)()
        count = lib.proc_listallpids(pids, ctypes.sizeof(pids))
        info = ctypes.create_string_buffer(2352)  # proc_vnodepathinfo; the folder's path starts at byte 152
        for pid in pids[:count]:
            if lib.proc_pidinfo(pid, 9, ctypes.c_uint64(0), info, len(info)) == len(info):  # PROC_PIDVNODEPATHINFO
                yield pid, os.fsdecode(ctypes.string_at(ctypes.addressof(info) + 152))
    else:
        for name in os.listdir("/proc") if os.path.isdir("/proc") else []:
            if name.isdigit():
                try:
                    yield int(name), os.readlink(f"/proc/{name}/cwd")
                except OSError:
                    pass


def _parent(pid: int) -> tuple[int, bool] | None:
    """``(parent id, has a controlling terminal)``, or None when the process is gone."""
    if sys.platform == "darwin":
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        info = (ctypes.c_uint32 * 34)()  # proc_bsdinfo: word 4 is the parent, word 27 the terminal
        if lib.proc_pidinfo(pid, 3, ctypes.c_uint64(0), info, ctypes.sizeof(info)) != ctypes.sizeof(info):
            return None
        return info[4], info[27] != 0xFFFFFFFF
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            fields = f.read().rsplit(b")", 1)[1].split()
    except OSError:
        return None
    return int(fields[1]), int(fields[4]) != 0


def strays(folder: str, owner: int) -> set[int]:
    """
    Processes a test left behind that no parent id or group leads to any more. srcly made ``folder``, the tests run
    in it, and a child keeps its parent's working folder, so a process counts when all of these hold: it works in
    ``folder``; ``owner`` (the srcly process) is not above it, which leaves the running tests and workers alone; and
    it has no controlling terminal, as none of srcly's tests has one and a shell a person moved there does. Its
    descendants count with it. A helper that changed to a folder outside before its parent died is not found.
    """
    found = set()
    inside = os.path.join(folder, "")
    for pid, cwd in _procs():
        if pid == os.getpid() or not (cwd == folder or cwd.startswith(inside)):
            continue
        above = first = _parent(pid)
        while above and above[0] > 1 and above[0] != owner:
            above = _parent(above[0])
        if first and not first[1] and (above is None or above[0] != owner):
            found.add(pid)
    return found | _below(found) if found else found


def kill_strays(folder: str, owner: int) -> None:
    _signal(set(), strays(folder, owner), signal.SIGKILL)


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


LINK = "temp-link"  # the scratch folder's file that names a link to it, outside it: see ``lifecycle.temp_root``


def remove(folder: str) -> None:
    """A run's scratch folder and its short link go. A link in its place is not one that srcly made: it stays."""
    if os.path.islink(folder):
        return
    try:
        with open(os.path.join(folder, LINK)) as f:
            link = f.read()
        if os.path.islink(link):
            os.unlink(link)
    except OSError:
        pass
    _clear_inside(folder)
    clear(folder)


def _clear_inside(folder: str) -> None:
    """The folders in it (a copy for each parallel cold run) go side by side, in half the time."""
    try:
        inside = [e.path for e in os.scandir(folder) if e.is_dir(follow_symlinks=False)]
    except OSError:
        inside = []
    todo = [threading.Thread(target=shutil.rmtree, args=(p,), kwargs={"ignore_errors": True}) for p in inside]
    for at in range(0, len(todo), 8):
        for th in todo[at : at + 8]:
            th.start()
        for th in todo[at : at + 8]:
            th.join()


def clear(folder: str) -> None:
    """Remove a folder, also one in which a test made folders read-only or closed them. Nothing behind a link changes."""
    shutil.rmtree(folder, ignore_errors=True)
    if os.path.isdir(folder) and not os.path.islink(folder):
        _open(folder)
        for at, folders, _ in os.walk(folder):
            for name in folders:
                _open(os.path.join(at, name))  # before the walk goes into it
        shutil.rmtree(folder, ignore_errors=True)


def _open(folder: str) -> None:
    try:
        if not os.path.islink(folder):
            os.chmod(folder, 0o700)
    except OSError:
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
    kill_strays(scratch, 0)  # srcly is dead: nothing is below it
    remove(scratch)


if __name__ == "__main__":
    main()
