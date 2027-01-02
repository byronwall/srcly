"""A cold run that goes past its limit after a test has failed: the failure counts, as it does in any cold kill."""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from app.services.mutate import command, runners, undo

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
SHELF = '''def room(books, size):
    left = size
    for _ in range(books):
        left -= 1
    return left
'''
WAIT = '''import time
from pathlib import Path

import shelf


def wait():
    if shelf.room(3, 10) != 7:
        time.sleep(120)


'''
FAILS_THEN_HANGS = WAIT + '''def test_room():
    assert shelf.room(3, 10) == 7


def test_waits_for_room():
    wait()
'''
# The second test fails only after the first one, and the third one hangs.
NEEDS_THE_FIRST = WAIT + '''SEEN = []


def test_first():
    SEEN.append(shelf.room(3, 10))


def test_second():
    assert SEEN in ([], [7])


def test_waits_for_room():
    wait()
'''
# The one that hangs also leaves a file behind, with which every test fails.
LEAVES_A_LOCK = NEEDS_THE_FIRST.replace("def test_second():\n", "def test_second():\n    assert not Path('lock').exists()\n").replace(
    "    wait()\n", "    Path('lock').touch()\n    wait()\n    Path('lock').unlink()\n")


@pytest.fixture
def shelf(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    top = tmp_path / "library"
    top.mkdir()
    monkeypatch.chdir(top)
    monkeypatch.setattr(command, "MIN_LIMIT", 3.0)
    run, runs = runners.Cold.run, []

    def watched(self, timeout, only=None, stall=None):
        mutated = (self.cwd / "shelf.py").read_text() != SHELF
        got = run(self, timeout, only, stall)
        runs.append((mutated, only, got[0], got[1]))
        return got

    monkeypatch.setattr(runners.Cold, "run", watched)

    def go(tests: str, **kw) -> tuple[dict, list]:
        (top / "shelf.py").write_text(SHELF)
        (top / "test_shelf.py").write_text(tests)
        subprocess.run(["git", "init", "-q"], check=True)
        subprocess.run(["git", "add", "-A"], check=True)
        command.run("shelf.py:room", PYTEST, tests=["test_shelf.py"], fmt="json", cold=True, **{"jobs": 1, "limit": 3, **kw})
        return json.loads(capsys.readouterr().out), runs

    return go


@pytest.mark.parametrize("jobs", [1, 3])
def test_a_test_that_failed_before_another_hung_kills_the_mutant(shelf, monkeypatch, jobs):
    monkeypatch.setattr(command, "_worth_copies", lambda n, jobs, each, copy_s: min(n, jobs) > 1)
    monkeypatch.setattr(command, "PAYS", 0)
    res, runs = shelf(FAILS_THEN_HANGS, jobs=jobs)
    rows = [r for r in res["rows"] if "ran past" in r["why"]]
    assert rows and res["counts"]["timeout"] == 0, res["rows"]
    for r in rows:
        assert r["outcome"] == "killed" and r["failed"] == ["test_shelf.py::test_room"] and r["alone"] == "fails"
        assert r["why"].startswith("FAILED test_shelf.py::test_room (the tests then ran past ")
        assert r["kind"] == "control" or r["strength"] == "strong" and r["evidence"][0]["test"] == r["failed"][0]
    # No mutant waits twice: each run of all the tests that was stopped is another mutant's.
    assert sum(mutated and only is None and "ran past" in why for mutated, only, _, why in runs) == len(rows)
    assert not any("first_try" in r for r in res["rows"])


@pytest.mark.parametrize("tests", [NEEDS_THE_FIRST, LEAVES_A_LOCK], ids=["order", "lock"])
def test_a_failure_that_does_not_hold_alone_leaves_a_timeout(shelf, tests):
    res, _ = shelf(tests)
    rows = [r for r in res["rows"] if r["kind"] != "control" and "ran past" in r["why"]]
    assert rows
    for r in rows:
        assert r["outcome"] == "timeout" and r["failed"] == [] and "evidence" not in r and "passed_over" not in r, r
        assert "first_try" in r  # so it was tried once more, as any timeout is


def test_a_hang_with_no_failure_before_it_is_a_timeout(shelf):
    res, _ = shelf(WAIT + "def test_waits_for_room():\n    wait()\n")
    assert res["counts"]["timeout"] and not any(r["failed"] for r in res["rows"] if r["outcome"] == "timeout")


def test_undo_compares_no_list_of_failures_that_was_cut_short(tmp_path):
    (tmp_path / "shelf.py").write_text(SHELF.replace("left -= 1", "left -= 2"))
    (tmp_path / "test_shelf.py").write_text(FAILS_THEN_HANGS)
    (tmp_path / "scratch").mkdir()
    box = SimpleNamespace(ccwd=tmp_path, copy=tmp_path, cmd=PYTEST, scratch=tmp_path / "scratch", env=dict(os.environ))
    got = undo.Bench.run(SimpleNamespace(box=box, top=tmp_path, run_dir=tmp_path), ["test_shelf.py"], 4.0)
    assert (got.outcome, got.why, got.failed) == ("timeout", "ran past 4 s", {})
