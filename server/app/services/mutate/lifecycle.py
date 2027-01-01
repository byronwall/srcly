"""
The life of one ``srcly mutate`` run: its named states, the things it owns, and the one end every exit goes through.

A run moves ``plan → copy → baseline → mutate → report``; ``mutate → baseline`` starts the next test list (a caller
hop restarts the runner and its baseline), and ``plan → report`` and ``baseline → report`` are the N/A and list-only
paths. Whatever ends the run (a return, ``SystemExit``, Ctrl+C, SIGTERM or a traceback) leaves through
``Lifecycle.__exit__``: it closes what the run owns, newest first, runs the integrity check, writes the receipt with an
``end`` field that names the reason and the state it ended in, and saves a ``--replay`` record for every planned mutant.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import stat
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from app.services.mutate import caller, runners
from app.services.mutate import reaper as reaper_file

STATES = ("plan", "copy", "baseline", "mutate", "report")
NEXT: dict[str, set[str]] = {
    "plan": {"copy", "report"},
    "copy": {"baseline"},
    "baseline": {"mutate", "report"},
    "mutate": {"baseline", "report"},
    "report": set(),
}
SIGTERM_EXIT = 128 + signal.SIGTERM


class Lifecycle:
    def __init__(self, result: dict, receipt: str | None):
        self.result, self.receipt = result, receipt
        self.state = "plan"
        self.reached = "plan"  # the last state that did work: the receipt names it, not report
        self.started = time.time()
        self.owned: list[tuple[str, Callable[[], None]]] = []
        self.guard = None  # the run's Integrity: checked once everything it owns is closed
        self.planned: Callable[[], list[dict]] | None = None  # the --replay records of every planned mutant
        self._old: dict = {}

    def to(self, state: str) -> None:
        if state not in NEXT[self.state]:
            raise RuntimeError(f"srcly mutate: a run cannot go from {self.state} to {state}")
        self.state = state
        if state != "report":
            self.reached = state

    def own(self, name: str, close: Callable[[], None]) -> None:
        """Something the run made, closed when it ends, newest first."""
        self.owned.append((name, close))

    def scratch(self) -> Path:
        """
        The run's scratch folder (its copy, reports, cold copies), removed when the run ends. Its ``owner`` file names
        this process, and the reaper removes it, and kills the tests, if srcly is killed (#800).
        """
        sweep()
        # The real path: a runner that keys modules by real path (Vite) must see the file srcly writes.
        path = Path(tempfile.mkdtemp(prefix="srcly-mutate-")).resolve()
        (path / OWNER).write_text(str(os.getpid()))
        reaper = _start_reaper(path)
        if reaper is not None:
            def track(pgid: int, alive: bool) -> None:
                try:
                    reaper.stdin.write(f"{'+' if alive else '-'}{pgid}\n")
                    reaper.stdin.flush()
                except (OSError, ValueError):
                    pass  # the reaper is gone: the start-up sweep still removes the folder

            def done() -> None:
                runners.on_group = None
                try:
                    reaper.stdin.write("done\n")
                    reaper.stdin.close()
                except (OSError, ValueError):
                    pass
                try:
                    reaper.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    reaper.kill()

            runners.on_group = track
            self.own("reaper", done)  # closed last: the folder and the tests go first
        runners.scratch, runners.temp, runners.floor = path, temp_root(path), disk_floor(path)

        def remove() -> None:
            runners.scratch = runners.temp = None
            runners.floor, runners.until = 0, None
            reaper_file.kill_strays(str(path), os.getpid())  # before the folder goes: it is how they are known
            reaper_file.remove(str(path))

        self.own("scratch", remove)
        return path

    def close(self) -> None:
        while self.owned:
            _, close = self.owned.pop()
            try:
                close()
            except Exception:  # noqa: BLE001 - one failed close must not keep the others from running
                pass

    def __enter__(self) -> Lifecycle:
        def handler(signum, frame):
            # The first Ctrl+C or SIGTERM ends the run; the end ignores the ones after it (an impatient second Ctrl+C), so
            # it always kills the tests, removes the copy and writes the receipt, which takes seconds at most.
            _ignore()
            if signum == signal.SIGINT:
                raise KeyboardInterrupt
            raise SystemExit(128 + signum)

        self._old = {s: signal.signal(s, handler) for s in (signal.SIGINT, signal.SIGTERM)}
        return self

    def __exit__(self, kind, exc, tb) -> bool:
        _ignore()
        try:
            return self._end(exc)
        finally:
            for s, old in self._old.items():
                signal.signal(s, old)

    def _end(self, exc: BaseException | None) -> bool:
        given = exc
        try:
            self.close()  # the test processes first: the integrity check reads the checkout once they are gone
            if self.guard is not None:
                self.guard.check()
        except SystemExit as e:
            exc = e  # the damage report replaces the result or the error
        self.result["end"] = end_of(exc, self.result, self.reached)
        self.result["started"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(self.started))
        self.result["total_s"] = round(time.time() - self.started, 2)
        # Only a run that reached the copy has a command and a test list to record: a stop while planning (a typo in
        # --tests) must not replace the record of an earlier run that had them. A --list run never gets that far.
        if self.reached != "plan" and self.planned is not None:
            try:
                caller.save(self.planned())
            except Exception as e:  # noqa: BLE001 - the records must not hide the run's own end
                if exc is None:
                    raise
                print(f"srcly mutate: the --replay records were not saved ({type(e).__name__}: {e})", file=sys.stderr)
        # The receipt is the run's only copy of its results (a sweep can take an hour), so it is written before anything
        # formats the report: a formatter that raises must not lose it.
        if self.receipt:
            try:
                write_atomically(Path(self.receipt), receipt_json(self.result))
            except OSError as e:
                if exc is None:
                    raise
                print(f"srcly mutate: the receipt was not written ({e})", file=sys.stderr)
        if exc is not given:
            raise exc
        return False  # the run's own exception, if any, goes on


def _ignore() -> None:
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, signal.SIG_IGN)


@contextmanager
def terminate_as_exit():
    """SIGTERM unwinds like Ctrl+C, so ``finally`` blocks run (``srcly fix --verify``'s copy)."""
    def handler(signum, frame):
        raise SystemExit(128 + signum)

    old = signal.signal(signal.SIGTERM, handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, old)


SOCKET_ROOM = 45  # the longest temp folder that leaves room for a socket's name: macOS allows 104 bytes in all


def temp_root(scratch: Path) -> Path:
    """
    The folder that holds each test process's own temp folder (``TMPDIR``), in the scratch folder, so it goes with the
    run. On macOS that path is so long that a socket in it (multiprocessing makes one) cannot be bound: the tests then
    get a short link to it in ``/tmp``.
    """
    root = scratch / "t"
    root.mkdir()
    if len(str(root)) <= SOCKET_ROOM or not os.path.isdir("/tmp"):
        return root
    link = Path("/tmp", f"srcly-{secrets.token_hex(4)}")
    (scratch / reaper_file.LINK).write_text(str(link))
    try:
        link.symlink_to(root)
    except OSError:
        return root
    return link


def disk_floor(scratch: Path) -> int:
    """
    The free bytes under which a run stops: 1 GB, or ``SRCLY_MUTATE_MIN_FREE_MB`` (0 for no floor), and never more than
    half of what is free as the run starts, so a small disk can still run.
    """
    try:
        floor = int(os.environ.get("SRCLY_MUTATE_MIN_FREE_MB", "1024")) * 1_000_000
    except ValueError:
        raise SystemExit("srcly mutate: SRCLY_MUTATE_MIN_FREE_MB is not a whole number of megabytes") from None
    return min(floor, shutil.disk_usage(scratch).free // 2)


OWNER = "owner"  # the scratch folder's file that names the srcly process that made it


def _start_reaper(scratch: Path) -> subprocess.Popen | None:
    try:
        return subprocess.Popen([sys.executable, str(Path(reaper_file.__file__)), str(scratch)], stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    except OSError:
        return None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def sweep() -> None:
    """
    Remove each scratch folder whose srcly is gone: a run killed with its reaper (a whole process group killed, a
    reboot without a temp clean). A folder with no ``owner`` file is left alone: an older srcly may still use it. So
    are a link and another user's folder: in a shared temp folder, anyone can make one with this name.
    """
    for folder in Path(tempfile.gettempdir()).glob("srcly-mutate-*"):
        try:
            st = folder.lstat()
            if not stat.S_ISDIR(st.st_mode) or hasattr(os, "getuid") and st.st_uid != os.getuid():
                continue
            pid = int((folder / OWNER).read_text())
        except (OSError, ValueError):
            continue
        if not _alive(pid):
            reaper_file.kill_strays(str(folder.resolve()), pid)
            reaper_file.remove(str(folder))


def end_of(exc: BaseException | None, result: dict, state: str) -> dict:
    """Why the run ended, and the state it was in: ``finished``, ``na``, ``planned``, ``budget``, ``disk``, ``stopped``, ``interrupted``, ``error``."""
    if exc is None and "unfinished" in result:
        return {"reason": result["unfinished"]["reason"], "state": state, "why": result["unfinished"]["why"]}
    if exc is None:
        reason = "planned" if result.get("_list") else "na" if "na" in result else "finished"
        return {"reason": reason, "state": state}
    if isinstance(exc, KeyboardInterrupt) or (isinstance(exc, SystemExit) and exc.code == SIGTERM_EXIT):
        return {"reason": "interrupted", "state": state}
    if isinstance(exc, SystemExit):
        return {"reason": "stopped", "state": state, "why": str(exc.code)}
    return {"reason": "error", "state": state, "why": f"{type(exc).__name__}: {exc}"}


def receipt_json(result: dict) -> str:
    return json.dumps({k: v for k, v in result.items() if not k.startswith("_")}, indent=1)


def write_atomically(path: Path, text: str) -> Path:
    """Write ``text`` to ``path`` so a reader (or a crash) sees the old file or the whole new one, never half."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path
