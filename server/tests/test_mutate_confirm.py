"""srcly mutate with the cold runs left out (--no-confirm): what has no verdict never reads as one."""

import json
import subprocess
import sys

import pytest

from app.services.mutate import command, confirm, runners

LIBRARY = '''\
LIMIT = 3


def fine(days, member):
    if days < 1:
        return 0
    if member:
        return days
    return days * 2


def can_borrow(held):
    if held < LIMIT:
        return True
    return False


def unread(x):
    if x > 2:
        return 1
    return 0
'''

TESTS = '''\
from library import can_borrow, fine, unread


def test_fine():
    assert fine(0, True) == 0
    assert fine(4, True) == 4
    assert fine(4, False) == 8


def test_borrow():
    assert can_borrow(1) and not can_borrow(7)


def test_unread():
    unread(1)
'''

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
ALL = ["library.py:fine", "library.py:can_borrow", "library.py:unread"]


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    root = tmp_path / "library"
    root.mkdir()
    (root / "library.py").write_text(LIBRARY)
    (root / "test_library.py").write_text(TESTS)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    monkeypatch.chdir(root)
    return root


@pytest.fixture
def cold_runs(monkeypatch):
    """The cold runs with a mutant on disk: the file's text in each."""
    seen = []
    run = runners.Cold.run

    def watched(self, *a, **kw):
        text = (self.cwd / "library.py").read_text()
        if text != (LIBRARY):
            seen.append(text)
        return run(self, *a, **kw)

    monkeypatch.setattr(runners.Cold, "run", watched)
    return seen


def _run(capsys, at=None, cmd=PYTEST, **kw) -> dict:
    command.run(at, cmd, fmt="json", **kw)
    return json.loads(capsys.readouterr().out)


def _rows(res) -> dict:
    return {(f["symbol"], r["id"]): r for f in res.get("functions", [res]) for r in f.get("rows", []) if r["kind"] != "control"}


def _text(capsys, at, **kw) -> str:
    command.run(at, kw.pop("cmd", PYTEST), **kw)
    return capsys.readouterr().out


@pytest.mark.parametrize("at", [ALL, "library.py:can_borrow"], ids=["several", "one"])
def test_every_mutant_keeps_its_verdict_or_says_it_has_none(library, capsys, cold_runs, at):
    whole = _rows(_run(capsys, at))
    assert any(r["runner"] == "cold" for r in whole.values()) and cold_runs
    cold_runs.clear()
    res = _run(capsys, at, no_confirm=True)
    rows = _rows(res)
    assert cold_runs == []  # no mutant ran cold
    assert rows.keys() == whole.keys() and sum(res["counts"].values()) == len(rows)
    for k, r in rows.items():
        if r["outcome"] in confirm.PUT_OFF:
            assert whole[k]["runner"] == "cold" and r["runner"] is None and r["failed"] == []
            assert (r["outcome"] == "unconfirmed") == (r.get("warm") == "survived")
        else:
            assert r["outcome"] == whole[k]["outcome"] and whole[k]["runner"] == "warm"
    assert res["counts"]["unconfirmed"] > 0 and res["counts"]["survived"] == res["leads"] == (3 if at is ALL else 0)  # no test reaches unread's `return 1`
    assert res["confirmation"]["unconfirmed"] == res["counts"]["unconfirmed"]


def test_a_mutant_the_session_refuses_needs_a_cold_run_and_says_why(library, capsys):
    res = _run(capsys, "library.py:can_borrow", no_confirm=True)
    refused = [r for r in _rows(res).values() if r["outcome"] == "needs-cold"]
    assert refused and len(refused) == res["confirmation"]["needs_cold"]
    assert all("module-level" in r["why"] and "warm" not in r for r in refused)
    assert not any("ran cold" in n for n in res["notes"])


