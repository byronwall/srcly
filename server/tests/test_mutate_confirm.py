"""srcly mutate with the cold runs left out (--no-confirm), and given later (--confirm): what has no verdict never reads as one."""

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app.services.mutate import command, confirm, progress, runners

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


@pytest.mark.parametrize("no_confirm", [True, False])
def test_a_guard_that_acts_is_no_survivor_because_no_test_enters_it(library, capsys, no_confirm):
    (library / "library.py").write_text("""def lend(shelf, name):
    if shelf.pop(name):
        return "reserved"
    return name


def days(limits, kind):
    if limits[kind] > 90:
        return 90
    return 7
""")
    (library / "test_library.py").write_text("""import pytest

from library import days, lend


def test_lend():
    shelf = {"atlas": None, "novel": None}
    assert lend(shelf, "atlas") == "atlas"
    assert shelf == {"novel": None}


def test_days():
    with pytest.raises(KeyError):
        days({}, "atlas")
""")
    rows = _rows(_run(capsys, ["library.py:lend", "library.py:days"], no_confirm=no_confirm))
    guards = [r for r in rows.values() if r["kind"] == "drop-guard"]
    assert [(r["outcome"], r.get("coverage")) for r in guards] == [("killed", None)] * 2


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


# --- --confirm ---------------------------------------------------------------------------------------------------------


@pytest.fixture
def no_warm(monkeypatch):
    """Turns the warm session off; a confirmation must not start one."""
    def off():
        def broken(*a, **kw):
            raise AssertionError("a warm session started")

        monkeypatch.setattr(runners, "WarmSession", type("Broken", (runners.WarmSession,), {"__init__": broken}))

    return off


@pytest.mark.parametrize("at", [ALL, "library.py:can_borrow"], ids=["several", "one"])
def test_confirming_all_of_them_gives_the_verdicts_of_a_whole_run(library, capsys, no_warm, at):
    whole = _rows(_run(capsys, at))
    first = _run(capsys, at, no_confirm=True)
    open_ = {k for k, r in _rows(first).items() if r["outcome"] in confirm.PUT_OFF}
    no_warm()
    res = _run(capsys, cmd=[], confirm_run="last")
    rows = _rows(res)
    assert rows.keys() == open_  # only they are in it
    assert {k: r["outcome"] for k, r in rows.items()} == {k: whole[k]["outcome"] for k in open_}
    assert all(r["runner"] == "cold" and r["cold"] for r in rows.values())
    assert sum(res["counts"].values()) == len(rows) and "confirmation" not in res
    assert res["confirmed"] == {"run": first["run"]["id"], "chosen": len(open_), "settled": len(open_), "gone": 0,
                                "changed": [], "unsaved": 0, "finished": True, "left": {"unconfirmed": 0, "needs_cold": 0}}


def test_the_record_then_holds_the_whole_run(library, capsys):
    whole = _run(capsys, ALL)
    first = _run(capsys, ALL, no_confirm=True)
    _run(capsys, cmd=[], confirm_run="last")
    for kw in ({}, {"no_confirm": True}):
        again = _run(capsys, cmd=[], carry_on=first["run"]["id"], **kw)
        assert again["resumed"]["reused"] == len(_rows(whole)) and again["counts"] == whole["counts"]
    with pytest.raises(SystemExit, match="nothing to confirm"):
        command.run(None, [], confirm_run=first["run"]["id"])


def test_top_takes_the_first_of_the_report_and_says_what_is_left(library, capsys):
    (library / "library.py").write_text(LIBRARY.replace("def unread(x):\n", "def unread(x):\n    name = str(x) or 'none'\n"))
    first = _run(capsys, ALL, no_confirm=True)
    want = [(symbol, mid) for mid, symbol in confirm.order(first)][:2]
    lead = {k: r["lead"] for k, r in _rows(first).items() if r["outcome"] == "unconfirmed"}
    assert all(lead[k] for k in want) and not all(lead.values())
    out = _text(capsys, None, cmd=[], confirm_run="last", top=2, receipt="r.json")
    res = json.loads((library / "r.json").read_text())
    assert set(_rows(res)) == set(want)
    left = res["confirmed"]["left"]
    assert left == {"unconfirmed": first["counts"]["unconfirmed"] - 2, "needs_cold": first["counts"]["needs-cold"]}
    assert f"Cold runs for 2 of 2 chosen mutants of {first['run']['id']}; only they are in this report." in out
    assert f"Still without a verdict there: {left['unconfirmed']} unconfirmed and {left['needs_cold']} in need of a cold run" in out
    # The next two are others: the first two have their verdict.
    assert not set(_rows(_run(capsys, cmd=[], confirm_run="last", top=2))) & set(want)


