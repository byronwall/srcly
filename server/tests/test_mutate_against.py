"""srcly mutate --against: an earlier run's mutants, with the tests as they are now."""

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from app.services.mutate import against, command, confirm, holdout, probe, progress, resume

SHOP = '''\
def price(total, member):
    if total > 100 and member:
        total = total - 10
    return total


def shipping(weight):
    if weight > 20:
        return 9
    return 4
'''

TESTS = '''\
from shop import price, shipping


def test_price():
    assert price(200, True) == 190


def test_shipping():
    assert shipping(30) == 9
'''

EDGE = '''\
from shop import price


def test_a_guest_pays_all():
    assert price(200, False) == 200


def test_the_limit_itself():
    assert price(100, True) == 100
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
    subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", "commit", "-qm", "shop"], cwd=root, check=True)
    monkeypatch.chdir(root)
    return root


def _first(capsys, **kw) -> dict:
    command.run(None, PYTEST, within=["shop.py"], jobs=2, fmt="json", **kw)
    return json.loads(capsys.readouterr().out)


def _again(capsys, name="last", fmt="json", **kw):
    command.run(None, [], compare=name, jobs=2, fmt=fmt, **kw)
    out = capsys.readouterr().out
    return json.loads(out) if fmt == "json" else out


def _rows(res) -> dict[str, dict]:
    return {r["id"]: r for f in res["functions"] for r in f["rows"] if r["kind"] != "control"}


def test_new_tests_are_counted_on_the_same_mutants_and_the_earlier_record_stays(shop, capsys):
    was = _first(capsys)
    record = progress.runs_dir() / was["run"]["id"]
    kept = {f.name: f.read_bytes() for f in record.iterdir()}
    (shop / "test_edge.py").write_text(EDGE)
    now = _again(capsys)
    a, old, new = now["against"], _rows(was), _rows(now)
    assert old.keys() == new.keys() and a["run"] == was["run"]["id"] != now["run"]["id"]
    both = [(old[i]["outcome"], new[i]["outcome"]) for i in old]
    assert a["newly_caught"] == both.count(("survived", "killed")) > 0
    assert a["still_survive"] == both.count(("survived", "survived")) > 0
    assert a["caught_both"] == both.count(("killed", "killed")) > 0
    assert a["no_longer_caught"] == a["new"] == 0 and a["not_comparable"] == {} and len(both) == a["mutants"]
    assert all(new[i]["before"] == old[i]["outcome"] for i in new)
    assert a["inputs"] == ["test_edge.py is new", "the list of tests changed"]
    assert {f.name: f.read_bytes() for f in record.iterdir()} == kept


def test_a_lost_check_is_named_and_a_report_ends_with_its_run(shop, capsys):
    command.run(None, PYTEST, within=["shop.py"], jobs=2)
    said = capsys.readouterr().out
    (shop / "test_shop.py").write_text(TESTS.replace("== 190", "> 0"))
    now = _again(capsys, said.split("This run is ")[1].split(".")[0], fmt="md")
    head, rest = now.split("  Since then: test_shop.py changed.")
    lost = rest.split("no longer caught:\n")[1].split("  0 caught" if "  0 caught" in rest else " caught both")[0]
    assert "shop.py:3" in lost and "%" not in rest.split("caught both")[0]
    assert "  0 newly caught\n" in rest


def test_a_moved_function_compares_and_a_changed_one_does_not(shop, capsys):
    was = _first(capsys)
    (shop / "shop.py").write_text('"""The shop."""\n\n\n' + SHOP.replace("return 4", "return 5"))
    a = _again(capsys)["against"]
    moved = sum(1 for f in was["functions"] if f["symbol"].startswith("price") for r in f["rows"] if r["kind"] != "control")
    assert a["still_survive"] + a["caught_both"] == moved > 0
    assert a["not_comparable"] == {"the code changed since": a["mutants"] - moved}
    assert list(a["changed_code"]) == ["shop.py:shipping"] and a["new"] > 0 == a["newly_caught"]


@pytest.mark.parametrize("moved", [False, True])
def test_held_out_mutants_are_counts_even_when_their_lines_moved(shop, capsys, moved):
    was = _first(capsys, hold_out=50)
    (shop / "test_edge.py").write_text(EDGE)
    if moved:
        (shop / "shop.py").write_text("\n\n" + SHOP)
    command.run(None, PYTEST, within=["shop.py"], list_only=True, fmt="json")
    planned = [m for f in json.loads(capsys.readouterr().out)["functions"] for m in f["planned"] if m["kind"] != "control"]
    now = _again(capsys)
    h, text = now["against"]["held_out"], json.dumps(now)
    named = {m["id"] for m in planned if m["id"] in text}
    assert h["set_aside"] == was["held_out"]["mutants"] == h["caught"] + h["survived"] + h["unclear"] > 0
    assert len(named) == len(planned) - h["set_aside"] == now["against"]["mutants"] == sum(now["counts"].values())
    record = (progress.runs_dir() / now["run"]["id"] / progress.ROWS).read_text()
    hidden = {m["id"] for m in planned} - named
    assert not any(i in record for i in hidden)
    said = _again(capsys, fmt="md", name=now["run"]["id"])  # a round later they are still apart
    assert f"Held out then, and not listed here either: {h['set_aside']} ran" in said and not any(i in said for i in hidden)
    command.run(None, [], held_out=now["run"]["id"], fmt="json")
    assert set(_rows(json.loads(capsys.readouterr().out))) == hidden


def test_one_function_compares_as_a_whole_file_does(shop, capsys):
    command.run("shop.py:price", PYTEST, jobs=2, hold_out=40, fmt="json")
    was = json.loads(capsys.readouterr().out)
    (shop / "test_edge.py").write_text(EDGE)
    now = _again(capsys)
    a = now["against"]
    assert "functions" not in now and a["newly_caught"] > 0 and a["not_comparable"] == {}
    assert a["mutants"] == sum(was["counts"].values()) == sum(now["counts"].values()) == sum(r["kind"] != "control" for r in now["rows"])
    assert sum(a["held_out"][k] for k in ("caught", "survived", "unclear")) == was["held_out"]["mutants"] > 0


ONLY_COLD = '''\
import sys

