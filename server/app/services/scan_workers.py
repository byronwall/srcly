"""
Process pool for per-file analysis with hard timeouts and cooperative cancellation.

Why not ``concurrent.futures.ProcessPoolExecutor``? A stuck tree-sitter parse
cannot be interrupted from the outside, and the executor has no way to kill a
single hung task. Here every worker owns a private pipe, so the parent can
terminate exactly the worker that blew its deadline and start a replacement
while the rest keep going.

Workers come from a fork server that has the analyzers imported (``scan_worker_boot``),
so a worker is ready a few milliseconds after it is asked for: ten workers import the
analyzers once, not ten times, and replacing a hung worker costs next to nothing.
``warm_up`` starts the server early, so it imports while the caller lists files.
The server keeps running, idle, until this process ends. It needs a Unix socket; where
that is refused (Windows, an agent's sandbox) each worker is spawned and imports for itself.

A worker keeps the environment variables of the moment the server started, while
``sys.path`` and the folder come from the parent each time. No analyzer reads a variable.
A setting that can change between scans must go through ``worker_init``.

A worker holds a short queue of files (``queue_depth``), so it never waits on the
parent between two files. It answers them in order: the file it is on is the first
one not answered, which is the one a timeout or a crash is blamed on. The rest of
its queue goes back to the front of the line.

Workers are recycled after ``max_tasks_per_worker`` tasks to bound memory growth
from native parsers.

A killed parent (SIGKILL, ``subprocess.run(timeout=...)``) stops no worker, and a worker stuck on a
file would hold a core for good. So a thread in each worker ends it when the parent is gone. A native
parser can hold the interpreter lock and stop that thread, so the kernel also ends a worker that spends
twice the file timeout in CPU time on one file. CPU time, not wall time: it does not run while the Mac
sleeps, and it cannot pass the limit before the parent's own timeout does.

Signals: a terminal Ctrl+C sends SIGINT to the whole foreground process group.
Workers ignore it so the parent alone decides how to shut down. SIGINT is
blocked in the calling thread while the fork server or a worker is started, so
the child inherits the blocked mask and cannot die mid-bootstrap with a
KeyboardInterrupt traceback; the child installs SIG_IGN and then unblocks.
"""

from __future__ import annotations

import atexit
import multiprocessing
import multiprocessing.util  # noqa: F401 - its exit handler is registered before ours, so ours runs first
import os
import selectors
import signal
import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Optional


class ScanCancelled(Exception):
    """Raised when a scan is cancelled through its ``CancelToken``."""