def test_needs_cold_and_id_choose(library, capsys):
    first = _rows(_run(capsys, ALL, no_confirm=True))
    res = _run(capsys, cmd=[], confirm_run="last", needs_cold=True)
    assert set(_rows(res)) == {k for k, r in first.items() if r["outcome"] == "needs-cold"}
    _, one = next(k for k, r in first.items() if r["outcome"] == "unconfirmed")
    assert [i for _, i in _rows(_run(capsys, cmd=[], confirm_run="last", ids=[one]))] == [one]
    with pytest.raises(SystemExit, match=f"{one} has its verdict"):
        command.run(None, [], confirm_run="last", ids=[one])
    with pytest.raises(SystemExit, match="no result for it"):
        command.run(None, [], confirm_run="last", ids=["m000000000000"])


def test_after_a_change_the_verdicts_are_for_the_code_as_it_is(library, capsys):
    first = _rows(_run(capsys, ALL, no_confirm=True))
    (library / "test_library.py").write_text(TESTS.replace("unread(1)", "assert [unread(n) for n in range(5)] == [0, 0, 0, 1, 1]"))
    out = _text(capsys, None, cmd=[], confirm_run="last", receipt="r.json")
    res = json.loads((library / "r.json").read_text())
    unread = {k: r["outcome"] for k, r in _rows(res).items() if k[0] == "unread"}
    assert "unconfirmed" in {first[k]["outcome"] for k in unread} and "killed" in unread.values()
    assert res["confirmed"]["changed"][0] == "test_library.py changed" and "for the code and the tests as they are now" in out
    # The record says which rows are verdicts of other tests than the run's own.
    rows = [json.loads(line) for line in Path(res["run"]["rows"]).read_text().splitlines()]
    assert {r["outcome"] for r in rows if "since" in r and r["kind"] != "control"} == {r["outcome"] for r in _rows(res).values()}
    assert all(r["since"] == ["test_library.py changed"] for r in rows if "since" in r) and not any("since" in r for r in rows[: len(first)])


def test_a_budget_leaves_the_rest_without_a_verdict(library, capsys):
    first = _run(capsys, ALL, no_confirm=True)
    res = _run(capsys, cmd=[], confirm_run="last", budget=0)
    n = sum(first["counts"][o] for o in confirm.PUT_OFF)
    assert res["confirmed"]["settled"] == 0 and sum(res["confirmed"]["left"].values()) == n
    assert set(_rows(_run(capsys, cmd=[], confirm_run="last"))) == {k for k, r in _rows(first).items() if r["outcome"] in confirm.PUT_OFF}


def test_a_mutant_you_wrote_can_be_confirmed(library, capsys):
    mine = ["library.py:    if x > 2::    if x > 3", "library.py:    if x > 2::    if x > 4"]
    first = _run(capsys, None, replaces=mine, no_confirm=True)
    assert first["counts"]["unconfirmed"] == 2
    one = _run(capsys, cmd=[], confirm_run="last", top=1)
    assert one["counts"]["survived"] == 1 == len(_rows(one))


def test_confirm_refuses_what_it_cannot_do(library, capsys):
    with pytest.raises(SystemExit, match="no run of this checkout with --no-confirm"):
        command.run(None, [], confirm_run="last")
    for kw in ({"no_confirm": True}, {"cold": True}, {"carry_on": "last"}, {"list_only": True}, {"tests": ["test_library.py"]}):
        with pytest.raises(SystemExit, match="--confirm runs a recorded run's mutants"):
            command.run(None, [], confirm_run="last", **kw)
    with pytest.raises(SystemExit, match="choose the mutants of --confirm"):
        command.run("library.py:fine", PYTEST, top=3)


