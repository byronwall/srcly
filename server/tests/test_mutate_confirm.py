"""srcly mutate with the cold runs left out (--no-confirm), and given later (--confirm): what has no verdict never reads as one."""

import json
import subprocess
import sys
from pathlib import Path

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
                                "changed": [], "left": {"unconfirmed": 0, "needs_cold": 0}}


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
