import multiprocessing
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app import main as app_main
from app import run
from app.services import analysis
from app.services.scan_workers import (
    CancelToken,
    ScanCancelled,
    cancel_all_scans,
    run_file_analyses,
    run_in_child,
    track_scan,
    warm_up,
)
from scan_worker_helpers import broken_boot, fake_analyze, slow_boot


def _paths(tmp_path: Path, *names: str) -> list[str]:
    return [str(tmp_path / name) for name in names]


def _assert_no_live_workers() -> None:
    # Give terminated processes a moment to be reaped.
    deadline = time.monotonic() + 2
    while multiprocessing.active_children() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert multiprocessing.active_children() == []


def test_pool_returns_results_and_reports_errors(tmp_path: Path) -> None:
    files = _paths(tmp_path, "a.py", "error.py", "b.py")
    done: list[tuple[int, str, object]] = []

    outcome = run_file_analyses(
        files,
        timeout_seconds=10,
        max_workers=2,
        analyze_fn=fake_analyze,
        on_file_done=lambda completed, total, path, result, failure: done.append((completed, path, failure)),
    )

    assert sorted(path for path, _ in outcome.results) == sorted([files[0], files[2]])
    assert [(f.path, f.reason) for f in outcome.failures] == [(files[1], "error")]
    assert [c for c, _, _ in done] == [1, 2, 3]
    _assert_no_live_workers()


def test_pool_kills_hung_worker_and_keeps_going(tmp_path: Path) -> None:
    files = _paths(tmp_path, "hang.py", "a.py", "b.py", "c.py")

    started = time.monotonic()
    outcome = run_file_analyses(files, timeout_seconds=0.5, max_workers=2, analyze_fn=fake_analyze)
    elapsed = time.monotonic() - started

    assert [(f.path, f.reason) for f in outcome.failures] == [(files[0], "timeout")]
    assert len(outcome.results) == 3
    assert elapsed < 10
    _assert_no_live_workers()


def test_files_that_use_cpu_within_the_timeout_are_kept(tmp_path: Path) -> None:
    """The kernel's CPU limit is per file: one worker spends more than the limit over twelve files, and none is cut."""
    files = _paths(tmp_path, *[f"busy{i}.py" for i in range(12)])
    outcome = run_file_analyses(files, timeout_seconds=1, max_workers=1, analyze_fn=fake_analyze)
    assert outcome.failures == []
    assert len(outcome.results) == 12


def test_pool_survives_worker_crash(tmp_path: Path) -> None:
    files = _paths(tmp_path, "crash.py", "a.py", "b.py")

    outcome = run_file_analyses(files, timeout_seconds=10, max_workers=1, analyze_fn=fake_analyze)

    assert [(f.path, f.reason) for f in outcome.failures] == [(files[0], "crash")]
    assert len(outcome.results) == 2
    _assert_no_live_workers()


def test_a_crash_is_blamed_on_the_file_the_worker_was_on(tmp_path: Path) -> None:
    """The worker is already dead when the next file is queued to it: that file did not crash."""
    files = _paths(tmp_path, "a.py", "crash.py", "b.py", "c.py")

    outcome = run_file_analyses(
        files, timeout_seconds=10, max_workers=1, analyze_fn=fake_analyze,
        on_file_start=lambda index, total, path: time.sleep(0.3) if path == files[1] else None,
    )

    assert [(f.path, f.reason) for f in outcome.failures] == [(files[1], "crash")]
    assert [path for path, _ in outcome.results] == [files[0], files[2], files[3]]


def test_pool_spawns_workers_where_no_fork_server_can_start(monkeypatch, tmp_path: Path) -> None:
    """Codex's sandbox refuses the fork server's Unix socket."""
    def refused():
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr("multiprocessing.forkserver.ensure_running", refused)
    assert warm_up().get_start_method() == "spawn"
    outcome = run_file_analyses(_paths(tmp_path, "a.py"), timeout_seconds=10, max_workers=1, analyze_fn=fake_analyze)
    assert len(outcome.results) == 1


def test_pool_reuses_and_recycles_workers(tmp_path: Path) -> None:
    files = _paths(tmp_path, *(f"f{i}.py" for i in range(6)))

    outcome = run_file_analyses(
        files, timeout_seconds=10, max_workers=1, max_tasks_per_worker=2, analyze_fn=fake_analyze
    )

    pids = [r["pid"] for _, r in outcome.results]
    # One worker at a time, recycled every 2 tasks: 3 distinct processes.
    assert len(set(pids)) == 3
    assert pids[0] == pids[1]


