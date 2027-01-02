"""srcly mutate: what a run may call a kill or a survivor, and which results a later one may keep."""

import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from app.services.mutate import command, progress, runners

SHOP = "def fee(n):\n    if n > 3:\n        return 7\n    return 0\n"
TESTS = "from shop import fee\n\n\ndef test_bulk():\n    assert fee(9) == 7\n"
EDGE = ["shop.py:n > 3::n >= 3"]  # no test above sees it; one of ``fee(3)`` does
PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("PYTEST_DEBUG_TEMPROOT", raising=False)  # else the folders below are the tests' own temp folder
    root = tmp_path / "shop"
    root.mkdir()
    monkeypatch.chdir(root)

    def make(tests, code=SHOP, **more):
        for name, text in {"shop": code, "test_shop": tests, **more}.items():
            (root / f"{name}.py").write_text(text)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        return root

    return make


@pytest.fixture
def mutate(capsys):
    def run(at=None, cmd=PYTEST, **kw):
        command.run(at, cmd, fmt="json", **kw)
        return json.loads(capsys.readouterr().out)

    return run


def _rows(res) -> list[dict]:
    return [r for f in res.get("functions", [res]) for r in f.get("rows", []) if r["kind"] != "control"]


# --- a kill ------------------------------------------------------------------------------------------------------------


def test_a_skipped_test_ran_before_the_one_that_failed(shop, mutate):
    shop("""import pytest
from shop import fee

cart = []


def test_prepare():
    assert fee(9) == 7
    cart.append(fee(3))
    if fee(3):
        pytest.skip("only prepares")


def test_empty():
    assert 7 not in cart
""")
    row, = _rows(mutate(cold=True, replaces=EDGE))
    assert row["outcome"] == "not-a-kill" and row["passed_over"] == ["test_shop.py::test_empty"]


def test_only_a_run_with_no_other_test_counts_as_alone():
    for line in ("1 failed in 0.05s", "===== 1 failed, 3 deselected, 1 warning in 61.00s (0:01:01) ====="):
        assert runners.only_one_ran(f"FAILED test_shop.py::test_bulk\n{line}\n")
    for line in ("1 failed, 1 skipped in 0.05s", "1 failed, 1 passed in 0.05s", "1 failed, 1 xfailed in 0.05s", "1 failed, 1 error in 0.05s",
                 "FAILED test_shop.py::test_bulk"):
        assert not runners.only_one_ran(f"1 failed in 0.05s\n{line}\n")
    assert not runners.only_one_ran("")


LEFT = """from pathlib import Path

from shop import fee


def test_price():
    sold = Path("sold")
    assert not (sold.exists() and sold.read_text() == "7")
    if fee(1) == 8:
        sold.write_text("7")
    assert fee(1) == 0


def test_bulk():
    assert fee(9) == 7
"""


@pytest.mark.parametrize("jobs", [1, 2])
def test_what_a_test_leaves_behind_kills_no_later_mutant(shop, mutate, jobs, monkeypatch):
    # The first mutant's test leaves a file that fails the test for every mutant after it.
    monkeypatch.setattr(command, "_worth_copies", lambda n, jobs, each, copy_s: min(n, jobs) > 1)
    monkeypatch.setattr(command, "PAYS", 0)
    shop(LEFT)
    res = mutate(cold=True, jobs=jobs, replaces=["shop.py:return 0::return 8", "shop.py:n > 3::n >= 3", "shop.py:n > 3::n > 4"])
    assert [r["outcome"] for r in _rows(res)] == ["killed", "survived", "survived"], res["notes"]


def test_a_kill_has_no_verdict_when_the_disk_fills_up_during_the_last_check(shop, mutate, monkeypatch):
    shop(TESTS)

    def no_room(self, timeout):
        self.lost = runners.disk_why() if self.stopped else ""
        return not self.stopped

    monkeypatch.setattr(runners.Cold, "sound", no_room)
    res = mutate(cold=True, jobs=1, replaces=["shop.py:return 7::return 8"])
    row, = _rows(res)
    assert row["outcome"] == "not-run" and res["end"]["reason"] == res["unfinished"]["reason"] == "disk", res["notes"]
    assert not any("left something behind" in n for n in res["notes"])


# --- a survivor --------------------------------------------------------------------------------------------------------

SKIPS = "import pytest\n" + TESTS + "\n\ndef test_edge():\n    if fee(3):\n        pytest.skip('no price')\n    assert fee(3) == 0\n"


@pytest.mark.parametrize("cold", [True, False])
def test_a_mutant_that_makes_a_test_skip_is_no_survivor(shop, mutate, cold):
    shop(SKIPS)
    row, = _rows(mutate(cold=cold, replaces=EDGE))
    assert row["outcome"] == "not-a-kill" and row["why"].startswith("1 test of the 2 that pass with nothing changed did not run to the end")


# --- what the record says ----------------------------------------------------------------------------------------------