# --- pytest's cache ----------------------------------------------------------------------------------------------------


def test_no_cold_run_skips_a_test_because_of_what_another_mutant_failed(library, capsys):
    """With ``--lf`` the run after a kill has only the test that failed: a mutant that another test kills would survive."""
    (library / "library.py").write_text("def fine(days):\n    if days < 1:\n        return 0\n    return days\n")
    (library / "test_library.py").write_text("from library import fine\n\n\ndef test_none():\n    assert fine(0) == 0\n\n\n"
                                             "def test_days():\n    assert fine(1) == 1\n\n\ndef test_more():\n    assert fine(9) == 9\n")
    cmd = [sys.executable, "-m", "pytest", "-q"]
    want = {k: r["outcome"] for k, r in _rows(_run(capsys, "library.py:fine", jobs=1)).items()}
    (library / "pytest.ini").write_text("[pytest]\naddopts = --lf\n")
    rows = _rows(_run(capsys, "library.py:fine", cmd=cmd, cold=True, jobs=1))
    assert {k: r["outcome"] for k, r in rows.items()} == want
    first = {r["failed"][0] for r in rows.values() if r["failed"]}
    assert len(first) > 1  # no one test kills them all


def test_the_cache_folder_is_left_alone_when_the_plugin_is_off(library, capsys):
    (library / "pytest.ini").write_text("[pytest]\naddopts = -p no:cacheprovider --strict-config\n")
    res = _run(capsys, "library.py:fine", cmd=[sys.executable, "-m", "pytest", "-q"], cold=True, limit=1)
    assert "na" not in res and res["control"]["outcome"] == "killed"


# --- cold runs side by side --------------------------------------------------------------------------------------------


@pytest.fixture
def beside(monkeypatch):
    """Every cold run, as (how many ran then, whether the file held a mutant), and a hook that can answer for it."""
    monkeypatch.setattr(command, "_worth_copies", lambda n, jobs, each, copy_s: min(n, jobs) > 1)
    monkeypatch.setattr(command, "PAYS", 0)
    lock, state = threading.Lock(), type("State", (), {"live": 0, "seen": [], "limits": [], "secs": [], "answer": staticmethod(lambda live, mutated: None)})()
    run = runners.Cold.run

    def watched(self, *a, **kw):
        mutated = (self.cwd / "library.py").read_text() != LIBRARY
        t = time.perf_counter()
        with lock:
            state.live += 1
        try:
            time.sleep(0.1)  # the others start
            live = state.live
            state.seen.append((live, mutated))
            state.limits.append(a[0])
            if got := state.answer(live, mutated):
                self.ran, self.failed, self.crash = None, [], {"signal": "SIGSEGV", "exit": -11, "test": "", "output": []}
                return got
            return run(self, *a, **kw)
        finally:
            state.secs.append(time.perf_counter() - t)
            with lock:
                state.live -= 1

    monkeypatch.setattr(runners.Cold, "run", watched)
    return state


FEW = 4  # mutants: each cold run takes a second on a busy machine


def _verdicts(res) -> dict:
    return {k: r["outcome"] for k, r in _rows(res).items()}


@pytest.mark.parametrize("at, limit", [(ALL[:2], 2), ("library.py:fine", FEW)], ids=["several", "one"])
def test_cold_mutants_run_side_by_side_with_the_same_verdicts(library, capsys, beside, at, limit):
    want = _verdicts(_run(capsys, at, limit=limit))
    beside.seen.clear()
    res = _run(capsys, at, cold=True, jobs=3, limit=limit)
    assert res["runner"] == "cold" and res["cold_jobs"] == 3 and _verdicts(res) == want
    assert max(live for live, mutated in beside.seen if mutated) > 1
    beside.seen.clear()
    res = _run(capsys, at, cold=True, jobs=1, limit=limit)
    assert "cold_jobs" not in res and _verdicts(res) == want and max(live for live, _ in beside.seen) == 1


def test_a_crash_beside_others_is_tried_again_alone(library, capsys, beside):
    want = _verdicts(_run(capsys, "library.py:fine", limit=FEW))
    beside.answer = lambda live, mutated: ("crashed", "died", 0) if mutated and live > 1 else None
    res = _run(capsys, "library.py:fine", cold=True, jobs=3, limit=FEW)
    assert _verdicts(res) == want and res["cold_jobs"] == 3
    assert not any("crash" in r for r in _rows(res).values())


