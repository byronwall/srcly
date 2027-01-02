"""srcly mutate's warm session: a mutant that loops forever is stopped at the test it hangs, and a cold run decides."""

import json
import subprocess
import sys

import pytest

from app.services.mutate import command, runners

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
STOCK = "def restock(shelf, want):\n    added = 0\n    while shelf + added < want:\n        added += 1\n    return added\n"
TESTS = '''
import time
import pytest
from stock import restock


@pytest.fixture(scope="module")
def warehouse():
    time.sleep({setup})
    return 3


def test_inventory_report():
    time.sleep({other})


def test_empty_shelf(warehouse):
    assert warehouse == 3


def test_restock(warehouse):
    assert restock(1, warehouse) == 2
'''


@pytest.fixture
def mutate(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(command, "MIN_LIMIT", 3.0)
    monkeypatch.setattr(runners, "STALL", 1.0)
    cold = runners.Cold.run
    monkeypatch.setattr(runners.Cold, "run", lambda self, timeout, **kw: cold(self, timeout if timeout == 600 else min(timeout, 3.0), **kw))
    shop = tmp_path / "shop"
    shop.mkdir()
    monkeypatch.chdir(shop)

    def run(setup=0.0, other=0.0, **kw) -> dict:
        (shop / "stock.py").write_text(STOCK)
        (shop / "test_stock.py").write_text(TESTS.format(setup=setup, other=other))
        subprocess.run(["git", "init", "-q"], check=True)
        subprocess.run(["git", "add", "-A"], check=True)
        command.run(None if "replaces" in kw else "stock.py:restock", PYTEST, tests=["test_stock.py"], jobs=3, fmt="json", **kw)
        return json.loads(capsys.readouterr().out)

    return run


HANG = ["stock.py:added += 1::added += 0"]


def only(res):
    return next(r for r in res["rows"] if r["kind"] != "control")


def test_a_hang_waits_for_its_own_test_not_for_the_whole_list(mutate):
    # Another test takes 0.6 s, so the limit of the whole list is 6 s or more.
    res = mutate(other=0.6, replaces=HANG)
    row = only(res)
    assert row["warm"] == row["outcome"] == "timeout" and row["hung"] == "test_stock.py::test_restock"
    assert res["timeout_s"] >= 6 and 1 <= row["secs"] - row["cold"]["secs"] < 4


def test_timeout_sets_the_one_limit(mutate):
    row = only(mutate(timeout=2.5, replaces=HANG))
    assert row["warm"] == "timeout" and row["secs"] - row["cold"]["secs"] >= 2.5


def test_a_slow_shared_fixture_is_no_hang(mutate):
    # In the baseline `test_empty_shelf` builds the fixture; the mutant's only test, `test_restock`, builds it again.
    row = only(mutate(setup=1.5, replaces=["stock.py:return added::return 0"]))
    assert row["outcome"] == "killed" and row["runner"] == "warm"


@pytest.mark.parametrize("new, outcome", [("return added + 1", "killed"), ("return 0 + added", "survived")])
def test_a_hang_called_too_soon_changes_no_verdict(mutate, monkeypatch, new, outcome):
    calls = iter([9.0])  # the control gets its time, and every mutant after it is stopped in the fixture
    monkeypatch.setattr(runners.WarmSession, "stall", lambda self, tests: next(calls, 0.05))
    row = only(mutate(setup=0.4, replaces=[f"stock.py:return added::{new}"]))
    assert row["warm"] == "timeout" and row["outcome"] == row["cold"]["outcome"] == outcome
