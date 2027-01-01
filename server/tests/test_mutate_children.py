"""srcly mutate's forked children: one that fails for a reason of its own says nothing about the mutant."""

import ast
import json
import os
import subprocess
import sys

import pytest

from app.services.mutate import command, runners

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


def own_group():
    """``warm_pytest._own_group``, without its file, which takes over stdin and stdout when it loads."""
    tree = ast.parse((runners.HERE / "warm_pytest.py").read_text())
    tree.body = [n for n in tree.body if getattr(n, "name", "") == "_own_group"]
    exec(compile(tree, "warm_pytest.py", "exec"), names := {"os": os})
    return names["_own_group"]


def refuse(*_):
    raise PermissionError(1, "Operation not permitted")


def test_a_child_already_in_its_group_goes_on(monkeypatch):
    # The parent made the group first; macOS refuses the child's own call about one time in 200.
    monkeypatch.setattr(os, "setpgid", refuse)
    monkeypatch.setattr(os, "getpgrp", os.getpid)
    own_group()()
    monkeypatch.setattr(os, "getpgrp", lambda: os.getpid() + 1)
    with pytest.raises(PermissionError):
        own_group()()


@pytest.mark.parametrize("answer", [{"error": "the child failed"}, {"timeout": True}], ids=["error", "timeout"])
def test_a_check_with_no_answer_does_not_clear_the_failing_test(tmp_path, monkeypatch, capsys, answer):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    shop = tmp_path / "shop"
    shop.mkdir()
    monkeypatch.chdir(shop)
    (shop / "till.py").write_text("def change(paid, price):\n    return paid - price\n")
    (shop / "test_till.py").write_text(
        "from till import change\n\n\ndef test_exact():\n    assert change(5, 5) == 0\n\n\n"
        "def test_small():\n    assert change(5, 4) == 1\n\n\ndef test_large():\n    assert change(9, 4) == 5\n")
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "add", "-A"], check=True)
    mutants = runners.WarmSession.mutants
    monkeypatch.setattr(runners.WarmSession, "mutants", lambda self, jobs, *a, **kw: [
        answer if jobs[0][1] == ["test_till.py::test_small"] else got for got in mutants(self, jobs, *a, **kw)])
    command.run(None, PYTEST, tests=["test_till.py"], replaces=["till.py:paid - price::0"], jobs=1, fmt="json")
    row = next(r for r in json.loads(capsys.readouterr().out)["rows"] if r["kind"] != "control")
    assert row["outcome"] == "killed" and row["runner"] == "cold" and "no answer" in row["went_cold"]
    assert row["failed"][0] == "test_till.py::test_small" and "passed_over" not in row
