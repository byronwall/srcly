"""srcly mutate --probe: which survivors change what the code does."""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import types

import pytest

from app.services.mutate import command, probe, progress

SHOP = '''\
"""Prices of a small shop."""
import sys


def price(total, member, parcels=1):
    if total <= 0:
        raise ValueError("nothing to pay")
    if total > 100 and member:
        total = total - 10
    if parcels > 50:
        total = total + 7
    sys.stderr.write("priced\\n")
    return total


def label(name):
    if len(name) > 12:
        return name[:12]
    return name
'''

TESTS = '''\
from shop import label, price


def test_price():
    assert price(200, True) > 0
    assert price(3, False) > 0


def test_label():
    assert label("tea")
'''

PROBE = '''\
from shop import price

for total in (1, 2, 99, 100, 101, 102, 500):
    for member in (False, True):
        print(total, member, price(total, member))
'''

# This test never takes a member's discount, so any change to it survives.
NO_MEMBER = "from shop import price\n\n\ndef test_price():\n    assert price(3, False) == 3\n"

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
RUN = f"{sys.executable} probe.py"


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    root = tmp_path / "shop"
    root.mkdir()
    (root / "shop.py").write_text(SHOP)
    (root / "test_shop.py").write_text(TESTS)
    (root / "probe.py").write_text(PROBE)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    monkeypatch.chdir(root)
    return root


def _run(capsys, text=RUN, at="shop.py:price", cmd=PYTEST, most=None, only=None, **kw) -> dict:
    command.run(at, cmd, fmt="json", probing=probe.Probe(text, most, only), **{"jobs": 2, **kw})
    return json.loads(capsys.readouterr().out)


def _rows(res) -> list[dict]:
    return [r for f in res.get("functions", [res]) for r in f["rows"] if r["kind"] != "control"]


def _verdicts(res) -> dict[tuple, str]:
    return {(r["line"], r["kind"], r["new"]): r["probe"]["verdict"] for r in _rows(res) if "probe" in r}


def _edit(capsys, old, new, text=RUN, **kw) -> dict:
    """The row of one survivor written by hand."""
    return _rows(_run(capsys, text, at=None, replaces=[f"shop.py:{old}::{new}"], **kw))[0]


# --- verdicts -------------------------------------------------------------------------------------------------------


def test_a_probe_tells_survivors_that_change_the_output_from_the_rest(shop, capsys):
    res = _run(capsys)
    got = _verdicts(res)
    survivors = [r for r in _rows(res) if r["outcome"] == "survived"]
    assert survivors and all("probe" in r for r in survivors)
    assert all("probe" not in r for r in _rows(res) if r["outcome"] != "survived")
    assert got[8, "off-by-one", ">="] == "proven"  # a member's 100
    assert {v for (line, *_), v in got.items() if line == 11} == {"not-reached"}  # no parcel count over 50
    hit = next(r["probe"] for r in survivors if (r["line"], r["new"]) == (8, ">="))
    assert hit["diff"] == ['output line 8: "100 True 100" → "100 True 90"']
    assert res["probe"]["counts"]["proven"] == sum(r["probe"]["verdict"] == "proven" for r in survivors)
    assert res["probe"]["reach"] == "lines"
    assert (shop / "shop.py").read_text() == SHOP


def test_the_report_puts_proven_survivors_first_and_never_calls_the_same_output_equivalent(shop, capsys):
    command.run("shop.py:price", PYTEST, probing=probe.Probe(RUN), jobs=2)
    out = capsys.readouterr().out
    assert re.search(r"Probe \(.*probe\.py\): of \d+ survivors, \d+ proven to change the output", out)
    assert 'PROVEN: output line 8: "100 True 100" → "100 True 90"' in out
    assert out.index("PROVEN") < out.index("the probe does not run line 11")
    general = "A survivor can be equivalent (no caller tells it apart) or move only an exact threshold."  # of any list of survivors
    assert out.count(general) == 1 and "equivalent" not in out.replace(general, "")


def test_the_same_output_is_still_a_lead_and_other_standard_error_is_a_note(shop, capsys):
    row = _edit(capsys, '"priced\\n"', '"PRICED\\n"')
    assert row["probe"]["verdict"] == "same" and row["probe"]["stderr"]
    assert probe.mark(row) == ["same output, still a lead, but it prints something else to standard error"]