def test_workers_ignore_sigint(tmp_path: Path) -> None:
    outcome = run_file_analyses(
        _paths(tmp_path, "sigint.py"), timeout_seconds=10, max_workers=1, analyze_fn=fake_analyze
    )

    assert outcome.results[0][1]["sigint_ignored"] is True


def test_pool_cancel_stops_promptly_and_cleans_up(tmp_path: Path) -> None:
    files = _paths(tmp_path, *(f"slow{i}.py" for i in range(20)))
    token = CancelToken()

    def cancel_after_first(completed, total, path, result, failure) -> None:
        token.cancel()

    started = time.monotonic()
    with pytest.raises(ScanCancelled):
        run_file_analyses(
            files,
            timeout_seconds=10,
            max_workers=2,
            cancel=token,
            analyze_fn=fake_analyze,
            on_file_done=cancel_after_first,
        )

    assert time.monotonic() - started < 5
    _assert_no_live_workers()


def test_cancel_all_scans_reaches_tracked_tokens() -> None:
    token = CancelToken()
    with track_scan(token):
        assert cancel_all_scans() == 1
    assert token.cancelled
    # Finished scans are no longer tracked.
    assert cancel_all_scans() == 0


# A process that ends while a daemon thread still scans, as pytest does with a findings job left running. The first exit
# handler stands for the others a real process has: the scan's thread runs on while they do.
SCAN_AT_EXIT = """
import atexit, threading, time
atexit.register(time.sleep, 1)
from app.services import scan_workers as pool

def scan():
    with pool.track_scan(pool.CancelToken()) as token:
        pool.run_file_analyses([30, 30, 30], timeout_seconds=60, max_workers=1, analyze_fn=time.sleep, cancel=token)

threading.Thread(target=scan, daemon=True).start()
time.sleep(3)
"""


def test_a_scan_left_running_does_not_keep_the_process_alive() -> None:
    server = Path(__file__).parents[1]
    p = subprocess.Popen([sys.executable, "-c", SCAN_AT_EXIT], cwd=server, start_new_session=True,
                         env={**os.environ, "PYTHONPATH": str(server)}, stderr=subprocess.DEVNULL)
    try:
        assert p.wait(timeout=20) == 0
    finally:
        if p.poll() is None:  # its fork server and workers are in its group
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()


