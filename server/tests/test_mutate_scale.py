"""srcly mutate over a whole file: where each mutant is, runs that stop and carry on, and budgets."""

import json
import subprocess
import sys

import pytest

from app.services.mutate import command

SHOP = '''\
"""A small shop."""


def discount(total, member):
    if total > 100 and member:
        return total - 10
    return total


def shipping(weight, far):
    if weight < 1:
        return 2
    if far:
        return 9
    return 5


class Cart:
    def __init__(self):
        self.items = []

    def add(self, name, n):
        if n < 1 or name == "":
            return False
        self.items.append((name, n))
        return True

    def size(self):
        return sum(n for _, n in self.items)


def unused(x):
    if x:
        return 1
    return 0


def plain():
    pass
'''

TESTS = '''\
from shop import Cart, discount, shipping


def test_discount():
    assert discount(200, True) == 190
    assert discount(200, False) == 200
    assert discount(50, True) == 50


def test_shipping():
    assert shipping(0, False) == 2
    assert shipping(3, True) == 9
    assert shipping(3, False) == 5


def test_cart():
    cart = Cart()
    assert cart.add("tea", 2)
    assert not cart.add("", 2)
    assert cart.size() == 2
'''

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    root = tmp_path / "shop"
    root.mkdir()
    (root / "shop.py").write_text(SHOP)
    (root / "test_shop.py").write_text(TESTS)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    monkeypatch.chdir(root)
    return root


def _run(capsys, at=None, cmd=PYTEST, **kw) -> tuple[int, dict]:
    code = command.run(at, cmd, fmt="json", **kw)
    return code, json.loads(capsys.readouterr().out)


# --- where each mutant is -------------------------------------------------------------------------------------------


def test_a_listing_places_each_mutant_by_bytes_line_and_column(shop, capsys):
    text = 'def far(a, b, c):\n    return "é" if a < b and b < c else ""\n'
    (shop / "shop.py").write_text(text)
    _, res = _run(capsys, "shop.py:far", cmd=[], list_only=True)
    spans = [p["span"] for p in res["planned"] if p["kind"] == "off-by-one"]
    line = text.splitlines()[1]
    first = line.index("<")
    second = line.index("<", first + 1)
    assert [(s["line"], s["col"], s["end_line"], s["end_col"]) for s in spans] == [
        (2, first + 1, 2, first + 2), (2, second + 1, 2, second + 2)]  # characters from 1, as an editor counts
    src = text.encode()
    for p in res["planned"]:
        assert src[p["span"]["start"] : p["span"]["end"]].decode() == p["old"], p  # bytes: the é takes two
    assert len({p["id"] for p in res["planned"]}) == len(res["planned"])


def test_every_listing_has_spans_and_a_mutant_you_wrote_too(shop, capsys):
    _, many = _run(capsys, ["shop.py:discount", "shop.py:shipping"], cmd=[], list_only=True)
    src = SHOP.encode()
    rows = [p for f in many["functions"] for p in f["planned"]]
    assert rows and all(src[p["span"]["start"] : p["span"]["end"]].decode() == p["old"] for p in rows)
    _, mine = _run(capsys, cmd=[], replaces=["shop.py:return total - 10::return total - 11"], list_only=True)
    span = mine["planned"][-1]["span"]
    assert src[span["start"] : span["end"]] == b"0" and span["line"] == 6  # the smallest change, as the ID takes it


def test_replay_takes_an_id_that_was_only_listed(shop, capsys):
    _, res = _run(capsys, "shop.py:discount", cmd=[], list_only=True)
    pick = next(p for p in res["planned"] if p["kind"] == "swap-logic")
    _, again = _run(capsys, replay=pick["id"], cold=True)
    assert again["rows"][-1]["id"] == pick["id"] and again["rows"][-1]["outcome"] == "killed"
    assert again["rows"][-1]["span"] == pick["span"]