def test_an_exit_code_alone_proves_a_change(shop, capsys):
    (shop / "probe.py").write_text("import sys\nfrom shop import price\nprint('ran')\nsys.exit(price(101, True) != 91)\n")
    row = _edit(capsys, "total - 10", "total - 9")
    assert row["probe"]["verdict"] == "proven" and row["probe"]["why"] == "exit code 0 → 1"


@pytest.mark.parametrize(("new", "said"), [
    ("total.x", "the probe fails with AttributeError: 'int' object has no attribute 'x'"),
    ("__import__('os').abort()", "the probe died with SIGABRT"),
])
def test_a_probe_that_dies_is_a_crash_not_a_difference(shop, capsys, new, said):
    (shop / "test_shop.py").write_text(NO_MEMBER)
    row = _edit(capsys, "total - 10", new)
    assert row["outcome"] == "survived"
    assert (row["probe"]["verdict"], row["probe"]["why"]) == ("crashed", said)


def test_a_change_that_hangs_the_probe_runs_out_of_time_twice_and_proves_nothing(shop, capsys, monkeypatch):
    monkeypatch.setattr(probe, "MIN_LIMIT", 1.0)
    (shop / "test_shop.py").write_text(NO_MEMBER)
    row = _edit(capsys, "total - 10", "[0 for _ in iter(int, 1)]")
    assert row["probe"]["verdict"] == "timeout"


def test_two_runs_that_disagree_prove_nothing(shop, capsys):
    (shop / "test_shop.py").write_text(NO_MEMBER)
    row = _edit(capsys, "total - 10", "total - __import__('time').time_ns()")
    assert row["probe"]["verdict"] == "unstable"


def test_a_change_that_leaves_something_behind_is_withdrawn(shop, capsys):
    (shop / "test_shop.py").write_text(NO_MEMBER)
    (shop / "probe.py").write_text("import os\nfrom shop import price\nprint(price(101, True), os.path.exists('left'))\n")
    row = _edit(capsys, "total - 10", "(open('left', 'w').close(), total - 9)[1]")
    assert row["probe"]["verdict"] == "unstable"


def test_a_difference_goes_when_the_clean_probe_changes_afterwards(shop, capsys):
    # Both runs of the changed code agree; only the clean run after them shows that the copy is no longer clean.
    (shop / "test_shop.py").write_text(NO_MEMBER)
    (shop / "probe.py").write_text("import os\nfrom shop import price\nn = price(101, True)\nprint(n, os.path.exists('left') and n == 91)\n")
    row = _edit(capsys, "total - 10", "(open('left', 'w').close(), total - 9)[1]")
    assert row["probe"]["verdict"] == "unstable" and "no longer printed the clean output" in row["probe"]["why"]


# --- the clean probe ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("script", "said"), [
    ("import time\nprint('a')\nprint(time.time_ns())", "prints something else each time.*output line 2"),
    ("print({'tea', 'milk', 'bread', 'eggs', 'salt', 'rice', 'oil', 'jam'})", "prints something else each time"),
    ("print('a')\nraise SystemExit(3)", "it exited 3"),
    ("import shop", "it printed nothing"),
    ("import nowhere", "ModuleNotFoundError"),
])
def test_a_probe_that_proves_nothing_stops_the_run_before_any_test(shop, capsys, monkeypatch, script, said):
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    (shop / "probe.py").write_text(script + "\n")
    (shop / "test_shop.py").write_text("import shop  # noqa: F401\nraise RuntimeError('a test ran')\n")
    with pytest.raises(SystemExit) as e:
        _run(capsys)
    assert re.search(said, str(e.value), re.S)


def test_a_command_that_is_not_there_says_how_to_start_one(shop, capsys):
    with pytest.raises(SystemExit, match="did not start.*as you start the tests"):
        _run(capsys, "no-such-python probe.py")


def test_the_commands_shape():
    assert probe.parse("python 'a b.py' -n 3") == ["python", "a b.py", "-n", "3"]
    assert probe.parse("SEED=1 python p.py") == ["env", "SEED=1", "python", "p.py"]
    for bad in ("python p.py | sort", "python p.py > out", "", "python 'p.py"):
        with pytest.raises(SystemExit):
            probe.parse(bad)
    assert probe.asked(None, None, None) is None
    with pytest.raises(SystemExit, match="go with --probe"):
        probe.asked(None, 3, None)


