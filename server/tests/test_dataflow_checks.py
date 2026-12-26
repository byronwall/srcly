"""Running a data-flow check from the app publishes a result only when the run finished on the same files (#877).
The app starts the data-flow check after each scan; its result replaces the old one on the tree and in the marks."""

import json
import os
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import dataflow_checks as checks
from app.services import scan_jobs
from app.services.dataflow import facts


def _started(root, after=None):
    """The check the scan started after it finished (the job is done before the check starts)."""
    for _ in range(500):
        check = checks.latest(root)
        if check is not None and check is not after:
            return check
        threading.Event().wait(0.01)
    raise AssertionError("no check started")


def _wait(check):
    for _ in range(500):
        if check.status != "running":
            break
        threading.Event().wait(0.01)
    return check


@pytest.fixture
def run(monkeypatch, tmp_path):
    saved_calls = []
    monkeypatch.setattr(checks.saved, "save", lambda kind, root, data: saved_calls.append((kind, data["fingerprint"])))
    prints = {"fp": "f1"}
    monkeypatch.setattr(checks.cache, "fingerprint", lambda root: prints["fp"])
    gate = threading.Event()
    registry = SimpleNamespace(get=lambda root: None, close=lambda root: None, warming=lambda root: False, used=lambda root: 0)

    def make(status="ok", reason="", wait=False, on_run=None):
        def collector(kind):
            def collect(root, **kw):
                assert kw["fingerprint"] is None  # nothing is saved by the run itself
                if wait:
                    gate.wait(5)
                if on_run:
                    on_run()
                out = SimpleNamespace(status=status, reason=reason, fingerprint=None, KIND=kind)
                out.as_dict = lambda: {"fingerprint": out.fingerprint}
                return out

            return collect

        monkeypatch.setattr(checks.facts, "collect", collector(checks.facts.KIND))
        monkeypatch.setattr(checks.state, "collect", collector(checks.state.KIND))
        monkeypatch.setattr(checks.signals, "collect", collector(checks.signals.KIND))

    def go(kind="facts", fingerprint="f1"):
        check = checks.start(tmp_path, fingerprint, kind, registry=registry)
        gate.set()
        return _wait(check)

    return SimpleNamespace(make=make, go=go, saved=saved_calls, prints=prints, gate=gate, registry=registry)


def test_a_finished_run_on_the_same_files_is_saved(run):
    run.make()
    assert run.go("render").status == "done" and run.saved == [("dataflow-signals", "f1")]
    run.saved.clear()
    # The data-flow check saves both of its stores.
    assert run.go("facts").status == "done" and run.saved == [("dataflow-facts", "f1"), ("dataflow-state", "f1")]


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
    check = checks.start(tmp_path, "f1", "facts", registry=run.registry)
    with pytest.raises(RuntimeError):
        checks.start(tmp_path, "f1", "render")
    checks.cancel(tmp_path, registry=run.registry)
    run.gate.set()
    assert _wait(check).status == "cancelled" and run.saved == []


# -- the check the app starts after a scan, through a fake engine ----------------


