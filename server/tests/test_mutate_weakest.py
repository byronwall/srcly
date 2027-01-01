"""The table of a run over several functions: where the tests are weakest. Counts only."""

import json
import subprocess
import sys

import pytest

from app.services.mutate import command, confirm, judgments, probe, weakest

SHOP = '''\
def price(total, member):
    if total > 100 and member:
        total = total - 10
    return total


def shipping(weight):
    if weight > 20:
        return 9
    return 4


def double(n):
    return n * 2


def unused(n):
    return n + 1
'''

TESTS = '''\
from shop import double, price, shipping


def test_all():
    assert price(200, True) == 190
    assert shipping(30) == 9
    assert double(2) == 4
'''

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    root = tmp_path / "shop"
    root.mkdir()
    (root / "shop.py").write_text(SHOP)
    (root / "test_shop.py").write_text(TESTS)
    (root / "probe.py").write_text("from shop import price\nprint([price(t, m) for t in (99, 100, 101, 200) for m in (True, False)])\n")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    monkeypatch.chdir(root)
    return root


def _run(capsys, fmt="json", **kw):
    command.run(None, PYTEST, within=["shop.py"], jobs=2, fmt=fmt, **kw)
    out = capsys.readouterr().out
    return json.loads(out) if fmt == "json" else out


def test_the_table_counts_each_functions_survivors_and_has_no_rate(shop, capsys):
    res = _run(capsys)
    fns = {f["symbol"].split("@")[0]: f for f in res["functions"]}
    w = {f["symbol"].split("@")[0]: f for f in res["weakest"]["functions"]}
    assert "unused" not in w and "na" in fns["unused"] and "double" not in w and res["weakest"]["without_survivor"] == 1
    for name, f in w.items():
        rows = [r for r in fns[name]["rows"] if r["kind"] != "control"]
        left = [r for r in rows if r["outcome"] == "survived"]
        assert (f["mutants"], f["survivors"], f["proven"]) == (len(rows), len(left), None)
        assert f["no_test_runs_it"] == sum(r.get("coverage") == "none" for r in left)
    assert w["shipping"]["no_test_runs_it"] > 0
    kinds = res["weakest"]["kinds"]
    assert sum(k["survivors"] for k in kinds) == res["counts"]["survived"] and kinds[0]["survivors"] == max(k["survivors"] for k in kinds)
    said = "\n".join(weakest.lines(res))
    assert "no test runs the line" in said and "proven" not in said and "%" not in said and "1 function with no survivor" in said


def test_proven_survivors_come_first_and_judged_ones_do_not_count_for_the_order(shop, capsys):
    res = _run(capsys, probing=probe.Probe(f"{sys.executable} probe.py"))
    order = [f["symbol"].split("@")[0] for f in res["weakest"]["functions"]]
    assert order == ["price", "shipping"] and res["weakest"]["functions"][0]["proven"] > 0 == res["weakest"]["functions"][1]["proven"]
    left = [r for f in res["functions"] for r in f.get("rows", []) if r["outcome"] == "survived" and f["symbol"].startswith("shipping")]
    judgments.record([[r["id"], "harmless"] for r in left], "one parcel size", False, shop)
    capsys.readouterr()
    said = _run(capsys, fmt="md")
    table = said.split("Where the tests are weakest:\n")[1].splitlines()
    assert table[1].split()[0].startswith("shop.py:price") and table[2].split()[-1] == str(len(left))
    assert "judged harmless or noise" in table[0]


def test_one_function_has_no_table_and_cold_runs_do_not_know_the_lines(shop, capsys):
    command.run("shop.py:price", PYTEST, jobs=2, fmt="json")
    assert "weakest" not in json.loads(capsys.readouterr().out)
    res = _run(capsys, cold=True)
    assert all(f["no_test_runs_it"] is None for f in res["weakest"]["functions"])


def test_a_shared_constant_counts_once_by_kind_and_a_mutant_that_did_not_run_never():
    row = {"id": "m1", "kind": "swap-constant", "outcome": "survived"}
    fns = [{"file": "shop.py", "symbol": s, "rows": [row, {"id": "m2", "kind": "swap-constant", "outcome": "not-run"}]} for s in ("a", "b")]
    w = weakest.table({"functions": fns})
    assert w["kinds"] == [{"kind": "swap-constant", "survivors": 1, "mutants": 1}]
    assert [f["mutants"] for f in w["functions"]] == [1, 1]


def test_a_long_table_is_cut_and_says_so():
    row = {"id": "m1", "kind": "negate", "outcome": "survived"}
    fns = [{"file": "shop.py", "symbol": f"f{i}", "rows": [row]} for i in range(20)]
    said = weakest.lines({"weakest": weakest.table({"functions": fns})})
    assert len(said) == 2 + 1 + weakest.SHOW + 1 + 1 and "5 more (weakest in the receipt)" in said[-2]


def test_a_mutant_without_a_verdict_is_no_survivor_and_its_function_is_not_clean(shop, capsys):
    (shop / "test_shop.py").write_text(TESTS + "    shipping(1)\n")  # each line of shipping runs, so none of its mutants has a verdict
    res = _run(capsys, no_confirm=True)
    fns = {f["symbol"].split("@")[0]: f for f in res["functions"]}
    w = {f["symbol"].split("@")[0]: f for f in res["weakest"]["functions"]}
    for name, f in w.items():
        said = [r["outcome"] for r in fns[name]["rows"] if r["kind"] != "control"]
        assert (f["survivors"], f["no_verdict"]) == (said.count("survived"), sum(o in confirm.PUT_OFF for o in said))
    assert w["shipping"]["survivors"] == 0 < w["shipping"]["no_verdict"] and "double" not in w
    assert res["weakest"]["without_survivor"] == 1 and res["weakest"]["kinds"] == []
    said = "\n".join(weakest.lines(res))
    assert "no verdict yet" in said and "and 1 function with no survivor" in said and "Kinds of change" not in said