def test_a_kill_that_no_test_confirmed_beside_others_is_tried_again_alone(library, capsys, beside, monkeypatch):
    want = _verdicts(_run(capsys, "library.py:fine", limit=FEW))
    kills = list(want.values()).count("killed")
    assert kills
    run, singles = runners.Cold.run, []

    def crashes_once(self, *a, **kw):
        if isinstance(kw.get("only"), str) and (self.cwd / "library.py").read_text() != LIBRARY:
            singles.append(kw["only"])
            if len(singles) == 2:  # the first is the control's, the second the mutant's, beside others
                self.ran, self.failed, self.crash = None, [], {"signal": "SIGSEGV", "exit": -11, "test": "", "output": []}
                return "crashed", "died", 0
        return run(self, *a, **kw)

    monkeypatch.setattr(runners.Cold, "run", crashes_once)
    res = _run(capsys, "library.py:fine", cold=True, jobs=3, limit=FEW)
    assert res["cold_jobs"] == 3 and len(singles) == 1 + kills + 1 and _verdicts(res) == want


def test_mutants_that_hang_wait_together_with_more_time(library, capsys, beside):
    def hangs(live, mutated):
        if live > 1 and not mutated:
            time.sleep(2 * beside.secs[0])  # the tests are slower beside each other than the baseline was, however busy the machine is
        # The control and the run of its test alone come first, then each mutant.
        return ("timeout", "ran past it", 0) if mutated and sum(m for _, m in beside.seen) > 2 else None

    beside.answer = hangs
    res = _run(capsys, "library.py:fine", cold=True, jobs=3, limit=3)
    assert set(_verdicts(res).values()) == {"timeout"} and res["cold_jobs"] == 3
    limits = [limit for (_, mutated), limit in zip(beside.seen, beside.limits) if mutated]
    assert len(limits) == 2 + 3 + 3  # each mutant once, and once more
    assert limits[0] == min(limits) and limits[2] == limits[3] == limits[4] > limits[0]
    assert limits[5:] == [2 * limits[2]] * 3 and max(live for live, mutated in beside.seen[-3:] if mutated) > 1


def test_tests_that_collide_run_one_at_a_time(library, capsys, beside):
    want = _verdicts(_run(capsys, "library.py:fine", limit=FEW))
    beside.seen.clear()
    beside.answer = lambda live, mutated: ("killed", "the port is taken", 0) if live > 1 else None
    res = _run(capsys, "library.py:fine", cold=True, jobs=3, limit=FEW)
    assert _verdicts(res) == want and "cold_jobs" not in res
    assert max(live for live, mutated in beside.seen if mutated) == 1
    assert sum("the tests fail when 3 copies run at once (killed: the port is taken)" in n for n in res["notes"]) == 1


def test_tests_that_start_to_collide_have_their_kills_run_again_alone(library, capsys, beside):
    want = _verdicts(_run(capsys, "library.py:fine", limit=FEW))
    beside.seen.clear()

    def answer(live, mutated):
        met = any(m and n > 1 for n, m in beside.seen[:-1])  # the unmutated runs before the mutants still pass
        return ("killed", "the port is taken", 0) if live > 1 and (mutated or met) else None

    beside.answer = answer
    res = _run(capsys, "library.py:fine", cold=True, jobs=3, limit=FEW)
    assert _verdicts(res) == want and "survived" in want.values()
    assert any("ran again alone, and the rest one at a time" in n for n in res["notes"])


def test_copies_that_are_no_faster_are_not_used(library, capsys, beside, monkeypatch):
    monkeypatch.setattr(command, "PAYS", 1e9)
    res = _run(capsys, "library.py:fine", cold=True, jobs=3, limit=FEW)
    assert "cold_jobs" not in res and any("3 copies at once are no faster" in n for n in res["notes"])
    assert max(live for live, mutated in beside.seen if mutated) == 1


