"""A function that also runs while its module loads: its control must not keep every test from running."""

import json
import subprocess
import sys

import pytest

from app.services.mutate import command

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
SHELF = '''def label(books, room=10):
    """What the sign says."""
    if books >= room:
        return "full"
    return "free"


def sign(): return label(0)


EMPTY = label(0)
ALSO_EMPTY = sign()
'''
CALLS_IT = '''import shelf


def test_full():
    assert shelf.label(12) == "full" and shelf.label(10) == "full"


def test_sign():
    assert shelf.sign() == "free"
'''
ONLY_LOADS_IT = '''import shelf


def test_empty():
    assert shelf.EMPTY == "free"
'''


@pytest.fixture
def shelf(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    top = tmp_path / "library"
    top.mkdir()
    monkeypatch.chdir(top)

    def go(tests: str, at="shelf.py:label", code=SHELF, **kw) -> dict:
        (top / "shelf.py").write_text(code)
        (top / "test_shelf.py").write_text(tests)
        subprocess.run(["git", "init", "-q"], check=True)
        subprocess.run(["git", "add", "-A"], check=True)
        command.run(at, PYTEST, tests=["test_shelf.py"], fmt="json", **kw)
        return json.loads(capsys.readouterr().out)

    return go


def _ends(res: dict) -> dict:
    return {r["id"]: r["outcome"] for r in res["rows"] if r["kind"] != "control"}


@pytest.mark.parametrize("cold", [False, True], ids=["warm", "cold"])
def test_a_function_that_no_test_calls_stays_not_checked(shelf, cold):
    """What the control is for: tests that only load the module would let every change to ``label(12)`` survive."""
    res = shelf(ONLY_LOADS_IT, cold=cold)
    assert res["na"] and not any(r["kind"] != "control" for r in res["rows"])


@pytest.mark.parametrize("at", ["shelf.py:label", "shelf.py:sign"])
def test_a_function_that_tests_call_too_is_checked(shelf, at):
    warm, cold = shelf(CALLS_IT, at), shelf(CALLS_IT, at, cold=True)
    for res in (warm, cold):
        control = next(r for r in res["rows"] if r["kind"] == "control")
        assert not res.get("na") and control["outcome"] == "killed" and control["failed"][0].startswith("test_shelf.py::"), control
        assert sum("1 function also runs while a module loads, before any test" in n for n in res["notes"]) == 1, res["notes"]
    assert _ends(warm) == _ends(cold) and "killed" in _ends(warm).values()
    went = sum(1 for r in warm["rows"] if r.get("went_cold"))
    assert any(n.startswith(f"{went} mutants ran cold: ") and "ran before the tests" in n for n in warm["notes"]), warm["notes"]


def test_a_control_with_another_problem_is_not_tried_again_for_nothing(shelf):
    res = shelf(CALLS_IT, code=SHELF.replace("EMPTY = label(0)\nALSO_EMPTY = sign()\n", "EMPTY = 'free'\n"), cold=True)
    assert "na" not in res and not any("while a module loads" in n for n in res["notes"])


def test_one_note_counts_every_such_function(shelf):
    res = shelf(CALLS_IT, None, within=["shelf.py"])
    assert [n for n in res["notes"] if "while a module loads" in n] == [
        "2 functions also run while a module loads, before any test: the controls threw only while a test ran"], res["notes"]
    assert not any(f.get("na") for f in res["functions"])
