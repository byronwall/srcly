"""srcly mutate's warm session: a worker process that a test starts loads what it loads under plain pytest, no more."""

import json
import subprocess
import sys

from app.services.mutate import command

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
CART = '''import multiprocessing


def price(n):
    if n > 10:
        return n * 2
    return n


def totals(ns, way):
    with multiprocessing.get_context(way).Pool(1) as pool:
        return pool.map(price, ns)
'''
TESTS = '''import os
import sys

import pytest
from cart import price, totals

with open({seen!r}, "a") as f:
    f.write(f"{{os.getpid()}} {{'warm' if 'warm_pytest' in sys.argv[0] else 'cold'}}\\n")


@pytest.mark.parametrize("way", ["spawn", "forkserver"])
def test_totals(way):
    assert totals([5, 20], way) == [5, 40]


def test_price():
    assert price(20) == 40
'''


def test_a_worker_process_does_not_collect_the_tests_again(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    shop, seen = tmp_path / "shop", tmp_path / "seen.txt"
    shop.mkdir()
    (shop / "cart.py").write_text(CART)
    (shop / "test_cart.py").write_text(TESTS.format(seen=str(seen)))
    subprocess.run(["git", "init", "-q"], cwd=shop, check=True)
    subprocess.run(["git", "add", "-A"], cwd=shop, check=True)
    monkeypatch.chdir(shop)
    command.run(None, PYTEST, tests=["test_cart.py"], jobs=2, fmt="json", replaces=["cart.py:n * 2::n * 3"])
    res = json.loads(capsys.readouterr().out)
    assert res["runner"] == "warm pytest" and res["counts"]["killed"] == 1, res
    warm = [line for line in seen.read_text().splitlines() if line.endswith("warm")]
    assert len(warm) == 1, warm  # the session itself: each worker would add one