def test_the_report_never_calls_an_unconfirmed_mutant_a_survivor(library, capsys):
    (library / "library.py").write_text(LIBRARY + "\n\ndef never(x):\n    if x:\n        return 1\n    return 0\n")
    (library / "test_library.py").write_text(TESTS + "\n\ndef test_never():\n    from library import never\n    assert never(1) == 1\n")
    out = _text(capsys, [*ALL, "library.py:never"], no_confirm=True)
    count = next(x for x in out.splitlines() if x.startswith(tuple("0123456789")) and " killed, " in x)
    assert "unconfirmed (passed in memory)" in count and "in need of a cold run" in count
    assert "No verdict yet on" in out and "They are not counted as survived" in out
    assert "Passed in memory, not confirmed, in" in out
    assert "no cold run of a mutant (--no-confirm)" in out and "cold runs 0 s" not in out
    assert "the cold verdict stands" not in out and "ran cold" not in out


def test_a_survivor_no_test_reaches_is_still_one_and_says_so(library, capsys):
    (library / "test_library.py").write_text(TESTS.replace("    assert fine(4, False) == 8\n", ""))
    out = _text(capsys, "library.py:fine", no_confirm=True)
    res = _run(capsys, "library.py:fine", no_confirm=True)
    assert res["counts"]["survived"] > 0
    assert all(r["coverage"] == "none" for r in _rows(res).values() if r["outcome"] == "survived")
    if "confirmation" in res:
        assert "survived (no test reaches them)" in out


def test_the_default_run_has_none_of_this(library, capsys):
    res = _run(capsys, ALL)
    assert res["counts"]["unconfirmed"] == res["counts"]["needs-cold"] == 0
    assert "confirmation" not in res and "no_confirm" not in res and res["counts"]["survived"] > 0
    assert "nconfirmed" not in _text(capsys, ALL)


def test_unconfirmed_mutants_have_an_order_of_their_own(library, capsys):
    rows = _rows(_run(capsys, "library.py:unread", no_confirm=True)).values()
    ranks = sorted(r["rank"] for r in rows if r["outcome"] == "unconfirmed")
    assert ranks == list(range(1, len(ranks) + 1)) and ranks
    assert not any("rank" in r for r in rows if r["outcome"] == "needs-cold")


def test_resume_gives_the_mutants_without_a_cold_run_their_verdict(library, capsys):
    whole = _run(capsys, ALL)
    first = _run(capsys, ALL, no_confirm=True)
    left = sum(first["counts"][o] for o in confirm.PUT_OFF)
    same = _run(capsys, cmd=[], carry_on=first["run"]["id"], no_confirm=True)
    assert same["resumed"]["reused"] == len(_rows(first)) and same["counts"] == first["counts"]
    again = _run(capsys, cmd=[], carry_on=first["run"]["id"])
    assert again["resumed"]["unconfirmed"] == left and again["resumed"]["reused"] == len(_rows(first)) - left
    assert again["counts"] == whole["counts"] and "confirmation" not in again


def test_without_a_warm_runner_every_mutant_needs_a_cold_run(library, capsys, cold_runs, monkeypatch):
    def broken(*a, **kw):
        raise runners.WarmError("made to fail")

    monkeypatch.setattr(runners, "WarmSession", type("Broken", (runners.WarmSession,), {"__init__": broken}))
    res = _run(capsys, "library.py:fine", no_confirm=True)
    assert res["counts"]["needs-cold"] == len(_rows(res)) > 0
    assert len(cold_runs) <= 2  # the control and its run alone


def test_a_mutant_that_may_hang_names_the_test_and_is_no_timeout():
    row = {"outcome": "", "warm": "timeout", "hung": "test_library.py::test_fine", "failed": []}
    confirm.put_off(row)
    assert (row["outcome"], row["why"]) == ("needs-cold", "it may hang: in memory it was stopped in test_library.py::test_fine")


def test_a_lost_outcome_stops_the_run():
    with pytest.raises(RuntimeError, match="no count has"):
        command._finish({"rows": [{"kind": "negate", "outcome": "new-word"}]}, "json")


def test_it_refuses_what_has_no_memory_run(library):
    for kw in ({"cold": True}, {"replay": "m0"}, {"undo": True}):
        with pytest.raises(SystemExit, match="--no-confirm"):
            command.run(None if "cold" not in kw else "library.py:fine", PYTEST, no_confirm=True, **kw)