def test_a_short_run_goes_one_at_a_time_and_tries_nothing_beside_it(library, capsys, beside, monkeypatch):
    monkeypatch.setattr(command, "_worth_copies", lambda *a: False)
    unchanged = []
    for jobs in (1, 3):
        beside.seen.clear()
        res = _run(capsys, "library.py:fine", cold=True, jobs=jobs, limit=FEW)
        assert "cold_jobs" not in res and res["notes"] == []
        unchanged.append(sum(not mutated for _, mutated in beside.seen))
    assert unchanged == [3, 3]  # the baseline, the check that the control's kill stands, and the one after the last mutant


def test_the_controls_run_side_by_side_when_the_mutants_after_them_will(library, capsys, monkeypatch):
    asked = []
    monkeypatch.setattr(command, "_worth_copies", lambda n, *a: asked.append(n))
    res = _run(capsys, ALL[:2], cold=True, jobs=3, limit=1)
    assert asked[0] == 2 * 2 == sum(len(f["rows"]) for f in res["functions"])  # a control and a mutant in each function


def test_copies_are_made_when_they_pay():
    assert command._worth_copies(200, 8, 0.5, 1.5) and command._worth_copies(12, 4, 20, 2)
    assert not command._worth_copies(5, 8, 0.3, 1.5) and not command._worth_copies(200, 1, 0.5, 0.1)


# --- what may not turn into a wrong verdict ---------------------------------------------------------------------

def _tests(library, text):
    (library / "test_library.py").write_text("from library import can_borrow, fine, unread\n" + text)


@pytest.mark.parametrize("end", ["time.sleep(60)", "os.abort()"], ids=["hangs", "crashes"])
def test_a_test_that_hangs_or_crashes_alone_did_not_pass_alone(library, capsys, end):
    _tests(library, f"""import os, time
seen = []


def test_first():
    seen.append(1)


def test_fine():
    if fine(4, False) != 8 and not seen:
        {end}
    assert fine(4, False) == 8
""")
    res = _run(capsys, cold=True, replaces=["library.py:days * 2::days * 3"], timeout=4)
    row, = _rows(res).values()
    assert row["outcome"] == "not-a-kill" and row["no_answer"] == ["test_library.py::test_fine"]
    assert ("ran past 4 s" if "sleep" in end else "SIGABRT") in row["why"] and "not fail" not in row["why"]


def test_another_test_that_fails_alone_still_carries_the_kill(library, capsys):
    _tests(library, """import time
seen = []


def test_first():
    seen.append(1)


def test_fine():
    if fine(4, False) != 8 and not seen:
        time.sleep(60)
    assert fine(4, False) == 8


def test_fine_too():
    assert fine(5, False) == 10
""")
    row, = _rows(_run(capsys, cold=True, replaces=["library.py:days * 2::days * 3"], timeout=4)).values()
    assert row["outcome"] == "killed" and row["failed"] == ["test_library.py::test_fine_too"]
    assert row["no_answer"] == ["test_library.py::test_fine"] and "passed_over" not in row


def test_a_kill_whose_check_never_ran_is_not_one(library, capsys, monkeypatch):
    run = runners.Cold.run

    def full(self, *a, **kw):
        if kw.get("only") and (self.cwd / "library.py").read_text() == LIBRARY:
            return "not-run", "the disk is full", 0
        return run(self, *a, **kw)

    res = _run(capsys, cold=True, replaces=["library.py:days * 2::days * 3"])
    assert set(_verdicts(res).values()) == {"killed"}
    monkeypatch.setattr(runners.Cold, "run", full)
    res = _run(capsys, cold=True, replaces=["library.py:days * 2::days * 3"])
    assert res["control"]["outcome"] == "not-run" and res["control"]["why"] == "the disk is full"


def test_when_tests_collide_a_survivor_runs_again_too(library, capsys, beside):
    want = _verdicts(_run(capsys, "library.py:fine", limit=FEW))
    assert "killed" in want.values()
    beside.seen.clear()

    def shared_cache(live, mutated):
        if live > 1 and mutated:
            return "survived", "1 passed", 1
        if live > 1 and any(m and n > 1 for n, m in beside.seen):
            return "killed", "the cache is stale", 0

    beside.answer = shared_cache
    assert _verdicts(_run(capsys, "library.py:fine", cold=True, jobs=3, limit=FEW)) == want


