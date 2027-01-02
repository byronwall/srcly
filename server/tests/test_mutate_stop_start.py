"""Ctrl+C while the worker threads of the cold runs start."""

import json
import subprocess
import sys
import threading

import pytest

from app.services.mutate import command

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


@pytest.mark.parametrize("nth", [1, 2])
def test_ctrl_c_while_a_worker_starts_ends_the_run_without_a_crash(tmp_path, monkeypatch, capsys, nth):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    top = tmp_path / "shop"
    top.mkdir()
    monkeypatch.chdir(top)
    (top / "shop.py").write_text("def price(n):\n    if n > 3:\n        return 7\n    return n\n")
    (top / "test_shop.py").write_text("from shop import price\n\n\ndef test_price():\n    assert price(2) == 2 and price(9) == 7\n")
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "add", "-A"], check=True)
    start, seen = threading.Thread.start, []

    def interrupted(self):
        if "worker" in getattr(self._target, "__qualname__", ""):
            seen.append(self)
            if len(seen) == nth:
                raise KeyboardInterrupt
        start(self)

    monkeypatch.setattr(threading.Thread, "start", interrupted)
    with pytest.raises(KeyboardInterrupt):
        command.run("shop.py:price", PYTEST, tests=["test_shop.py"], cold=True, jobs=1, fmt="json")
    out = capsys.readouterr().out
    if nth == 1:
        assert not out  # the control had not run yet: there is nothing to report
    else:
        assert json.loads(out)["end"]["reason"] == "interrupted"
