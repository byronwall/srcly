"""Engine child lifecycle against tests/fake_engine.py (no Node needed)."""

import sys
import threading
import time
from pathlib import Path

import pytest

from app.services.dataflow.availability import Availability, Launch
from app.services.dataflow.engine import EngineCrashed, EngineError, EngineProcess, EngineRegistry, EngineTimeout

FAKE = Path(__file__).with_name("fake_engine.py")


def launch(*flags: str) -> Launch:
    return Launch((sys.executable, str(FAKE), *flags), FAKE.parent, "test")


def process(tmp_path: Path, *flags: str) -> EngineProcess:
    engine = EngineProcess(tmp_path, tmp_path / "src", None, launch=launch(*flags))
    engine.start()
    return engine


def wait_until(ready) -> None:
    deadline = time.monotonic() + 30
    while not ready():
        assert time.monotonic() < deadline, "the engine never got there"
        time.sleep(0.01)


def test_handshake_reports_the_engine(tmp_path):
    engine = process(tmp_path)
    hello = engine.handshake()
    assert hello["protocol"] == 2 and hello["root"] == str(tmp_path)
    engine.close()
    assert not engine.alive


def test_registry_gives_the_engine_a_result_cache_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path))
    registry = EngineRegistry()
    assert registry._env["SRCLY_DATAFLOW_CACHE_DIR"] == str(tmp_path / "dataflow")
    # A caller's own environment wins over the default.
    assert EngineRegistry(env={"SRCLY_DATAFLOW_CACHE_DIR": "/elsewhere"})._env["SRCLY_DATAFLOW_CACHE_DIR"] == "/elsewhere"


def test_protocol_mismatch_is_refused(tmp_path):
    engine = process(tmp_path, "--protocol", "1")
    with pytest.raises(EngineError) as info:
        engine.handshake()
    assert info.value.code == "engine-protocol-mismatch"


def test_replies_match_requests_out_of_order(tmp_path):
    go = tmp_path / "go"
    engine = process(tmp_path, "--hold", f"routes={go}")
    engine.handshake()
    results: dict[str, dict] = {}
    slow = threading.Thread(target=lambda: results.__setitem__("routes", engine.request("routes", timeout=30)))
    slow.start()
    wait_until(lambda: engine.latest_progress)
    # `routes` is held, so a `status` reply that waited behind it would time out.
    results["status"] = engine.request("status", timeout=30)
    assert "routes" not in results
    go.touch()
    slow.join()
    assert results["routes"]["routes"][0]["pathPattern"] == "/records"
    assert "built" in results["status"]
    engine.close()


def test_progress_frames_reach_the_caller_and_latest_progress(tmp_path):
    go = tmp_path / "go"
    engine = process(tmp_path, "--hold", f"routes={go}")
    engine.handshake()
    seen: list[dict] = []
    reported = threading.Event()

    def on_progress(progress: dict) -> None:
        seen.append(progress)
        reported.set()

    thread = threading.Thread(target=lambda: engine.request("routes", timeout=30, on_progress=on_progress))
    thread.start()
    assert reported.wait(30)
    assert engine.latest_progress == {"phase": "program", "message": "Building", "completed": 0, "total": 3}
    go.touch()
    thread.join()
    assert seen and seen[0]["phase"] == "program"
    assert engine.latest_progress is None
    engine.close()


def test_timeout_cancels_and_drops_the_late_reply(tmp_path):
    # The fake ignores the cancel but answers within the grace period: a timeout, not a kill.
    engine = process(tmp_path, "--delay", "routes=0.5", "--ignore-cancel")
    engine.handshake()
    with pytest.raises(EngineTimeout):
        engine.request("routes", timeout=0.1)
    assert engine.alive
    assert engine.request("status", timeout=5)["protocol"] == 2
    engine.close()