def test_scan_codebase_honors_cancellation(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")
    token = CancelToken()
    token.cancel()

    with pytest.raises(ScanCancelled):
        analysis.scan_codebase(tmp_path, verbose=False, cancel=token)


def test_scan_skips_worktree_git_pointer_file(tmp_path: Path) -> None:
    (tmp_path / ".git").write_text("gitdir: /elsewhere/.git/worktrees/x\n")
    (tmp_path / "a.py").write_text("x = 1\n")

    tree = analysis.scan_codebase(tmp_path, verbose=False)

    assert [child.name for child in tree.children] == ["a.py"]


def test_gitignore_loader_only_reads_reachable_files(monkeypatch, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".gitignore").write_text("ignored_dir/\n")
    for rel in ("sub/.gitignore", "sibling/.gitignore", "sub/node_modules/.gitignore", "sub/ignored_dir/.gitignore", "sub/keep/.gitignore"):
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("*.tmp\n")

    read: list[str] = []
    original = analysis._read_gitignore_patterns

    def recording(gitignore_file: Path, base_rel: str):
        if gitignore_file.exists():
            read.append(gitignore_file.relative_to(repo).as_posix())
        return original(gitignore_file, base_rel)

    monkeypatch.setattr(analysis, "_read_gitignore_patterns", recording)

    ignore_root, spec = analysis._load_gitignore_spec(repo / "sub")

    assert ignore_root == repo
    # Repo-level rules still apply when scanning a subdirectory...
    assert analysis._is_gitignored(repo / "sub" / "ignored_dir", repo, spec, is_dir=True)
    assert analysis._is_gitignored(repo / "sub" / "keep" / "x.tmp", repo, spec)
    # ...but siblings, built-in ignore dirs and already-ignored dirs are never walked.
    assert sorted(read) == [".gitignore", "sub/.gitignore", "sub/keep/.gitignore"]


def test_gitignore_loader_tolerates_undecodable_file(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".gitignore").write_bytes(b"\xff\xfe*.log\n")
    (tmp_path / "a.py").write_text("x = 1\n")

    tree = analysis.scan_codebase(tmp_path, verbose=False)

    assert "a.py" in [child.name for child in tree.children]


def test_signal_handler_cancels_scans_then_calls_previous_handler() -> None:
    calls: list[int] = []
    original = signal.signal(signal.SIGINT, lambda signum, frame: calls.append(signum))
    try:
        previous = app_main._install_scan_cancelling_signal_handlers()
        token = CancelToken()
        with track_scan(token):
            signal.raise_signal(signal.SIGINT)
        assert token.cancelled
        assert calls == [signal.SIGINT]
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    finally:
        signal.signal(signal.SIGINT, original)


def test_cli_exits_130_without_traceback_on_ctrl_c(monkeypatch, capsys) -> None:
    def interrupted(argv):
        raise KeyboardInterrupt

    monkeypatch.setattr(run, "_main", interrupted)

    with pytest.raises(SystemExit) as excinfo:
        run.main(["report", "."])

    assert excinfo.value.code == run.EXIT_INTERRUPTED
    assert "Stopped." in capsys.readouterr().err


def test_pool_returns_results_larger_than_pipe_buffer(tmp_path: Path) -> None:
    """
    Results that pickle to more than the OS pipe buffer (64 KB on macOS) must
    not deadlock: the parent drains the pipe while the worker is still sending.
    Before workers were pooled, the parent only read after the child exited, so
    the child blocked in send() until the timeout killed it.
    """
    files = _paths(tmp_path, "big.py")
    outcome = run_file_analyses(files, timeout_seconds=5, max_workers=1, analyze_fn=fake_analyze)
    assert outcome.failures == []
    assert len(outcome.results[0][1]["payload"]) == 1024 * 1024


def test_worker_startup_does_not_count_against_timeout(tmp_path: Path) -> None:
    """
    The timeout clock starts only once a worker has booted. Spawning a fresh
    interpreter and importing the analyzers can take longer than a short
    timeout; that must not fail the first file a (replacement) worker gets.
    """
    files = _paths(tmp_path, "hang.py", "a.py", "b.py")
    outcome = run_file_analyses(files, timeout_seconds=0.3, max_workers=1, analyze_fn=fake_analyze, worker_init=(slow_boot, ()))
    assert [(Path(f.path).name, f.reason) for f in outcome.failures] == [("hang.py", "timeout")]
    assert sorted(Path(path).name for path, _ in outcome.results) == ["a.py", "b.py"]


def test_pool_gives_up_when_workers_cannot_start(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="during startup"):
        run_file_analyses(
            _paths(tmp_path, "a.py"), timeout_seconds=5, max_workers=1, analyze_fn=fake_analyze, worker_init=(broken_boot, ())
        )
    _assert_no_live_workers()


def test_run_in_child_reports_a_dead_child_and_stops_with_the_scans() -> None:
    with pytest.raises(RuntimeError, match="_exit failed"):
        run_in_child(os._exit, 9, timeout_seconds=30)

    stop = threading.Timer(0.5, cancel_all_scans)
    stop.start()
    started = time.monotonic()
    with pytest.raises(ScanCancelled):
        run_in_child(time.sleep, 30, timeout_seconds=60)
    assert time.monotonic() - started < 10


@pytest.mark.skipif(sys.platform == "win32", reason="needs SIGKILL")
@pytest.mark.parametrize("name, timeout", [("loop.py", 60), ("native.py", 1)])
def test_a_stuck_worker_exits_when_its_scan_is_killed(tmp_path: Path, name: str, timeout: float) -> None:
    """
    A killed scan (``subprocess.run(timeout=...)``) runs no cleanup. Its workers once looped on, a core each, until
    someone noticed. ``loop.py`` must go because its parent did, long before its 60s limit.
    """
    target = tmp_path / name
    target.touch()
    server = Path(__file__).parent.parent
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(server), str(server / "tests")])}
    scan = subprocess.Popen([sys.executable, str(server / "tests/scan_worker_helpers.py"), str(target), str(timeout)], env=env)
    pid = 0
    try:
        deadline = time.monotonic() + 20
        while not target.read_text() and time.monotonic() < deadline:
            time.sleep(0.01)
        pid = int(target.read_text())
        scan.kill()
        scan.wait()
        deadline = time.monotonic() + 10
        while _alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not _alive(pid)
    finally:
        scan.kill()
        scan.wait()
        if pid and _alive(pid):
            os.kill(pid, signal.SIGKILL)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True