def test_a_mutant_past_the_limit_beside_others_gets_its_verdict_alone(library, capsys, beside):
    def slow(live, mutated):
        if live > 1:
            time.sleep(2.5)
            return ("survived", "3 passed", 3) if mutated else None
        return ("timeout", "ran past 2 s", 0) if mutated and sum(m for _, m in beside.seen) > 2 else None

    beside.answer = slow
    res = _run(capsys, "library.py:fine", cold=True, jobs=3, limit=3, timeout=2)
    assert set(_verdicts(res).values()) == {"timeout"}


def test_a_stopped_run_leaves_nothing_for_the_next_mutant_beside_others(library, capsys, beside):
    _tests(library, """import time
from pathlib import Path


def test_fine():
    assert not Path("lock").exists(), "locked"
    Path("lock").touch()
    if fine(4, False) != 8:
        time.sleep(60)
    Path("lock").unlink()


def test_member():
    fine(4, True)
""")
    res = _run(capsys, cold=True, jobs=2, timeout=5,
               replaces=["library.py:days * 2::days * 3", "library.py:days * 2::days * 4", "library.py:days < 1::days < 2",
                         "library.py:return days\n::return days + 1\n"])
    assert sorted(_verdicts(res).values()) == ["survived", "survived", "timeout", "timeout"]
    assert res["cold_jobs"] == 2 and not any("beside each other" in n for n in res["notes"])


def test_each_write_in_a_copy_is_later_than_the_one_before(library, capsys, beside):
    at = {}
    beside.answer = lambda live, mutated: None
    run = runners.Cold.run

    def watched(self, *a, **kw):
        at.setdefault(self.cwd, []).append(int((self.cwd / "library.py").stat().st_mtime))
        return run(self, *a, **kw)

    runners.Cold.run, before = watched, runners.Cold.run
    try:
        _run(capsys, "library.py:fine", cold=True, jobs=1, limit=6)
    finally:
        runners.Cold.run = before
    times, = at.values()
    assert times[1:] == sorted(set(times[1:]))  # each run follows a write, but the baseline


def test_the_pytest_cache_is_empty_without_the_plugin_too(library, capsys):
    (library / "pytest.ini").write_text("[pytest]\naddopts = --lf\n")
    _tests(library, """

def test_two():
    assert fine(4, False) != 12


def test_three():
    assert fine(4, False) != 16
""")
    cmd = ["env", "PYTHONPATH=.", sys.executable, "-m", "pytest", "-q"]
    res = _run(capsys, cmd=cmd, cold=True, jobs=1, replaces=["library.py:days * 2::days * 3", "library.py:days * 2::days * 4"])
    assert set(_verdicts(res).values()) == {"killed"}


def test_an_error_in_one_copy_stops_the_others_at_once(library, capsys, beside):
    def breaks(live, mutated):
        if mutated and live > 1:
            if sum(m and n > 1 for n, m in beside.seen) == 2:
                raise RuntimeError("the disk is gone")

    beside.answer = breaks
    t = time.monotonic()
    with pytest.raises(RuntimeError, match="disk is gone"):
        _run(capsys, cold=True, jobs=2, timeout=30, replaces=[f"library.py:days * 2::__import__('time').sleep({n})" for n in (60, 61)])
    assert time.monotonic() - t < 20


# --- what a confirmation runs, and what it says it did ----------------------------------------------------------

def _saved(capsys, at=None, **kw) -> str:
    return _run(capsys, at, no_confirm=True, **kw)["run"]["id"]


def test_a_confirmation_runs_the_tests_of_that_run(library, capsys):
    _tests(library, "\n\ndef test_fine():\n    fine(4, False)\n")
    (library / "fees.py").write_text("def fee(n):\n    return n + 1\n")
    (library / "test_fees.py").write_text("""from pathlib import Path

from fees import fee


def test_fee():
    fee(1)
    code = {}
    exec(Path("library.py").read_text(), code)
    assert code["fine"](4, False) == 8
""")
    res = _run(capsys, within=["library.py", "fees.py"], no_confirm=True)
    mid = next(r["id"] for (fn, _), r in _rows(res).items() if fn.startswith("fine@") and (r["line"], r["old"]) == (9, "2"))
    now = _run(capsys, cmd=[], confirm_run="last", ids=[mid])
    assert sorted(now["tests"]) == ["test_fees.py", "test_library.py"] and set(_verdicts(now).values()) == {"killed"}