class CancelToken:
    """Thread-safe cancellation flag shared between a scan and its owner."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise ScanCancelled()


@dataclass
class FileFailure:
    path: str
    reason: str  # "timeout" | "error" | "crash"
    detail: str = ""


@dataclass
class PoolOutcome:
    results: list[tuple[str, Any]] = field(default_factory=list)  # (path, what ``analyze_fn`` returned)
    failures: list[FileFailure] = field(default_factory=list)


# Sent by a worker once its imports are done. Until then the parent assigns it
# no work, so interpreter startup never counts against a file's timeout.
_READY = "__srcly_worker_ready__"

# Called with (completed_count, total_count, path, result, failure_or_None) after each file.
FileDoneCallback = Callable[[int, int, str, Any, Optional[FileFailure]], None]
# Called with (started_index, total_count, path) when a worker starts on a file.
FileStartCallback = Callable[[int, int, str], None]

# The fork server imports this before it forks the first worker.
_PRELOAD = "app.services.scan_worker_boot"


@contextmanager
def _sigint_blocked() -> Iterator[None]:
    if not hasattr(signal, "pthread_sigmask"):
        yield
        return
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def warm_up():
    """
    Start the fork server if it is not running, without waiting for it, so its imports
    overlap the caller's own work. Returns the multiprocessing context to start workers with.
    """
    if "forkserver" in multiprocessing.get_all_start_methods():
        from multiprocessing import forkserver

        ctx = multiprocessing.get_context("forkserver")
        ctx.set_forkserver_preload([_PRELOAD])
        try:
            with _sigint_blocked():
                forkserver.ensure_running()
            return ctx
        except OSError:
            pass  # no Unix socket allowed, as in Codex's sandbox
    return multiprocessing.get_context("spawn")


def _exit_with_parent() -> None:
    multiprocessing.parent_process().join()
    os._exit(1)


def _worker_main(tasks, results, analyze_fn: Optional[Callable[[str], Any]] = None, init: Optional[tuple] = None) -> None:
    """Child-process loop: receive a path, analyze it, send the result back."""
    threading.Thread(target=_exit_with_parent, daemon=True).start()
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if hasattr(signal, "pthread_sigmask"):
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGINT})

    if analyze_fn is None:
        # Imported here so the parent can import this module without pulling in
        # every analyzer, and to avoid a circular import with analysis.py.
        from app.services.analysis import scan_file as analyze_fn
    if init is not None:
        init[0](*init[1])

    try:
        results.send(_READY)
    except (EOFError, OSError):
        return

    while True:
        try:
            task = tasks.recv()
        except (EOFError, OSError):
            return
        if task is None:
            return
        path, limit = task
        if hasattr(signal, "setitimer"):
            signal.setitimer(signal.ITIMER_PROF, 2 * limit)  # SIGPROF ends the process
        try:
            result = analyze_fn(path)
        except BaseException as exc:  # noqa: BLE001 - report anything back
            result = {"error": str(exc), "filename": path}
        try:
            results.send(result)
        except Exception as exc:  # e.g. unpicklable result
            try:
                results.send({"error": f"could not send result: {exc}", "filename": path})
            except Exception:
                return


class _Worker:
    def __init__(self, ctx, analyze_fn: Optional[Callable[[str], Any]] = None, init: Optional[tuple] = None) -> None:
        # Two one-way pipes. A two-way ``Pipe`` is a socket pair, whose small buffer (8 KB on macOS)
        # made the parent spend three times as long reading the workers' results.
        child_tasks, self.tasks = ctx.Pipe(duplex=False)
        self.conn, child_results = ctx.Pipe(duplex=False)
        args = (child_tasks, child_results, analyze_fn, init)
        self.proc = ctx.Process(target=_worker_main, args=args, daemon=True)
        with _sigint_blocked():
            self.proc.start()
        child_tasks.close()
        child_results.close()
        # Paths sent and not answered, oldest first. The worker is on the first one.
        self.queue: deque[str] = deque()
        self.started_at = 0.0
        self.tasks_assigned = 0
        self.ready = False

    def assign(self, path: str, limit: float) -> None:
        self.tasks.send((path, limit))
        self.queue.append(path)
        self.tasks_assigned += 1

    def ask_to_exit(self) -> None:
        try:
            self.tasks.send(None)
        except Exception:
            pass

    def kill(self, *, wait: float = 0.0) -> None:
        """Stop the process: wait up to ``wait`` seconds for it to exit by itself, then terminate it."""
        self.proc.join(timeout=wait)
        if self.proc.is_alive():
            self.proc.terminate()
            self.proc.join(timeout=1.0)
        if self.proc.is_alive():
            self.proc.kill()
            self.proc.join(timeout=1.0)
        for conn in (self.tasks, self.conn):
            try:
                conn.close()
            except Exception:
                pass


def run_file_analyses(
    files: list[str],
    *,
    timeout_seconds: float | Callable[[Any], float],
    max_workers: int,
    cancel: Optional[CancelToken] = None,
    on_file_start: Optional[FileStartCallback] = None,
    on_file_done: Optional[FileDoneCallback] = None,
    max_tasks_per_worker: int = 250,
    poll_interval: float = 0.1,
    analyze_fn: Optional[Callable[[str], Any]] = None,
    queue_depth: int = 2,
    worker_init: Optional[tuple[Callable[..., Any], tuple]] = None,
) -> PoolOutcome:
    """
    Analyze ``files`` in a pool of worker processes, in the order given.

    Raises ``ScanCancelled`` if ``cancel`` fires, and propagates
    ``KeyboardInterrupt``; in both cases every worker is killed before
    returning so no orphan processes outlive the scan.

    ``timeout_seconds`` is one limit for all, or a function that gives each file its own.
    ``analyze_fn`` must be a picklable module-level function; it defaults to
    ``analysis.scan_file`` and exists so tests can inject behavior. Each worker calls
    ``worker_init`` (a function and its arguments) once before its first file.
    """
    outcome = PoolOutcome()
    limit_of = timeout_seconds if callable(timeout_seconds) else lambda _: timeout_seconds
    total = len(files)
    if total == 0:
        return outcome

    ctx = warm_up()
    worker_count = max(1, min(max_workers, total))
    workers: list[_Worker] = []
    selector = selectors.DefaultSelector()
    pending = deque(files)
    started = 0
    completed = 0
    clean_exit = False
    # Consecutive workers that died before reporting ready; past this limit the
    # environment is broken (e.g. an import error) and retrying would spin forever.
    boot_failures = 0
    max_boot_failures = 3 * worker_count

    def add_worker() -> _Worker:
        worker = _Worker(ctx, analyze_fn, worker_init)
        selector.register(worker.conn, selectors.EVENT_READ, (worker, True))
        selector.register(worker.proc.sentinel, selectors.EVENT_READ, (worker, False))
        return worker

    def replace(worker: _Worker) -> None:
        """Kill ``worker`` and put the files it had not started back at the front of the line."""
        selector.unregister(worker.conn)
        selector.unregister(worker.proc.sentinel)
        worker.kill()
        pending.extendleft(reversed(worker.queue))
        workers[workers.index(worker)] = add_worker()

    def start_next(worker: _Worker) -> None:
        """The worker is now on the first file of its queue."""
        nonlocal started
        worker.started_at = time.monotonic()
        started += 1
        if on_file_start is not None:
            on_file_start(started, total, worker.queue[0])

    def complete(path: str, result: Any = None, failure: Optional[FileFailure] = None) -> None:
        nonlocal completed
        completed += 1
        if failure is None and isinstance(result, dict) and "error" in result:
            failure = FileFailure(path, "error", str(result.get("error")))
        if failure is not None:
            outcome.failures.append(failure)
        else:
            outcome.results.append((path, result))
        if on_file_done is not None:
            on_file_done(completed, total, path, result, failure)

    def fail_current(worker: _Worker, reason: str, detail: str) -> None:
        path = worker.queue.popleft()
        complete(path, failure=FileFailure(path, reason, detail))
        replace(worker)

    try:
        for _ in range(worker_count):
            if cancel is not None:
                cancel.raise_if_cancelled()
            workers.append(add_worker())

        while completed < total:
            if cancel is not None:
                cancel.raise_if_cancelled()

            for worker in list(workers):
                if not worker.ready:
                    continue
                while pending and len(worker.queue) < queue_depth and worker.tasks_assigned < max_tasks_per_worker:
                    path = pending.popleft()
                    try:
                        worker.assign(path, limit_of(path))
                    except OSError as exc:
                        if worker.queue:
                            # It died on an earlier file. The pipe reports that below; this file never started.
                            pending.appendleft(path)
                            break
                        complete(path, failure=FileFailure(path, "crash", f"worker unavailable: {exc}"))
                        replace(worker)
                        break
                    if len(worker.queue) == 1:
                        start_next(worker)
                else:
                    if pending and not worker.queue:
                        replace(worker)  # it has done its share of tasks

            readable: dict[_Worker, bool] = {}  # worker -> whether its pipe (not only its exit) is readable
            for key, _ in selector.select(timeout=poll_interval):
                worker, is_conn = key.data
                readable[worker] = readable.get(worker, False) or is_conn

            now = time.monotonic()
            for worker in list(workers):
                has_message = readable.get(worker)
                if not worker.ready:
                    if has_message:
                        try:
                            worker.ready = worker.conn.recv() == _READY
                        except (EOFError, OSError):
                            worker.ready = False
                    elif has_message is None:
                        continue
                    if worker.ready:
                        boot_failures = 0
                        continue
                    boot_failures += 1
                    if boot_failures > max_boot_failures:
                        raise RuntimeError(
                            f"analysis workers keep exiting during startup (exit code {worker.proc.exitcode})"
                        )
                    replace(worker)
                elif not worker.queue:
                    if has_message is not None and not worker.proc.is_alive():
                        replace(worker)
                elif has_message:
                    try:
                        result = worker.conn.recv()
                    except (EOFError, OSError) as exc:
                        fail_current(worker, "crash", f"worker exited: {exc!r}")
                        continue
                    complete(worker.queue.popleft(), result)
                    if worker.queue:
                        start_next(worker)
                elif has_message is False:
                    fail_current(worker, "crash", f"worker exited with code {worker.proc.exitcode}")
                elif now - worker.started_at > (limit := limit_of(worker.queue[0])):
                    fail_current(worker, "timeout", f"exceeded {limit:g}s")
        clean_exit = True
    finally:
        if clean_exit:
            for worker in workers:
                worker.ask_to_exit()
        for worker in workers:
            worker.kill(wait=0.5 if clean_exit else 0.0)
        selector.close()

    return outcome


def run_in_child(fn: Callable[[Any], Any], arg: Any, *, timeout_seconds: float) -> Any:
    """
    ``fn(arg)`` in a process that exits after it, so none of its memory stays in this one. ``fn`` is a module-level
    function that does not return a dict; ``arg`` and the result are pickled. Raises ``ScanCancelled`` if
    ``cancel_all_scans`` is called, and ``RuntimeError`` if ``fn`` raises, dies or takes too long.
    """
    with track_scan(CancelToken()) as token:
        outcome = run_file_analyses([arg], timeout_seconds=timeout_seconds, max_workers=1, cancel=token, analyze_fn=fn)
    for failure in outcome.failures:
        raise RuntimeError(f"{fn.__name__} failed ({failure.reason}): {failure.detail}")
    return outcome.results[0][1]


_active_lock = threading.Lock()
_active_tokens: set[CancelToken] = set()
_exiting = False


@contextmanager
def track_scan(token: CancelToken) -> Iterator[CancelToken]:
    """Register ``token`` so ``cancel_all_scans`` can reach it while the scan runs."""
    with _active_lock:
        _active_tokens.add(token)
        if _exiting:
            token.cancel()
    try:
        yield token
    finally:
        with _active_lock:
            _active_tokens.discard(token)


def cancel_all_scans() -> int:
    """Cancel every in-flight scan in this process. Returns how many were signalled."""
    with _active_lock:
        tokens = list(_active_tokens)
    for token in tokens:
        token.cancel()
    return len(tokens)


def _end_scans_at_exit() -> None:
    """
    End every scan before ``multiprocessing`` stops its processes. A scan still running on a daemon thread took the
    stop of its worker for a crash and started another. That worker held the resource tracker's pipe open, and the
    interpreter waited for the tracker for ever.
    """
    global _exiting
    _exiting = True
    cancel_all_scans()
    deadline = time.monotonic() + 5
    while _active_tokens and time.monotonic() < deadline:
        time.sleep(0.05)  # each scan's thread kills its workers on its way out


atexit.register(_end_scans_at_exit)
