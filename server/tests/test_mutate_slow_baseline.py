"""srcly mutate when the tests with nothing changed take long: the time budget."""

import json
import os
import subprocess
import sys
import time

import pytest

from app.services.mutate import command

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
CART = '''def price(n):
    if n > 10:
        return n * 2
    return n


def label(n):
    return "big" if n > 10 else "small"
'''
TESTS = '''import os
import sys
import time

import pytest
from cart import label, price

WARM = "warm_pytest" in sys.argv[0]


@pytest.mark.parametrize("n", range({tests}))
def test_price(n):
    with open({pids!r}, "a") as f:
        f.write(f"{{os.getpid()}}\\n")
        f.flush()
        turn = len(open({pids!r}).read().split())
    time.sleep({cold} if not WARM else {warm} if turn <= {turns} else 0)
    assert price(20) == 40 and price(3) == 3 and label(20) == "big" and label(3) == "small"
'''


@pytest.fixture
def cart(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    shop, pids = tmp_path / "shop", tmp_path / "pids"
    shop.mkdir()
    monkeypatch.chdir(shop)

    def run(at=("cart.py:price", "cart.py:label"), *, warm=0.0, cold=0.0, turns=10**6, tests=1, forced=False, **kw) -> dict:
        pids.write_text("")
        (shop / "cart.py").write_text(CART)
        (shop / "test_cart.py").write_text(TESTS.format(pids=str(pids), warm=warm, cold=cold, turns=turns, tests=tests))
        subprocess.run(["git", "init", "-q"], check=True)
        subprocess.run(["git", "add", "-A"], check=True)
        command.run(list(at), PYTEST, tests=["test_cart.py"], jobs=2, fmt="json", cold=forced, **kw)
        res = json.loads(capsys.readouterr().out)
        return res | {"pids": [int(p) for p in pids.read_text().split()]}

    return run


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize("slow", [{"warm": 60, "cold": 0}, {"warm": 0, "cold": 60}, {"cold": 60, "forced": True}],
                         ids=["the warm one", "the cold one beside it", "cold only"])
@pytest.mark.parametrize("at", [("cart.py:price",), ("cart.py:price", "cart.py:label")], ids=["one function", "two functions"])
def test_a_budget_ends_a_baseline(cart, at, slow):
    t = time.monotonic()
    res = cart(at, budget=5, **slow)
    assert time.monotonic() - t < 55  # the slow test alone takes 60
    assert "na" not in res and res["end"]["reason"] == res["unfinished"]["reason"] == "budget"
    assert "before the tests had passed once with nothing changed" in res["unfinished"]["why"]
    assert res["counts"]["not-run"] == res["unfinished"]["mutants"] > 0
    assert not any(n for k, n in res["counts"].items() if k != "not-run")
    assert res["pids"] and not any(_alive(p) for p in res["pids"]), "a test process is still there"