def test_an_id_of_another_function_now_is_gone(library, capsys):
    (library / "library.py").write_text("def retail():\n    return 1 + 2\n\n\ndef wholesale():\n    return 3 + 4\n")
    (library / "test_library.py").write_text("import library\n\n\ndef test_prices():\n    library.retail(), library.wholesale()\n")
    res = _run(capsys, within=["library.py"], no_confirm=True)
    mid = next(i for fn, i in _rows(res) if fn.startswith("retail@"))
    text = (library / "library.py").read_text()
    (library / "library.py").write_text(text.replace("retail", "x").replace("wholesale", "retail").replace("x", "wholesale"))
    now = _run(capsys, cmd=[], confirm_run="last", ids=[mid])
    assert now["confirmed"]["gone"] == 1 and now["confirmed"]["settled"] == 0 and _rows(now) == {}


def test_top_counts_a_shared_constant_once_for_each_function(library, capsys):
    (library / "library.py").write_text("LIMIT = 3\n\n\ndef most():\n    return LIMIT\n\n\ndef least():\n    return -LIMIT\n")
    (library / "test_library.py").write_text("import library\n\n\ndef test_limits():\n    library.most(), library.least()\n")
    res = _run(capsys, within=["library.py"], no_confirm=True)
    shared = {i for _, i in _rows(res) if sum(i == j for _, j in _rows(res)) == 2}
    assert shared
    now = _run(capsys, cmd=[], confirm_run="last", top=1, needs_cold=True)
    assert len(_rows(now)) == now["confirmed"]["chosen"] == now["confirmed"]["settled"] == 1


def test_top_follows_the_statements_as_the_report_groups_them(library, capsys):
    (library / "library.py").write_text("def price():\n    return 1 + 2\n\n\ndef fee():\n    return 3\n")
    (library / "test_library.py").write_text("import library\n\n\ndef test_prices():\n    library.price(), library.fee()\n")
    text = _text(capsys, None, replaces=["library.py:1::4", "library.py:3::6", "library.py:2::5"], no_confirm=True)
    listed = re.findall(r"^  .*\[(m[0-9a-f]+)\]$", text, re.M)
    assert len(listed) == 3
    now = _run(capsys, cmd=[], confirm_run="last", top=2)
    assert {i for _, i in _rows(now)} == set(listed[:2])


def test_a_verdict_that_could_not_be_saved_is_not_settled(library, capsys, monkeypatch):
    _saved(capsys, "library.py:can_borrow")

    def full(self):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(progress.Progress, "_save", full)
    now = _run(capsys, cmd=[], confirm_run="last")
    assert now["confirmed"]["settled"] == 0 and now["confirmed"]["unsaved"] == now["confirmed"]["chosen"] > 0
    assert sum(now["confirmed"]["left"].values()) == now["confirmed"]["chosen"]


def test_a_run_that_was_cut_short_has_mutants_without_a_verdict(library, capsys, monkeypatch):
    parts = iter([FEW])

    def part(self, jobs):
        if n := next(parts, None):
            return n
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(progress.Progress, "_part", part)
        with pytest.raises(KeyboardInterrupt):
            command.run("library.py:fine", PYTEST, no_confirm=True)
    capsys.readouterr()
    text = _text(capsys, None, cmd=[], confirm_run="last")
    assert "Every mutant" not in text and "stopped before" in text and "--resume" in text


def test_two_confirmations_of_a_run_do_not_go_at_once(library, capsys, monkeypatch):
    run_id = _saved(capsys, "library.py:can_borrow")
    said, run = [], runners.Cold.run

    def second(self, *a, **kw):
        if not said:
            said.append(subprocess.run([sys.executable, "-c", "import sys; from app.cli import main; main()", "mutate", "--confirm", run_id],
                                       capture_output=True, text=True, timeout=60,
                                       env=os.environ | {"PYTHONPATH": str(Path(command.__file__).parents[3])}))
        return run(self, *a, **kw)

    monkeypatch.setattr(runners.Cold, "run", second)
    _run(capsys, cmd=[], confirm_run=run_id)
    assert said[0].returncode != 0 and "still running" in said[0].stderr