def test_progress_keeps_a_working_query_alive(tmp_path):
    # L01: a first backward trace builds the caller catalog (24 s on srcly's own root)
    # inside a 30 s query. The deadline counts silence, so a build that reports progress
    # answers; a silent one still times out.
    engine = process(tmp_path, "--working", "routes=0.6", "--hang", "fileExports")
    engine.handshake()
    assert engine.request("routes", timeout=0.2)["routes"] is not None
    with pytest.raises(EngineTimeout):
        engine.request("fileExports", timeout=0.2)
    engine.close()


def test_a_reply_after_the_total_deadline_is_a_timeout(tmp_path, monkeypatch):
    # #745: progress restarts the silence deadline, never past the total one. With 0.8 s of silence
    # and a 1.0 s total, the wait after the 0.8 s check once ran to about 1.6 s and took a 1.4 s reply.
    from app.services.dataflow import engine as engine_module

    monkeypatch.setattr(engine_module, "BUILD_TIMEOUT", 1.0)
    engine = process(tmp_path, "--working", "routes=1.4")
    engine.handshake()
    with pytest.raises(EngineTimeout):
        engine.request("routes", timeout=0.8)
    engine.close()


def test_cancelled_reply_after_timeout(tmp_path):
    engine = process(tmp_path, "--hang", "routes")
    engine.handshake()
    with pytest.raises(EngineTimeout):
        engine.request("routes", timeout=0.1)
    assert engine.alive
    engine.close()


def test_unanswered_cancel_kills_the_child(tmp_path):
    engine = process(tmp_path, "--hang", "routes", "--ignore-cancel")
    engine.handshake()
    started = time.monotonic()
    with pytest.raises(EngineCrashed) as info:
        engine.request("routes", timeout=0.1)
    assert info.value.code == "timed-out"
    assert time.monotonic() - started < 5
    assert not engine.alive


def test_crash_reports_engine_crashed_with_stderr(tmp_path, monkeypatch):
    # A slow stderr reader: the child's exit is seen before its last words are read.
    read = EngineProcess._read_stderr
    monkeypatch.setattr(EngineProcess, "_read_stderr", lambda self: (time.sleep(0.5), read(self)))
    engine = process(tmp_path, "--crash", "routes")
    engine.handshake()
    with pytest.raises(EngineCrashed) as info:
        engine.request("routes", timeout=5)
    assert info.value.code == "engine-crashed"
    assert any("fake engine crashed on routes" in line for line in info.value.stderr_tail)
    with pytest.raises(EngineCrashed):
        engine.request("status", timeout=1)


def test_a_non_protocol_stdout_line_is_a_crash(tmp_path):
    engine = process(tmp_path, "--garbage", "routes")
    engine.handshake()
    with pytest.raises(EngineCrashed) as info:
        engine.request("routes", timeout=5)
    assert any("not a frame" in line for line in info.value.stderr_tail)


def test_engine_error_codes_come_through(tmp_path):
    engine = process(tmp_path, "--refuse", "no-ts-files")
    engine.handshake()
    with pytest.raises(EngineError) as info:
        engine.request("routes", timeout=5)
    assert info.value.code == "no-ts-files"
    engine.close()


def test_eof_makes_the_child_exit(tmp_path):
    engine = process(tmp_path)
    engine.handshake()
    proc = engine._proc
    proc.stdin.close()
    assert proc.wait(timeout=5) == 0


def _registry(tmp_path: Path, *flags: str, **kwargs) -> EngineRegistry:
    return EngineRegistry(probe=lambda root: Availability(True, node=sys.executable, launch=launch(*flags)), **kwargs)


def test_registry_caps_live_children(tmp_path):
    roots = []
    for name in ("a", "b", "c"):
        (tmp_path / name).mkdir()
        roots.append(tmp_path / name)
    registry = _registry(tmp_path, cap=2)
    first = registry.ensure(roots[0])
    registry.ensure(roots[1])
    registry.ensure(roots[2])
    first._proc.wait(timeout=30)  # the registry closes it on a thread
    assert registry.live_count() == 2
    assert registry.get(roots[0]) is None and not first.alive
    registry.close_all()
    assert registry.live_count() == 0


