"""srcly mutate tries a mutant again when its only cold run timed out: the machine may have stalled."""

import json
import subprocess
import sys

import pytest

from app.services.mutate import command, runners

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
CART = '''def label(n):
    return "big" if n > 10 else "small"


def left(n):
    while n > 0:
        n -= 1
    return n
'''
# A cold run of changed code stalls the first time, as on a busy machine; with {always}, every time.
TESTS = '''import hashlib
import pathlib
import sys
import time

import cart

CODE = pathlib.Path(cart.__file__).read_text()
SEEN = pathlib.Path({seen!r}) / hashlib.md5(CODE.encode()).hexdigest()


def test_label():
    if CODE != {code!r} and "warm_pytest" not in sys.argv[0]:
        first = not SEEN.exists()
        SEEN.touch()
        if first or {always}:
            time.sleep(120)
    assert cart.label(20) == "big" and cart.label(3) == "small"
'''


@pytest.fixture
def cart(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    shop, seen = tmp_path / "shop", tmp_path / "seen"
    shop.mkdir()
    seen.mkdir()
    monkeypatch.chdir(shop)
    monkeypatch.setattr(command, "MIN_LIMIT", 2.0)

    def run(at="cart.py:label", *, always="False", **kw) -> dict:
        (shop / "cart.py").write_text(CART)
        (shop / "test_cart.py").write_text(TESTS.format(seen=str(seen), code=CART, always=always))
        subprocess.run(["git", "init", "-q"], check=True)
        subprocess.run(["git", "add", "-A"], check=True)
        command.run(at, PYTEST, tests=["test_cart.py"], fmt="json", **{"jobs": 3, **kw})
        return json.loads(capsys.readouterr().out)

    return run


def _tried(res: dict) -> list[dict]:
    return [r for r in res["rows"] if r["kind"] != "control" and "first_try" in r]


@pytest.mark.parametrize("jobs", [1, 3])
def test_a_stall_is_not_a_timeout(cart, jobs):
    res = cart(cold=True, jobs=jobs)
    assert "na" not in res and res["counts"]["timeout"] == 0 and res["counts"]["killed"] > 1, res["counts"]
    assert all("ran past" in r["first_try"] for r in res["rows"])  # the control too: else its function would be N/A
    assert any("timed out and ran again after the others, with twice the limit" in n for n in res["notes"]), res["notes"]


def test_a_survivor_of_the_warm_session_runs_again(cart):
    res = cart()
    assert res["runner"] == "warm pytest" and res["counts"]["timeout"] == 0 and res["counts"]["survived"]
    assert [r["outcome"] for r in _tried(res)] == ["survived"] * res["counts"]["survived"]


def test_a_mutant_that_hangs_stays_a_timeout(cart):
    res = cart(cold=True, always='CODE.count("10") == 0')  # those that change the number hang each time
    late = [r for r in res["rows"] if r["outcome"] == "timeout"]
    assert late and res["counts"]["killed"]
    assert all("and again when it was tried once more: ran past" in r["why"] for r in late), late


def test_a_timeout_given_by_the_user_is_not_doubled(cart):
    res = cart(cold=True, timeout=4.0, always='CODE.count("10") == 0')
    assert {r["why"] for r in res["rows"] if r["outcome"] == "timeout"} == {"ran past 4 s, and again when it was tried once more: ran past 4 s"}
    assert any("ran again after the others:" in n for n in res["notes"])


def test_nothing_runs_again_after_the_time_budget(cart, monkeypatch):
    run = command.progress.Progress.run

    def out_of_time(self, todo, some, jobs, serial, last=None):
        def after():
            self.started = 0.0  # the budget ends just as the last mutant does
            return last()
        return run(self, todo, some, jobs, serial, last and after)

    monkeypatch.setattr(command.progress.Progress, "run", out_of_time)
    res = cart(cold=True, budget=600)
    once = [r for r in res["rows"] if r["outcome"] == "timeout"]
    assert once and not any("first_try" in r for r in once)
    assert any("timed out once and did not run again, because the time budget ended (--budget 600)" in n for n in res["notes"]), res["notes"]


def test_a_stall_of_the_check_with_nothing_changed_is_not_something_left_behind(cart, monkeypatch):
    run, checks = runners.Cold.run, []

    def stalls(self, timeout, *a, **kw):
        if not checks or (self.cwd / "cart.py").read_text() != CART:
            got = run(self, timeout, *a, **kw)
            if got[0] == "timeout" and not checks:
                checks.append(None)  # the next run with nothing changed is the check after it
            return got
        checks.append(timeout)
        return ("timeout", "ran past it", 0) if len(checks) == 2 else run(self, timeout, *a, **kw)

    monkeypatch.setattr(runners.Cold, "run", stalls)
    res = cart(cold=True, jobs=1)
    assert "na" not in res and res["counts"]["killed"] and not res["counts"]["timeout"]
    assert checks[2] == 2 * checks[1]
    assert not any("with nothing changed" in n for n in res["notes"]), res["notes"]