@pytest.mark.parametrize("filled", ["during", "after"])
@pytest.mark.parametrize("nth", range(4, 12))
def test_the_run_stops_with_its_results_whichever_cold_run_the_disk_fills_up_in(tmp_path, monkeypatch, capsys, nth, filled):
    # Two tests see each other's leftovers, so the runs are: every test, a failing test alone, and the checks between them.
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    top = tmp_path / "shop"
    top.mkdir()
    monkeypatch.chdir(top)
    (top / "shop.py").write_text("def price(n):\n    if n > 3:\n        return 7\n    return n\n")
    (top / "test_shop.py").write_text("from shop import price\n\n\ndef test_few():\n    assert price(2) == 2\n\n\n"
                                      "def test_many():\n    assert price(9) == 7\n")
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "add", "-A"], check=True)
    real, calls = runners.Cold.run, []

    def run(self, timeout, **kw):
        calls.append(1)
        if len(calls) == nth and filled == "during":
            self.stopped = True
            return "not-run", runners.disk_why(), 0  # as ``run`` says it; the disk has room again at once
        got = real(self, timeout, **kw)
        if len(calls) == nth:
            monkeypatch.setattr(runners, "floor", 1 << 62)
        return got

    monkeypatch.setattr(runners.Cold, "run", run)
    command.run("shop.py:price", PYTEST, tests=["test_shop.py"], cold=True, jobs=1, fmt="json")
    res = json.loads(capsys.readouterr().out)
    rows = [r["outcome"] for r in res["rows"]]
    # A run that ends at once never looks at the disk, so the mutant may still get its two checks; no later one starts.
    assert res["end"]["reason"] == res["unfinished"]["reason"] == "disk" and len(calls) <= nth + 2
    assert rows[-1] == "not-run" and set(rows) <= {"killed", "survived", "not-run"}
    assert rows[0] == ("not-run" if (nth, filled) == (4, "during") else "killed")  # the 4th checks the control's kill


def test_a_mutant_whose_runs_alone_the_disk_ended_has_no_verdict(tmp_path, monkeypatch, capsys):
    # Its first failing test hangs alone, and the check before the next one finds no room.
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    top = tmp_path / "shop"
    top.mkdir()
    monkeypatch.chdir(top)
    (top / "shop.py").write_text("def price(n):\n    return n\n")
    (top / "test_shop.py").write_text("from shop import price\n\n\ndef test_few():\n    assert price(2) == 2\n\n\n"
                                      "def test_many():\n    assert price(9) == 9\n")
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "add", "-A"], check=True)
    real, alone = runners.Cold.run, []

    def run(self, timeout, only=None, **kw):
        mutated = "return None" in (self.cwd / "shop.py").read_text()
        if mutated and only:
            alone.append(only)
            self.stopped = True
            return "timeout", "ran past 5 s", 0
        if alone:
            self.stopped = True
            return "not-run", runners.disk_why(), 0
        return real(self, timeout, only=only, **kw)

    monkeypatch.setattr(runners.Cold, "run", run)
    command.run(None, PYTEST, replaces=["shop.py:return n::return None"], tests=["test_shop.py"], cold=True, jobs=1, fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert alone == ["test_shop.py::test_few"]
    assert res["rows"][-1]["outcome"] == "not-run" and res["unfinished"]["reason"] == "disk"


def test_a_full_disk_during_the_last_mutant_leaves_the_run_unfinished(library, capsys, monkeypatch):
    wait = runners.Cold._wait
    monkeypatch.setattr(runners.Cold, "_wait", lambda self, *a: runners.disk_why() if "days * 3" in (self.cwd / "library.py").read_text()
                        else wait(self, *a))
    res = _run(capsys, cold=True, replaces=["library.py:days * 2::days * 3"], jobs=1)
    assert res["unfinished"]["reason"] == res["end"]["reason"] == "disk" and res["unfinished"]["mutants"] == 1