class FakeRegistry:
    """The engine registry's surface the checks use: one result per op, and which engines are open."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.open: set[Path] = set()
        self.closed = 0
        self.queries: list[str] = []
        self.defenses = [1]  # lines of a.ts with an impossible defense
        self.on_query = lambda: None
        self.uses = 0  # the Data flow tab's requests
        self.declarations: list[str] = []  # the package types its Program read

    def probe(self, root):
        return SimpleNamespace(available=True, language="typescript", message=None, reason=None)

    def get(self, root):
        status = {"stale": False, "currentHash": "h", "declarations": self.declarations}
        return SimpleNamespace(request=lambda op, params=None, timeout=None: status) if root.resolve() in self.open else None

    def warming(self, root):
        return False

    def used(self, root):
        return self.uses

    def close(self, root):
        self.closed += 1
        return self.open.discard(root.resolve()) is None

    def query(self, root, op, params, timeout=None):
        self.open.add(root.resolve())
        self.queries.append(op)
        self.on_query()
        head = {"outcome": "ok", "generation": 1, "programHash": "h", "tsconfig": "tsconfig.json", "typescript": "5.9.3", "nullProof": True, "reason": None}
        if op == "fileFacts":
            found = [{"rule": "impossible-defense", "file": "a.ts", "line": n, "column": 1, "endLine": n, "message": f"guard {n}"} for n in self.defenses]
            return {**head, "files": [{"file": "a.ts", "jsx": False, "units": 1}], "findings": found,
                    "counts": {"files": 1, "guards": len(found), "unproven": {}, "units": 1, "stops": 0}}
        assert op == "stateSignals"
        return {**head, "files": ["a.ts"], "clusters": [], "tokens": [], "statuses": [], "lateAnswers": [],
                "counts": {"files": 1, "clusters": 0, "tokens": 0, "stuck": 0, "stale": 0, "statuses": 0, "lateAnswers": 0}}


@pytest.fixture
def engine(monkeypatch, tmp_path):
    fake = FakeRegistry(tmp_path)
    monkeypatch.setattr(checks.dataflow_engine, "registry", fake)
    monkeypatch.setenv("SRCLY_DATAFLOW_AUTO", "1")
    return fake


def test_auto_start_runs_once_per_fingerprint_saves_both_and_closes_what_it_opened(engine, monkeypatch, tmp_path):
    (tmp_path / "a.ts").write_text("x\n")
    prints = {"fp": "f1"}
    monkeypatch.setattr(checks.cache, "fingerprint", lambda root: prints["fp"])
    check = _wait(checks.auto_start(tmp_path, "f1"))
    assert check.status == "done" and engine.queries == ["fileFacts", "stateSignals"]
    assert facts.snapshot(tmp_path, "f1").status == "ok" and checks.state.snapshot(tmp_path, "f1").status == "ok"
    assert engine.open == set() and engine.closed == 1  # it started the engine, so it closed it
    assert checks.auto_start(tmp_path, "f1") is None  # once per fingerprint

    # An engine the user already opened stays open.
    engine.open.add(tmp_path.resolve())
    assert _wait(checks.auto_start(tmp_path, "f2")).status == "stale"  # the files are still at f1: nothing saved for f2
    assert engine.open == {tmp_path.resolve()} and engine.closed == 1
    assert facts.snapshot(tmp_path, "f2").status == "na"

    # The source moves while the run reads it, and a scan sees it (break-it C3): nothing is saved for f3, and a run
    # for that scan's files (f4) follows.
    def edit_and_scan():
        engine.on_query = lambda: None
        prints.update(fp="f4")
        assert checks.auto_start(tmp_path, "f4") is None  # the run is going: the scan leaves f4 pending

    engine.on_query = edit_and_scan
    stale = _wait(checks.auto_start(tmp_path, "f3"))
    assert stale.status == "stale"
    assert _wait(_started(tmp_path, after=stale)).status == "done"
    assert facts.snapshot(tmp_path, "f3").reason.startswith("Checked on older source")
    assert facts.snapshot(tmp_path, "f4").status == "ok"

    monkeypatch.setenv("SRCLY_DATAFLOW_AUTO", "0")
    assert checks.auto_start(tmp_path, "f5") is None


def test_a_rebuilt_package_makes_the_saved_result_old_and_a_scan_checks_it_again(engine, monkeypatch, tmp_path):
    # #1146: the scan fingerprint does not cover node_modules, so the result keeps its own stamp of each type file it read.
    types = tmp_path / "node_modules" / "dep" / "index.d.ts"
    types.parent.mkdir(parents=True)
    types.write_text("export declare const x: number;\n")
    os.utime(types, (1, 1))
    engine.declarations = [str(types)]
    monkeypatch.setattr(checks.cache, "fingerprint", lambda root: "f1")
    assert _wait(checks.auto_start(tmp_path, "f1")).status == "done"
    assert facts.snapshot(tmp_path, "f1").status == "ok" and checks.auto_start(tmp_path, "f1") is None
    types.write_text("export declare const x: number | null;\n")
    os.utime(types, (2, 2))
    assert facts.snapshot(tmp_path, "f1").reason.startswith("Checked on older source")
    assert _wait(checks.auto_start(tmp_path, "f1")).status == "done"
    assert facts.snapshot(tmp_path, "f1").status == "ok"

    # #1216: the link to the package now leads to a copy with the same bytes and times, as pnpm keeps two versions.
    link = tmp_path / "node_modules" / "linked"
    link.symlink_to(types.parent)
    engine.declarations = [str(types), str(link)]
    assert _wait(checks.start(tmp_path, "f1", "facts")).status == "done"
    assert facts.snapshot(tmp_path, "f1").status == "ok"
    shutil.copytree(types.parent, tmp_path / "node_modules" / "dep2")
    link.unlink()
    link.mkdir()  # a plain install in place of the link: no tsconfig in it
    assert checks.saved.declaration_stamps(engine, tmp_path, 0.0)[str(link)] == []
    # The Program is older than its files: no stamp of now is what it read.
    old = SimpleNamespace(get=lambda root: SimpleNamespace(request=lambda *a, **k: {"stale": True, "declarations": [str(types)]}))
    assert not checks.saved.inputs.unchanged(checks.saved.declaration_stamps(old, tmp_path, 2e9))
    link.rmdir()
    link.symlink_to(tmp_path / "node_modules" / "dep2")
    assert facts.snapshot(tmp_path, "f1").reason.startswith("Checked on older source")

    # #1215: a result with no record of what it read, as an older srcly saved it, is not used.
    assert _wait(checks.auto_start(tmp_path, "f1")).status == "done"
    saved = checks.saved.load(facts.KIND, tmp_path, lambda data: data)
    checks.saved.save(facts.KIND, tmp_path, {k: v for k, v in saved.items() if k not in ("format", "declarations")})
    checks.saved._memo.clear()
    assert facts.snapshot(tmp_path, "f1").status == "na"
    assert _wait(checks.auto_start(tmp_path, "f1")).status == "done"
    assert facts.snapshot(tmp_path, "f1").status == "ok"


def test_files_that_keep_changing_start_at_most_one_more_run_per_scan(engine, monkeypatch, tmp_path):
    # TASK-0191 break-it X14: every run ends stale while a file keeps changing. Only a scan starts another run.
    prints = {"n": 0}
    monkeypatch.setattr(checks.cache, "fingerprint", lambda root: f"f{prints['n']}")
    engine.on_query = lambda: prints.update(n=prints["n"] + 1)
    first = _wait(checks.auto_start(tmp_path, "f0"))
    assert first.status == "stale"
    threading.Event().wait(0.3)
    assert checks.latest(tmp_path) is first and len(engine.queries) == 2  # no scan meanwhile: no second run

    # Two scans end during the next run: the last one's files get one more run, and then nothing.
    scans = [2]

    def edit():
        prints.update(n=prints["n"] + 1)
        if scans[0]:
            scans[0] -= 1
            assert checks.auto_start(tmp_path, f"f{prints['n']}") is None

    engine.on_query = edit
    second = _wait(checks.auto_start(tmp_path, "f100"))
    assert second.status == "stale"
    third = _wait(_started(tmp_path, after=second))
    assert third.status == "stale"
    threading.Event().wait(0.3)
    assert checks.latest(tmp_path) is third and len(engine.queries) == 6


def test_a_scan_that_loses_the_start_race_still_gets_a_run(engine, monkeypatch, tmp_path):
    # TASK-0191 break-it X17: another run takes the slot between auto_start's test and its start.
    prints = {"fp": "f1"}
    monkeypatch.setattr(checks.cache, "fingerprint", lambda root: prints["fp"])
    gate = threading.Event()
    engine.on_query = lambda: gate.wait(5)
    real = checks.facts.snapshot
    taken = []

    def snapshot(root, fingerprint):
        if not taken:
            taken.append(checks.start(root, "f1", "facts"))  # a Run check click lands in the gap
        return real(root, fingerprint)

    monkeypatch.setattr(checks.facts, "snapshot", snapshot)
    prints["fp"] = "f2"
    assert checks.auto_start(tmp_path, "f2") is None  # lost the race: f2 is left pending
    gate.set()
    first = _wait(taken[0])
    assert first.status == "stale"
    follow = _wait(_started(tmp_path, after=first))
    assert follow.status == "done" and real(tmp_path, "f2").status == "ok"


def test_an_auto_run_leaves_open_an_engine_the_tab_used_meanwhile(engine, monkeypatch, tmp_path):
    # TASK-0191 break-it C4: the tab opens the Data flow view while the auto run holds the engine it started.
    monkeypatch.setattr(checks.cache, "fingerprint", lambda root: "f1")
    engine.on_query = lambda: setattr(engine, "uses", 1)
    assert _wait(checks.auto_start(tmp_path, "f1")).status == "done"
    assert engine.open == {tmp_path.resolve()} and engine.closed == 0


def test_one_server_session_scan_check_edit_rescan_never_shows_the_old_result(engine, monkeypatch, tmp_path):
    from app.routers.files import _facts_markers

    monkeypatch.setattr(scan_jobs, "manager", scan_jobs.ScanJobManager())
    source = tmp_path / "a.ts"
    source.write_text("export const a = 1;\n")

    def metric(job):
        tree = json.loads(job.result_json_overlaid(None))
        node = next(c for c in tree["children"] if c["name"] == "a.ts")
        m = node.get("metrics") or {}
        return m.get("dataflow_impossible_defenses"), (m.get("na_reasons") or {}).get("dataflow_impossible_defenses"), tree

    gate = threading.Event()
    engine.on_query = lambda: gate.wait(5)
    first = scan_jobs.manager.start(tmp_path)
    assert first.wait(60)
    started = _started(tmp_path)
    # The check runs after the scan; the tree says so, and its cached bytes are rebuilt when the check ends.
    value, reason, _ = metric(first)
    assert (value, reason) == (None, "Calculating: the data-flow check is running")
    gate.set()
    _wait(started)
    value, _, tree = metric(first)
    assert value == 1
    shown = tree["facts_snapshot"]
    assert _facts_markers(source.resolve(), str(tmp_path), shown)["dataflow_impossible_defenses"]

    # Edit the file: the next scan runs the check again, which now finds nothing.
    engine.defenses = []
    gate.clear()
    source.write_text("export const a: number | null = 1;\n")
    second = scan_jobs.manager.start(tmp_path)
    assert second is not first and second.wait(60)
    again = _started(tmp_path, after=started)
    value, reason, _ = metric(second)
    assert value is None and reason == "Calculating: the data-flow check is running"
    assert _facts_markers(source.resolve(), str(tmp_path), shown) == {}  # the file changed after the old run read it
    gate.set()
    assert _wait(again).status == "done"
    value, _, tree = metric(second)
    assert value == 0 and tree["facts_snapshot"] != shown
    # The first job's tree is for the old files: its cached overlay no longer shows the old count.
    assert metric(first)[1].startswith("Checked on older source")


def test_the_check_is_marked_running_before_the_scan_reports_done(engine, monkeypatch, tmp_path):
    # The client fetches the tree the moment the scan is done; that tree must already say the check runs.
    monkeypatch.setattr(scan_jobs, "manager", scan_jobs.ScanJobManager())
    (tmp_path / "a.ts").write_text("export const a = 1;\n")
    seen = []
    real = scan_jobs.ScanJob._finish
    gate = threading.Event()
    engine.on_query = lambda: gate.wait(30)  # the check cannot end before it is looked at

    def finish(self, phase, **changes):
        seen.append((phase, checks.latest(tmp_path)))
        return real(self, phase, **changes)

    monkeypatch.setattr(scan_jobs.ScanJob, "_finish", finish)
    assert scan_jobs.manager.start(tmp_path).wait(60)
    phase, check = seen[0]
    assert phase == "complete" and check is not None and check.status == "running"
    gate.set()
    _wait(check)
