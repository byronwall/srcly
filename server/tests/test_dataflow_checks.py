"""Running a data-flow check from the app publishes a result only when the run finished on the same files (#877)."""

import threading
from types import SimpleNamespace

import pytest

from app.services import dataflow_checks as checks


@pytest.fixture
def run(monkeypatch, tmp_path):
    saved_calls = []
    monkeypatch.setattr(checks.saved, "save", lambda kind, root, data: saved_calls.append((kind, data["fingerprint"])))
    prints = {"fp": "f1"}
    monkeypatch.setattr(checks.cache, "fingerprint", lambda root: prints["fp"])
    gate = threading.Event()

    def make(status="ok", reason="", wait=False, on_run=None):
        def collect(root, **kw):
            assert kw["fingerprint"] is None  # nothing is saved by the run itself
            if wait:
                gate.wait(5)
            if on_run:
                on_run()
            out = SimpleNamespace(status=status, reason=reason, fingerprint=None)
            out.as_dict = lambda: {"fingerprint": out.fingerprint}
            return out

        monkeypatch.setattr(checks.state, "collect", collect)
        monkeypatch.setattr(checks.signals, "collect", collect)

    def go(kind="state", fingerprint="f1"):
        check = checks.start(tmp_path, fingerprint, kind)
        gate.set()
        for _ in range(200):
            if check.status != "running":
                break
            threading.Event().wait(0.01)
        return check

    return SimpleNamespace(make=make, go=go, saved=saved_calls, prints=prints, gate=gate)


def test_a_finished_run_on_the_same_files_is_saved(run):
    run.make()
    check = run.go("render")
    assert check.status == "done" and run.saved == [("dataflow-signals", "f1")]


def test_a_failed_run_publishes_nothing_and_says_why(run):
    run.make(status="na", reason="Node 18 or newer is missing")
    check = run.go()
    assert (check.status, check.message, run.saved) == ("failed", "Node 18 or newer is missing", [])


def test_a_source_edit_during_the_run_publishes_nothing(run):
    run.make(on_run=lambda: run.prints.update(fp="f2"))
    check = run.go()
    assert check.status == "stale" and run.saved == []


def test_a_cancelled_run_publishes_nothing_and_a_second_start_waits(run, tmp_path):
    run.make(wait=True, on_run=None)
    check = checks.start(tmp_path, "f1", "state")
    with pytest.raises(RuntimeError):
        checks.start(tmp_path, "f1", "render")
    checks.cancel(tmp_path, registry=SimpleNamespace(get=lambda root: None))
    run.gate.set()
    for _ in range(200):
        if check.status != "running":
            break
        threading.Event().wait(0.01)
    assert check.status == "cancelled" and run.saved == []
