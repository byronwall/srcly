"""The self-check of srcly mutate --probe: does the probe notice changes that the tests catch?"""

import json
import re
import subprocess
import sys
import types

import pytest

from app.services.mutate import command, probe, selfcheck

SHOP = '''\
def price(total, member):
    if total > 100 and member:
        total = total - 10
    if total > 1000:
        total = total - 1
    return total
'''

TESTS = '''\
from shop import price


def test_price():
    assert price(200, True) == 190
    assert price(200, False) == 200
    assert price(50, True) == 50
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
    monkeypatch.chdir(root)
    return root


def _run(shop, capsys, script, at="shop.py:price", **kw) -> dict:
    (shop / "probe.py").write_text(script)
    command.run(at, PYTEST, fmt="json", jobs=2, **kw, probing=probe.Probe(f"{sys.executable} probe.py"))
    return json.loads(capsys.readouterr().out)["probe"]


def test_a_probe_that_shows_the_result_notices_what_the_tests_catch(shop, capsys):
    got = _run(shop, capsys, "from shop import price\nfor n in (50, 100, 101, 200):\n    print(price(n, True), price(n, False))\n")
    check = got["self_check"]
    assert check["tried"] and check["noticed"] == check["tried"]
    assert check["on_lines_it_runs"] and all(m["line"] != 5 for m in check["mutants"])
    assert got["survivors"] == sum(got["counts"].values())  # the checks are not counted as survivors


def test_a_probe_that_prints_nothing_useful_is_called_out(shop, capsys):
    got = _run(shop, capsys, "from shop import price\nprice(200, True), price(50, True), price(200, False)\nprint('done')\n")
    assert got["self_check"]["tried"] and got["self_check"]["noticed"] == 0
    said = selfcheck.line(got["self_check"])[0]
    assert re.search(r"WARNING: the probe noticed none of \d changes? that the tests catch", said) and "cannot tell good code from bad" in said


def _target(name, *rows):
    ms = {r["id"]: types.SimpleNamespace(stmt=(1,), kind=r["kind"], line=1) for r in rows}
    return types.SimpleNamespace(rel_top=name, result={"rows": list(rows)}, by_id=ms)


def _killed(mid, kind="negate", how="assert", **more):
    return {"id": mid, "kind": kind, "outcome": "killed", "evidence": [{"kind": how}], **more}


def _ids(got):
    return [next(i for i, x in t.by_id.items() if x is m) for t, m in got]


def _survivors(target, n=20):
    return [types.SimpleNamespace(target=target) for _ in range(n)]


def test_only_changes_an_assertion_caught_on_a_line_the_probe_runs_are_picked():
    t = _target("a.py", _killed("good"), _killed("error", how="in-test"), _killed("late") | {"outcome": "timeout"},
                _killed("control") | {"kind": "control"}, _killed("lived") | {"outcome": "survived"}, _killed("unseen"),
                _killed("after") | {"evidence": [{"kind": "assert", "after_failure": True}]})
    got = selfcheck.pick([t], lambda t, m, r: "no" if m is t.by_id["unseen"] else "", _survivors(t))
    assert _ids(got) == ["good"]


def test_a_runner_that_does_not_say_how_a_test_failed_still_gives_changes():
    row = _killed("plain")
    del row["evidence"]
    t = _target("a.test.ts", row)
    assert _ids(selfcheck.pick([t], lambda t, m, r: "", _survivors(t))) == ["plain"]


def test_the_choice_is_stable_varied_near_the_survivors_and_small():
    near = _target("a.py", *[_killed(f"n{i}") for i in range(20)], _killed("q1", "regex"), _killed("q2", "return-value"))
    far = _target("b.py", *[_killed(f"f{i}") for i in range(20)])
    got = selfcheck.pick([far, near], lambda t, m, r: "", _survivors(near))
    assert len(got) == selfcheck.MOST and all(t is near for t, _ in got)
    assert {"q1", "q2"} <= set(_ids(got)[:3])
    assert _ids(got) == _ids(selfcheck.pick([near, far], lambda t, m, r: "", _survivors(near)))
    assert len(selfcheck.pick([near], lambda t, m, r: "", _survivors(near, 1))) == 3


def test_changes_the_caller_wrote_check_the_probe_too(shop, capsys):
    """Two are caught and run by the probe; the last is caught, but the probe never gets to its line."""
    (shop / "test_shop.py").write_text(TESTS + "    assert price(2000, False) == 1999\n")
    edits = ["shop.py:total - 10::total - 11", "shop.py:total > 100 and::total > 300 and", "shop.py:total - 1\n::total - 2\n", "shop.py:total > 1000::total > 1001"]
    check = _run(shop, capsys, "from shop import price\nprint(price(200, True))\n", at=None, replaces=edits)["self_check"]
    assert check["on_lines_it_runs"] and check["noticed"] == check["tried"] == 2
    assert sorted(m["line"] for m in check["mutants"]) == [2, 3]


def test_what_the_report_says():
    base = {"tried": 8, "noticed": 5, "picked": 8, "on_lines_it_runs": True}
    assert selfcheck.line(base) == ["Self-check: the probe noticed 5 of 8 changes that the tests catch, each on a line it runs."]
    assert selfcheck.line(base | {"on_lines_it_runs": False}) == ["Self-check: the probe noticed 5 of 8 changes that the tests catch."]
    assert "no change that the tests catch by an assertion is on a line" in selfcheck.line(base | {"tried": 0, "picked": 0})[0]
    assert "the run ended first" in selfcheck.line(base | {"tried": 0})[0]
    assert selfcheck.line(None) == []