@pytest.mark.parametrize("where", ["ignored", "outside", "relative"])
def test_a_script_the_copy_lacks_still_runs_the_changed_code(shop, capsys, where):
    (shop / "probe.py").unlink()
    (shop / ".gitignore").write_text("scratch/\n")
    folder = shop / "scratch" if where == "ignored" else shop.parent / "elsewhere"
    folder.mkdir()
    (folder / "probe.py").write_text(PROBE)
    at = {"ignored": "scratch/probe.py", "outside": str(folder / "probe.py"), "relative": "../elsewhere/probe.py"}[where]
    res = _run(capsys, f"{sys.executable} {at}")
    assert _verdicts(res)[8, "off-by-one", ">="] == "proven"
    assert res["probe"]["copied"] == (["scratch/probe.py"] if where == "ignored" else [])


# --- which lines the probe runs -------------------------------------------------------------------------------------


def test_lines_run_in_a_child_python_count(shop, capsys):
    (shop / "inner.py").write_text(PROBE)
    (shop / "probe.py").write_text("import subprocess, sys\nsubprocess.run([sys.executable, 'inner.py'], check=True)\n")
    res = _run(capsys)
    assert res["probe"]["reach"] == "lines" and _verdicts(res)[8, "off-by-one", ">="] == "proven"


def test_with_a_child_srcly_cannot_watch_no_line_is_called_unreached(shop, capsys):
    (shop / "probe.py").write_text("import subprocess, sys\nsubprocess.run([sys.executable, '-I', '-c', 'pass'])\n" + PROBE)
    res = _run(capsys)
    assert res["probe"]["reach"] == "unknown" and "cannot watch" in res["probe"]["notes"][0]
    assert "not-reached" not in _verdicts(res).values()


def test_a_probe_that_loads_an_installed_copy_of_the_file_names_it(shop, capsys):
    pkg, other = shop / "store", shop.parent / "installed" / "store"
    for folder in (pkg, other):
        folder.mkdir(parents=True)
        (folder / "__init__.py").write_text("")
        (folder / "shop.py").write_text(SHOP)
    (shop / "test_shop.py").write_text(TESTS.replace("from shop", "from store.shop"))
    (shop / "probe.py").write_text(f"import sys\nsys.path.insert(0, {str(other.parent)!r})\n" + PROBE.replace("from shop", "from store.shop"))
    res = _run(capsys, at="store/shop.py:price")
    assert set(_verdicts(res).values()) == {"not-reached"}
    why = next(r["probe"]["why"] for r in _rows(res) if "probe" in r)
    assert why == f"the probe never loads store/shop.py; it loads {os.path.realpath(other / 'shop.py')}"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_without_a_map_of_lines_a_throw_tells_whether_the_probe_notices_the_function(shop, capsys):
    (shop / "fee.mjs").write_text('''\
export function fee(n) {
  if (n > 10) return 5;
  return n + 1;
}

export function spare(n) {
  if (n > 10) return 5;
  return n + 1;
}
''')
    (shop / "fee.test.mjs").write_text('''\
import test from "node:test";
import assert from "node:assert";
import { fee, spare } from "./fee.mjs";

test("fee", () => assert.ok(fee(3) > 0));
test("spare", () => assert.ok(spare(3) > 0));
''')
    (shop / "probe.mjs").write_text('import { fee } from "./fee.mjs";\nfor (const n of [1, 10, 11, 12]) console.log(n, fee(n));\n')
    res = _run(capsys, "node probe.mjs", at=["fee.mjs:fee", "fee.mjs:spare"], cmd=["node", "--test"], tests=["fee.test.mjs"])
    by = {f["symbol"].split("@")[0]: {r["probe"]["verdict"] for r in f["rows"] if "probe" in r} for f in res["functions"]}
    assert by["spare"] == {"not-reached"}
    assert "proven" in by["fee"] and "not-reached" not in by["fee"]


# --- which survivors, and when --------------------------------------------------------------------------------------


def _target(rows):
    return types.SimpleNamespace(rel_top="shop.py", result={"rows": rows}, by_id={r["id"]: object() for r in rows})


def _row(mid, statement, rank, lead=True, outcome="survived"):
    return {"id": mid, "kind": "x", "outcome": outcome, "statement": statement, "rank": rank, "lead": lead}