def test_registry_closes_idle_children(tmp_path):
    registry = _registry(tmp_path, idle_seconds=0.1)
    engine = registry.ensure(tmp_path)
    time.sleep(0.2)
    assert registry.get(tmp_path) is None
    engine._proc.wait(timeout=30)
    assert not engine.alive


def test_registry_closes_idle_children_without_another_call(tmp_path):
    # An engine nobody asks about again still gives its memory back.
    registry = _registry(tmp_path, idle_seconds=0.1)
    engine = registry.ensure(tmp_path)
    deadline = time.monotonic() + 5
    while engine.alive and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not engine.alive


def test_registry_remembers_a_crash_until_retry(tmp_path):
    registry = _registry(tmp_path, "--crash", "routes")
    with pytest.raises(EngineCrashed):
        registry.query(tmp_path, "routes")
    assert registry.failure(tmp_path).code == "engine-crashed"
    with pytest.raises(EngineCrashed):
        registry.ensure(tmp_path)
    assert registry.ensure(tmp_path, retry=True).alive
    registry.close_all()


def test_symbols_try_the_checker_again_after_a_crash_cools_down(tmp_path, monkeypatch):
    from app.services.symbols import checker

    flags = ["--crash", "status"]
    registry = EngineRegistry(probe=lambda root: Availability(True, node=sys.executable, launch=launch(*flags)))
    assert checker.query(tmp_path, registry)[1] == "engine-crashed"
    # Inside the cooldown the failure stands and no engine starts.
    flags[:] = []
    assert checker.query(tmp_path, registry)[1] == "engine-crashed"
    assert registry.get(tmp_path) is None
    # After it, the query starts a fresh engine (the fake has no symbolRefs op).
    monkeypatch.setattr(checker, "RETRY_SECONDS", 0.0)
    assert checker.query(tmp_path, registry)[1] == "invalid-request"
    assert registry.failure(tmp_path) is None and registry.get(tmp_path) is not None
    # A child that outlived a recorded timeout (a background build) is replaced, not reused.
    survivor = registry.get(tmp_path)
    registry._failed[registry.key(tmp_path)] = EngineTimeout("routes", 1.0)
    assert registry.retry_failed(tmp_path, 0.0)
    assert registry.get(tmp_path) is None and not survivor.alive
    # Its pending requests failing as it exits do not start another cooldown.
    registry._record_failure(registry.key(tmp_path), survivor, EngineCrashed("exited", []))
    assert registry.failure(tmp_path) is None
    registry.close_all()


def test_cancel_all_releases_waiting_callers(tmp_path):
    registry = _registry(tmp_path, "--hang", "routes", "--ignore-cancel")
    errors: list[EngineError] = []

    def wait() -> None:
        try:
            registry.query(tmp_path, "routes", timeout=30)
        except EngineError as exc:
            errors.append(exc)

    thread = threading.Thread(target=wait)
    thread.start()

    def waiting() -> bool:
        engine = registry.get(tmp_path)
        return engine is not None and engine.queries == 1 and engine.busy

    wait_until(waiting)
    registry.cancel_all()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert errors and errors[0].code == "cancelled"
    registry.close_all()


def test_lifespan_closes_every_engine(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services.dataflow import engine as dataflow_engine

    registry = _registry(tmp_path)
    monkeypatch.setattr(dataflow_engine, "registry", registry)
    with TestClient(app):
        engine = registry.ensure(tmp_path)
        assert engine.alive
    assert not engine.alive


def test_status_polls_do_not_spend_the_first_build_timeout(tmp_path, monkeypatch):
    # The client polls status every 250 ms while tier 1 builds; those polls must not
    # turn the first query's size-scaled timeout into the short one (mealie: 30 s for a 50 s build).
    from app.services.dataflow import engine as engine_module

    monkeypatch.setattr(engine_module, "QUERY_TIMEOUT", 0.1)
    registry = _registry(tmp_path, "--delay", "routes=0.4")
    engine = registry.ensure(tmp_path)
    for _ in range(3):
        engine.request("status", timeout=5)
    assert registry.query(tmp_path, "routes")["routes"] is not None
    registry.close_all()