from shop import price

WARM = any("warm_pytest" in (getattr(m, "__file__", None) or "") for m in list(sys.modules.values()))


def test_the_limit_itself():
    assert WARM or price(100, True) == 100
'''


def test_no_note_names_a_held_out_mutant(shop, capsys):
    (shop / "test_cold.py").write_text(ONLY_COLD)
    command.run("shop.py:price", PYTEST, jobs=2, fmt="json")
    assert any("the cold verdict stands" in n for n in json.loads(capsys.readouterr().out)["notes"])  # a note that names a mutant
    (shop / "test_cold.py").unlink()
    command.run("shop.py:price", PYTEST, jobs=2, hold_out=70, fmt="json")
    capsys.readouterr()
    (shop / "test_cold.py").write_text(ONLY_COLD)
    now = _again(capsys)
    seen = {f"line {r['line']} {r['kind']}:" for r in now["rows"]}
    named = [n.split(" warm")[0] for n in now["notes"] if "the cold verdict stands" in n]
    assert now["against"]["held_out"]["caught"] > 0 and set(named) <= seen


def test_what_a_probe_proved_then_is_counted(shop, capsys):
    (shop / "probe.py").write_text("from shop import price\nprint([price(t, m) for t in (99, 100, 101, 200) for m in (True, False)])\n")
    first = probe.Probe(f"{sys.executable} probe.py")
    was = _rows(_first(capsys, probing=first))
    (shop / "test_edge.py").write_text(EDGE)
    now = _again(capsys)
    proven = {i for i, r in was.items() if r.get("probe", {}).get("verdict") == "proven"}
    caught = {i for i in proven if _rows(now)[i]["outcome"] == "killed"}
    assert caught and now["against"]["newly_caught_proven"] == len(caught)
    assert now["against"]["still_survive_proven"] == len(proven - caught)


def test_another_worktree_compares_with_its_own_files(shop, capsys, monkeypatch):
    was = _first(capsys)
    tree = shop.parent / "tree"
    subprocess.run(["git", "worktree", "add", "-q", str(tree)], cwd=shop, check=True)
    (tree / "test_edge.py").write_text(EDGE)
    monkeypatch.chdir(tree)
    now = _again(capsys, was["run"]["id"])
    assert now["against"]["newly_caught"] > 0 and now["against"]["not_comparable"] == {}
    assert json.loads((progress.runs_dir() / now["run"]["id"] / "run.json").read_text())["top"] == str(tree.resolve())


def test_a_run_that_named_its_tests_needs_the_new_file_named(shop, capsys):
    was = _first(capsys, tests=["test_shop.py"])["run"]["id"]
    (shop / "test_edge.py").write_text(EDGE)
    assert _again(capsys, was)["against"]["newly_caught"] == 0
    assert _again(capsys, was, tests=["test_shop.py", "test_edge.py"])["against"]["newly_caught"] > 0


def test_a_function_without_a_result_now_is_not_comparable(shop, capsys):
    was = _first(capsys)
    (shop / "test_shop.py").write_text(TESTS.split("def test_shipping")[0])
    a = _again(capsys)["against"]
    n = sum(1 for f in was["functions"] if f["symbol"].startswith("shipping") for r in f["rows"] if r["kind"] != "control")
    assert sum(a["not_comparable"].values()) == n > 0 == a["no_longer_caught"]


def test_it_says_what_it_cannot_do(shop, capsys):
    with pytest.raises(SystemExit, match="--against: no run of this checkout"):
        _again(capsys)
    with pytest.raises(SystemExit, match="give only --tests"):
        command.run("shop.py:price", PYTEST, compare="last")
    was = _first(capsys)["run"]["id"]
    rows = progress.runs_dir() / was / progress.ROWS
    rows.write_text("".join(json.dumps({k: v for k, v in json.loads(line).items() if k != "code"}) + "\n" for line in rows.read_text().splitlines()))
    with pytest.raises(SystemExit, match="does not say which code"):
        _again(capsys, was)


def test_which_results_count_as_caught():
    crash = {"outcome": "crashed", "crash": {"cause": "mutant"}}
    assert [against.state(r) for r in ({"outcome": "killed"}, {"outcome": "timeout"}, crash)] == ["caught"] * 3
    assert against.state({"outcome": "survived"}) == "survived"
    unsteady = {"outcome": "crashed", "crash": {"cause": "unsteady"}}
    assert [against.state(r) for r in (unsteady, *({"outcome": o} for o in ("not-run", "not-a-kill", "unconfirmed")))] == [None] * 4


def test_a_held_out_mutants_digest_outlives_a_move():
    m = SimpleNamespace(kind="drop-guard", old="a", new="b")
    hold = holdout.Holdout(99.9)
    hold.split([m], lambda m: "m1", "price@3", lambda m: against.digest("shop.py", "price@3", m, {"text": "t", "at": 4}))
    assert hold.digests == {against.digest("shop.py", "price", m, {"text": "t", "at": 4})}


def _no_verdict(res) -> set[str]:
    return {i for i, r in _rows(res).items() if r["outcome"] in confirm.PUT_OFF}


def _unreached(res) -> int:
    """Without cold runs, only a mutant that no test reaches is a survivor."""
    left = [r for r in _rows(res).values() if r["outcome"] == "survived"]
    assert all(r["coverage"] == "none" for r in left)
    return len(left)


def test_cold_runs_after_the_new_tests_are_no_before(shop, capsys):
    was = _first(capsys, no_confirm=True)
    opened = _no_verdict(was)
    (shop / "test_edge.py").write_text(EDGE)
    command.run(None, [], confirm_run="last", jobs=2, fmt="json")
    late = _rows(json.loads(capsys.readouterr().out))
    assert late.keys() == opened and any(r["outcome"] == "killed" for r in late.values())
    now = _again(capsys, was["run"]["id"])
    a, new = now["against"], _rows(now)
    assert a["no_verdict_then"] == len(opened) == a["no_verdict_then_caught"] + a["no_verdict_then_survived"]
    assert a["no_verdict_then_caught"] > 0 == a["newly_caught"] and a["still_survive"] == _unreached(was)
    assert a["caught_both"] == a["mutants"] - len(opened) - _unreached(was)  # only what the earlier tests themselves caught
    assert {new[i]["before"] for i in opened} <= set(confirm.PUT_OFF) and "test_edge.py is new" in a["inputs"]


def test_cold_runs_before_the_new_tests_are_a_before(shop, capsys):
    was = _first(capsys, no_confirm=True)
    command.run(None, [], confirm_run="last", jobs=2, fmt="json")
    capsys.readouterr()
    (shop / "test_edge.py").write_text(EDGE)
    a = _again(capsys, was["run"]["id"])["against"]
    assert a["newly_caught"] > 0 < a["still_survive"] and a["no_verdict_then"] == a["no_verdict_now"] == 0
    assert a["inputs"] == ["test_edge.py is new", "the list of tests changed"]


@pytest.mark.parametrize("confirmed", [False, True])
def test_a_comparison_without_cold_runs_says_so_and_is_finished_later(shop, capsys, confirmed):
    was = _first(capsys)
    full = {k: v for k, v in _again(capsys)["against"].items() if k not in ("run", "started", "inputs")}
    now = _again(capsys, was["run"]["id"], no_confirm=True)
    a = now["against"]
    assert a["no_verdict_now"] == len(_no_verdict(now)) > 0
    assert a["still_survive"] == _unreached(now) < full["still_survive"]
    assert a["newly_caught"] == a["no_longer_caught"] == 0 and a["not_comparable"] == {}
    said = "\n".join(against.lines(now, str))
    assert f"have no verdict yet (--no-confirm), so nothing is compared. For their cold runs and a new comparison: srcly mutate --resume {now['run']['id']}" in said
    if confirmed:
        command.run(None, [], confirm_run=now["run"]["id"], jobs=2, fmt="json")
        assert "against" not in json.loads(capsys.readouterr().out)
    command.run(None, [], carry_on=now["run"]["id"], jobs=2, fmt="json")
    last = json.loads(capsys.readouterr().out)["against"]
    assert {k: v for k, v in last.items() if k not in ("run", "started", "inputs")} == full


def test_held_out_mutants_without_a_verdict_stay_a_number(shop, capsys):
    was = _first(capsys, hold_out=60)
    aside = set(json.loads((progress.runs_dir() / was["run"]["id"] / "run.json").read_text())["held"])
    now = _again(capsys, no_confirm=True)
    h, record = now["against"]["held_out"], progress.runs_dir() / now["run"]["id"]
    assert h["no_verdict"] > 0 == h["unclear"] and f", {h['no_verdict']} without a verdict yet" in "\n".join(against.lines(now, str))
    told = json.dumps(now) + (record / "rows.jsonl").read_text() + json.dumps(json.loads((record / "run.json").read_text()).get("order"))
    assert aside and not [i for i in aside if i in told]
    command.run(None, [], confirm_run=now["run"]["id"], jobs=2, fmt="json")
    assert not [i for i in aside if i in capsys.readouterr().out]
    asked = json.loads((record / "run.json").read_text())
    assert set(asked["held"]) == aside and len(asked["held_digests"]) == len(aside)


def test_a_report_without_verdicts_asks_for_them_before_new_tests(shop, capsys):
    command.run(None, PYTEST, within=["shop.py"], jobs=2, no_confirm=True)
    assert "says what they catch. Confirm first: a mutant without a verdict is not compared." in capsys.readouterr().out


def test_confirm_needs_the_folder_of_its_run_and_against_does_not(shop, capsys, monkeypatch):
    was = _first(capsys, no_confirm=True)["run"]["id"]
    other = shop.parent / "other"
    shop.rename(other)
    monkeypatch.chdir(other)
    with pytest.raises(SystemExit, match="--confirm .*the folder it ran from is gone"):
        command.run(None, [], confirm_run=was)
    assert _again(capsys, was)["against"]["no_verdict_then"] > 0


def test_confirm_and_against_do_not_mix(shop):
    with pytest.raises(SystemExit, match="--confirm runs a recorded run's mutants"):
        command.run(None, [], confirm_run="last", compare="last")


# --- what the base run's record can and cannot say ------------------------------------------------------------------


def test_tests_that_read_what_srcly_does_not_compare_still_name_the_changed_files(shop, capsys):
    (shop / "test_shop.py").write_text("import subprocess\n" + TESTS + "    subprocess.run(['true'])\n")
    _first(capsys)
    (shop / "test_edge.py").write_text(EDGE)
    out = _again(capsys, fmt="md")
    assert "  Since then: test_edge.py is new, the list of tests changed.\n" in out
    assert "  Something else may have changed too: the tests start a program (true), and srcly cannot tell what it reads.\n" in out
    assert int(out.split(" newly caught")[0].split()[-1]) > 0


def test_a_mutant_that_makes_a_test_skip_now_is_not_compared(shop, capsys):
    was = _first(capsys)
    caught = [r for f in was["functions"] if f["symbol"].startswith("shipping") for r in f["rows"] if r["kind"] != "control" and r["outcome"] == "killed"]
    (shop / "test_shop.py").write_text("import pytest\n" + TESTS.replace(
        "    assert shipping(30) == 9", "    if shipping(30) != 9:\n        pytest.skip('no rate')\n    assert shipping(30) > 0"))
    a = _again(capsys)["against"]
    assert a["not_comparable"] == {"gave no result now": len(caught)} and caught and a["no_longer_caught"] == 0


def test_two_comparisons_may_read_a_run_at_once_but_not_while_a_session_goes_on_with_it(shop, capsys):
    record = progress.runs_dir() / _first(capsys)["run"]["id"]
    one, two = against.Against(record.name, shop), against.Against(record.name, shop)
    assert one.rows == two.rows and not (record / "lock").exists()
    going = resume.load(record.name, shop)
    with pytest.raises(SystemExit, match="still running"):
        against.Against(record.name, shop)
    going.close()
    assert against.Against(record.name, shop).rows == one.rows