def test_one_survivor_of_each_statement_comes_before_a_second_and_low_signal_ones_last():
    rows = [_row("a1", 3, 1), _row("a2", 3, 2), _row("low", 9, 5, lead=False), _row("b1", 7, 3), _row("b2", 7, 4),
            _row("dead", 7, 0, outcome="killed"), _row("new", 8, 6, outcome="unconfirmed")]
    items = probe.Probe("x")._items([_target(rows)])
    assert [i.rows[0]["id"] for i in items] == ["a1", "b1", "new", "a2", "b2", "low"]


def test_an_unconfirmed_mutant_is_probed_and_is_still_no_survivor(shop, capsys):
    res = _run(capsys, no_confirm=True)
    rows = [r for r in _rows(res) if r["outcome"] == "unconfirmed"]
    assert rows and res["probe"]["unconfirmed"] == len(rows) and "proven" in {r["probe"]["verdict"] for r in rows}
    command.run("shop.py:price", PYTEST, probing=probe.Probe(RUN), jobs=2, no_confirm=True)
    out = capsys.readouterr().out
    assert f"{len(rows)} unconfirmed mutant" in out.split("Probe (")[1].split("\n")[0]
    assert "An unconfirmed mutant is no survivor yet, also when it is proven" in out
    assert "PROVEN: " in out.split("Passed in memory, not confirmed, in ")[1]


def test_a_mutant_two_functions_list_is_probed_once():
    rows = [_row("same", 1, 1)]
    items = probe.Probe("x")._items([_target(rows), _target([dict(rows[0])])])
    assert len(items) == 1 and len(items[0].rows) == 2


def test_a_limit_and_a_choice_of_ids_leave_the_rest_named(shop, capsys):
    res = _run(capsys, most=1)
    ran = [r for r in _rows(res) if r.get("probe", {}).get("verdict") in ("proven", "same", "crashed")]
    left = [r for r in _rows(res) if r.get("probe", {}).get("verdict") == "not-probed"]
    assert len(ran) == 1 and left and {r["probe"]["why"] for r in left} == {"--probe-limit 1"}
    res = _run(capsys, only=[left[0]["id"]])
    assert [r["id"] for r in _rows(res) if r.get("probe", {}).get("verdict") not in (None, "not-probed", "not-reached")] == [left[0]["id"]]


def test_an_interrupt_keeps_what_was_proven_and_says_what_was_not_probed(shop, capsys, monkeypatch):
    (shop / "probe.py").write_text("import time\ntime.sleep(0.3)\n" + PROBE)
    one = probe.Probe._one
    ran = []

    def stop(self, s, item, alone):
        done = one(self, s, item, alone)
        ran.append(item)
        if len(ran) == 1:
            threading.Timer(0.1, lambda: os.kill(os.getpid(), signal.SIGINT)).start()
        return done

    monkeypatch.setattr(probe.Probe, "_one", stop)
    with pytest.raises(KeyboardInterrupt):
        _run(capsys, jobs=1)
    res = json.loads(capsys.readouterr().out)
    got = [r["probe"] for r in _rows(res) if "probe" in r]
    assert any(p["verdict"] in ("proven", "same") for p in got)
    assert {p["why"] for p in got if p["verdict"] == "not-probed"} == {"the run was interrupted"}


def test_resume_can_add_a_probe_without_running_a_test_again(shop, capsys):
    script = (shop / "probe.py").read_text()
    (shop / "probe.py").unlink()
    command.run("shop.py:price", PYTEST, fmt="json", jobs=2)
    first = json.loads(capsys.readouterr().out)
    (shop / "probe.py").write_text(script)
    command.run(None, [], fmt="json", carry_on=first["run"]["id"], probing=probe.Probe(RUN), jobs=2)
    res = json.loads(capsys.readouterr().out)
    assert res["resumed"]["again"] == 0 and res["resumed"]["reused"] == len(_rows(first))
    assert "proven" in _verdicts(res).values()
    kept = [json.loads(line) for line in (progress.runs_dir() / first["run"]["id"] / "probes.jsonl").read_text().splitlines()]
    assert {k["id"] for k in kept} == {r["id"] for r in _rows(res) if "probe" in r}


# --- words ----------------------------------------------------------------------------------------------------------


def _out(stdout="", stderr="", code=0):
    return probe.Out(stdout.encode(), stderr.encode(), code)