def test_a_survivor_that_never_met_a_broken_test_is_saved_as_not_finished(shop, mutate):
    shop(TESTS + "\n\ndef test_broken():\n    assert fee(3) == 1\n")
    res = mutate("shop.py:fee")
    saved = {r["id"]: r.get("finished") for r in map(json.loads, Path(res["run"]["rows"]).read_text().splitlines())}
    left = [r for r in _rows(res) if r["outcome"] == "survived"]
    assert left and all(r["finished"] is False and saved[r["id"]] is False for r in left)


def test_an_error_while_a_cold_run_starts_is_reported(shop, mutate, monkeypatch):
    shop(TESTS)
    init = runners.Cold.__init__

    def broken(self, *args, **kw):
        if threading.current_thread() is not threading.main_thread():
            raise OSError(28, "No space left on device")
        init(self, *args, **kw)

    monkeypatch.setattr(runners.Cold, "__init__", broken)
    with pytest.raises(OSError, match="No space left"):
        mutate(replaces=EDGE, jobs=1)


def test_a_control_that_did_not_run_is_not_called_killed():
    control = {"outcome": "not-run", "why": "the run was interrupted", "kind": "control"}
    assert "killed" not in command._control_line(control) and "did not run" in command._control_line(control)


# --- --resume ------------------------------------------------------------------------------------------------------------


def _edge(res) -> dict:
    return next(r for r in _rows(res) if r["kind"] == "off-by-one" and r["new"] == ">=")


def _resumed(mutate, **kw):
    return mutate(cmd=[], carry_on="last", **kw)


def test_resume_keeps_results_when_the_tests_read_only_what_srcly_compares(shop, mutate):
    root = shop("import json\nfrom pathlib import Path\n" + TESTS + "    assert json.loads(Path('prices.json').read_text()) == 7\n\n\n"
                "def test_file(tmp_path):\n    (tmp_path / 'x').write_text('1')\n    assert (tmp_path / 'x').read_text() == '1'\n")
    (root / "prices.json").write_text("7")
    mutate("shop.py:fee")
    res = _resumed(mutate)
    assert res["resumed"]["again"] == 0 and res["resumed"]["reused"] == len(_rows(res)), res["resumed"]


READS = {
    "a file elsewhere": ("import io\n", "io.open(ELSE).read()", "elsewhere/stock, which srcly does not compare"),
    "a program": ("import subprocess\n", "subprocess.run(['true'])", "the tests start a program (true)"),
    "a database": ("import sqlite3\n", "sqlite3.connect(ELSE).close()", "elsewhere/stock, which srcly does not compare"),
    "a service": ("import socket\n", "socket.socket().connect_ex(('127.0.0.1', 9))", "the tests connect to something"),
}


@pytest.mark.parametrize("what", READS)
def test_resume_keeps_nothing_when_the_tests_read_something_else(shop, mutate, tmp_path, what):
    head, line, why = READS[what]
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "stock").write_text("")
    shop(head + TESTS + f"    {line.replace('ELSE', repr(str(tmp_path / 'elsewhere' / 'stock')))}\n")
    mutate("shop.py:fee")
    res = _resumed(mutate)
    assert res["resumed"]["reused"] == 0 and why in res["resumed"]["changed"][0], res["resumed"]


def test_a_folder_that_conftest_adds_to_the_imports_counts(shop, mutate, tmp_path):
    (tmp_path / "library").mkdir()
    (tmp_path / "library" / "rules.py").write_text("EDGE = False\n")
    shop("from rules import EDGE\n" + TESTS + "    assert not EDGE or fee(3) == 0\n",
         conftest=f"import sys\nsys.path.insert(0, {str(tmp_path / 'library')!r})\n")
    assert _edge(mutate("shop.py:fee"))["outcome"] == "survived"
    (tmp_path / "library" / "rules.py").write_text("EDGE = True\n")
    assert _edge(_resumed(mutate))["outcome"] == "killed"


def test_a_session_whose_inputs_are_lost_gives_its_number_to_no_other(shop, mutate):
    root = shop(TESTS)
    mutate("shop.py:fee")
    (progress.newest()[0] / "state-0.json").write_text("{")
    (root / "test_shop.py").write_text(TESTS + "    assert fee(3) == 0\n")
    mutate(cmd=[], carry_on="last", budget=0)
    assert _edge(_resumed(mutate))["outcome"] == "killed"


def test_a_cut_line_may_have_been_a_newer_result(shop, mutate):
    shop(TESTS)
    row = _edge(mutate("shop.py:fee"))
    file = progress.newest()[0] / "rows.jsonl"
    newer = {**json.loads(next(x for x in file.read_text().splitlines() if row["id"] in x)), "session": 1, "outcome": "killed"}
    with open(file, "a") as f:
        f.write(json.dumps({**newer, "id": "m0", "session": 1}) + "\n" + json.dumps(newer)[:-9])
    assert not _edge(_resumed(mutate)).get("reused")