def test_a_difference_is_shown_where_it_starts():
    assert probe.differ(_out("a\nb\n"), _out("a\nc\n")) == ['output line 2: "b" → "c"']
    assert probe.differ(_out("a\nb\n"), _out("a\n")) == ['output line 2: "b" → nothing (2 lines → 1)']
    assert probe.differ(_out("a"), _out("a\n")) == ["the output differs only in its line ends"]
    assert probe.differ(_out("a"), _out("b", code=2)) == ['output line 1: "a" → "b"', "exit code 0 → 2"]
    long = probe.differ(_out("x" * 500 + "1"), _out("x" * 500 + "2"))[0]
    assert "1" in long.split("→")[0][15:] and len(long) < 260


def test_only_an_exception_nobody_caught_is_a_crash():
    trace = "Traceback (most recent call last):\n  File ...\nKeyError: 'tea'\n"
    clean = _out("a")
    assert probe.uncaught(_out("a", trace, 1), clean) == "the probe fails with KeyError: 'tea'"
    assert probe.uncaught(_out("a", "", 1), clean) == ""
    assert probe.uncaught(_out("a", trace, 1), _out("a", trace)) == ""
    assert probe.uncaught(_out("a", "TypeError: x\n    at f\n\nNode.js v22.1.0\n", 1), clean) == "the probe fails with TypeError: x"
    assert probe.uncaught(_out("a", "", -11), clean) == "the probe died with SIGSEGV"


# --- edits the caller wrote ------------------------------------------------------------------------------------------

EDITS = ["shop.py:return total::return -total", "shop.py:total - 10::total - 11", "shop.py:nothing to pay::no"]


def test_every_edit_the_caller_wrote_says_what_it_changes_caught_or_not(shop, capsys):
    got = _run(capsys, at=None, replaces=EDITS)
    by = {r["new"]: r for r in _rows(got)}
    killed, lived, same = by["return -total"], by["total - 11"], by["no"]
    assert [r["outcome"] for r in (killed, lived, same)] == ["killed", "survived", "survived"]
    assert [r["probe"]["verdict"] for r in (killed, lived, same)] == ["proven", "proven", "same"]
    assert got["probe"]["survivors"] == 2 and got["probe"]["edits"] == {"proven": 1}
    command.run(None, PYTEST, replaces=EDITS, jobs=2, probing=probe.Probe(RUN))
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if " killed " in x and "return -total" in x)
    assert "test_shop.py::" in line and line.endswith(killed["probe"]["why"]) and "→" in killed["probe"]["why"]
    assert "It also ran on the 1 edit of yours that is no survivor: 1 proven to change the output." in out


def test_edits_that_are_all_caught_are_shown_too_and_a_limit_takes_survivors_first(shop, capsys):
    got = _run(capsys, at=None, replaces=EDITS[:1])
    assert got["probe"]["survivors"] == 0 and got["probe"]["edits"] == {"proven": 1} and "self_check" not in got["probe"]
    said = "\n".join(probe.lines(got))
    assert "there is no survivor to probe." in said and "It also ran on the 1 edit of yours" in said
    got = _run(capsys, at=None, replaces=EDITS[:2], most=1)
    assert got["probe"]["counts"] == {"proven": 1} and got["probe"]["edits"] == {"not-probed": 1}


def test_srclys_own_caught_mutants_are_not_listed_with_the_edits(shop, capsys):
    got = _run(capsys)
    assert "edits" not in got["probe"] and not any("probe" in r for r in _rows(got) if r["outcome"] == "killed")


def test_an_edit_that_makes_a_test_skip_shows_its_change_and_one_that_does_not_parse_does_not_run(shop, capsys):
    (shop / "test_shop.py").write_text("import pytest\n" + TESTS.replace(
        "    assert price(200, True) > 0", "    if price(200, True) != 190:\n        pytest.skip('no such price')"))
    edits = ["shop.py:total - 10::total - 11", "shop.py:return total::return ((total"]
    got = _run(capsys, at=None, replaces=edits)
    by = {r["new"]: r for r in _rows(got)}
    skips, broken = by["total - 11"], by["return ((total"]
    assert skips["outcome"] == broken["outcome"] == "not-a-kill" and skips["probe"]["verdict"] == "proven" and "probe" not in broken
    command.run(None, PYTEST, replaces=edits, jobs=2, probing=probe.Probe(RUN))
    out = capsys.readouterr().out.split("Your other edits")[1]
    assert skips["probe"]["why"] in out and "did not run to the end" in out.split("\n")[1]
