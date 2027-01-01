"""srcly mutate: the operators on annotated fixtures, and whole runs on a small Python repo."""

import collections
import functools
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

import pytest

from app.services.mutate import command, edits, lifecycle, mutants, runners, undo

FIXTURES = Path(__file__).parent / "mutate_fixtures"  # outside fixtures/: the snapshot tests scan that


@pytest.fixture(autouse=True)
def _mutant_records(tmp_path, monkeypatch):
    # Each run records its mutants for --replay; keep them out of the user's cache.
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))


def _planned(file: str, symbol: str):
    plan = mutants.plan(FIXTURES / file, symbol)
    return plan, [(m.kind, m.line, m.old, m.new) for m in plan.mutants]


def test_typescript_operators_in_run_order():
    plan, got = _planned("ops.ts", "pick@2")
    assert got == [
        ("control", 3, "", 'throw new Error("srcly mutate control");\n  '),
        ("drop-guard", 3, "a < 0", "false"),  # an if with no else whose body returns
        ("return-value", 3, "-1", "undefined"),
        ("return-value", 5, "a", "undefined"),
        ("return-value", 14, "c + d + inner()", "undefined"),
        ("delete-call", 7, "xs.push(a);", ";"),
        ("swap-constant", 3, "1", "0"),  # `a < 0` → `a < 1` is off-by-one's `a <= 0`: left out
        ("swap-constant", 10, "1", "0"),
        ("swap-constant", 10, "2", "3"),
        ("swap-constant", 12, "0", "1"),
        ("swap-constant", 12, "0", "1"),
        ("off-by-one", 3, "<", "<="),
        ("off-by-one", 4, ">=", ">"),
        ("off-by-one", 9, ">", ">="),
        ("swap-logic", 4, "&&", "||"),
        ("swap-logic", 10, "||", "&&"),
        ("swap-eq", 10, "===", "!=="),  # inside `flag || a === b`: not the whole condition, so not negate's twin
        ("negate", 3, "a < 0", "!(a < 0)"),
        ("negate", 4, "a >= b && flag", "!(a >= b && flag)"),  # has an else: no drop-guard
        ("negate", 9, "b > a", "!(b > a)"),
        ("negate", 10, "flag || a === b", "!(flag || a === b)"),
    ]
    # `for` and `??` count as decision points but get no mutant; the arrow's `?:` is its own.
    assert plan.decision_points == 8
    assert plan.skipped == {"for": 1, "??": 1}
    assert plan.nested_functions == 1


def test_python_operators_in_run_order():
    plan, got = _planned("ops.py", "pick")
    assert got == [
        ("control", 4, "", 'raise RuntimeError("srcly mutate control")\n    '),  # after the docstring
        ("drop-guard", 4, "a < 0", "False"),
        ("return-value", 5, "-1", "None"),
        ("return-value", 7, "a", "None"),
        ("return-value", 20, "(flag or a == b) + nested()", "None"),
        ("delete-call", 9, "xs.append(a)", "pass"),
        ("swap-constant", 5, "1", "0"),  # `a < 1` would be off-by-one's twin
        ("swap-constant", 11, "1", "0"),
        ("off-by-one", 4, "<", "<="),
        ("off-by-one", 6, ">=", ">"),
        ("off-by-one", 10, ">", ">="),
        ("swap-logic", 6, "and", "or"),
        ("swap-logic", 20, "or", "and"),
        ("swap-eq", 20, "==", "!="),
        ("negate", 4, "a < 0", "not (a < 0)"),
        ("negate", 6, "a >= b and flag", "not (a >= b and flag)"),
        ("negate", 10, "b > a", "not (b > a)"),
        ("drop-clause", 6, "a >= b and ", ""),
        ("drop-clause", 6, " and flag", ""),
        ("drop-clause", 20, "flag or ", ""),
        ("drop-clause", 20, " or a == b", ""),
        ("drop-operand", 20, "(flag or a == b) + nested()", "(flag or a == b)"),
    ]
    assert plan.skipped == {"for": 1}
    assert plan.nested_functions == 1


def test_expression_body_control_and_symbol_forms():
    _, got = _planned("ops.ts", "shout")
    assert got[0] == ("control", 17, "(s.length > 3 ? s.toUpperCase() : s)", '(() => { throw new Error("srcly mutate control"); })()')
    assert [g[0] for g in got[1:]] == ["swap-constant", "off-by-one", "negate"]
    assert _planned("ops.ts", "Box.pick")[0].lines == (20, 22)
    with pytest.raises(mutants.SymbolError, match="2 functions match.*pick@2.*Box.pick@20"):
        mutants.plan(FIXTURES / "ops.ts", "pick")
    with pytest.raises(mutants.SymbolError, match="no function named missing"):
        mutants.plan(FIXTURES / "ops.ts", "missing")


def test_every_mutant_still_parses():
    from app.services.mutate.mutants import _parse

    for file, symbol in (("ops.ts", "pick@2"), ("ops.ts", "shout"), ("ops.py", "pick"), ("stmts.py", "save"), ("stmts.ts", "save")):
        src = (FIXTURES / file).read_bytes()
        for m in mutants.plan(FIXTURES / file, symbol).mutants:
            assert not _parse(FIXTURES / file, m.apply(src), mutants.language(FIXTURES / file)).has_error, (file, m)
            assert mutants.still_parses(FIXTURES / file, src, m.apply(src)) is None, (file, m)
            if m.kind == "regex" and file.endswith(".py"):
                re.compile(m.new)


STATEMENT_KINDS = ("delete-call", "return-value", "swap-eq", "swap-quantifier", "drop-await", "empty-except", "drop-kwarg",
                   "swap-constant", "string-literal", "regex")


def _statements(file: str, symbol: str):
    plan, got = _planned(file, symbol)
    return plan, [g for g in got if g[0] in STATEMENT_KINDS]


def test_python_statement_operators():
    plan, got = _statements("stmts.py", "save")
    regex = [g for g in got if g[0] == "regex"]
    assert [g for g in got if g[0] != "regex"] == [
        ("return-value", 26, '"bad"', "None"),
        ("return-value", 27, 'any(i.ok for i in items) and fresh != "" and key not in store', "None"),
        ("drop-kwarg", 17, "overwrite=True, ", ""),  # timeout=30 is a duration: neither dropped nor swapped
        ("string-literal", 26, "bad", ""),
        ("string-literal", 27, "", "srcly"),
        ("empty-except", 20, "store.rollback()\n        raise", "pass"),
        ("delete-call", 15, "await store.flush()", "pass"),  # a whole-statement await: delete-call, not drop-await
        ("delete-call", 17, "store.write(key, items, overwrite=True, timeout=30)", "pass"),
        ("delete-call", 19, "store.commit()", "pass"),
        ("delete-call", 21, "store.rollback()", "pass"),
        ("swap-constant", 5, "3", "4"),  # _LIMIT, a module constant save reads; _UNUSED is not read
        ("swap-constant", 17, "True", "False"),
        ("swap-eq", 27, "!=", "=="),  # `key is None` is a whole condition: negate already gives `is not`
        ("swap-eq", 27, "not in", "in"),
        ("swap-quantifier", 27, "any", "all"),
        ("drop-await", 16, "await store.read(key)", "store.read(key)"),
    ]
    # Nothing in log.info, span.outcome = ..., raise ValueError("no key") or the docstring; the except whose body only
    # logs is not emptied and stays a skipped decision point.
    assert plan.skipped == {"except": 1}
    assert {g[1] for g in regex} == {4} and ("regex", 4, "^[A-Za-z_][A-Za-z0-9_$]*", "^[A-Za-z_][A-Za-z0-9_]*") in regex
    assert len(regex) == 12


def test_typescript_statement_operators():
    plan, got = _statements("stmts.ts", "save")
    assert got == [
        ("regex", 2, "^[a-z0-9]+$", "[a-z0-9]+$"),
        ("regex", 2, "^[a-z0-9]+$", "^[0-9]+$"),
        ("regex", 2, "^[a-z0-9]+$", "^[\\w\\W]+$"),
        ("regex", 2, "^[a-z0-9]+$", "^[a-z0-9]*$"),
        ("regex", 2, "^[a-z0-9]+$", "^[a-z0-9]+"),
        ("regex", 2, "^[a-z0-9]+$", "^[a-z]+$"),
        ("return-value", 18, 'items.some((i) => i.ok) && key !== "" && true', "undefined"),
        ("string-literal", 18, "", "srcly"),
        ("empty-except", 11, "{\n    store.rollback();\n    throw e;\n  }", "{}"),
        ("delete-call", 7, "await store.flush();", ";"),
        ("delete-call", 8, "store.write(key, items);", ";"),
        ("delete-call", 10, "store.commit();", ";"),
        ("delete-call", 12, "store.rollback();", ";"),
        ("swap-constant", 3, "3", "4"),
        ("swap-constant", 18, "true", "false"),
        ("swap-eq", 18, "!==", "==="),
        ("swap-quantifier", 18, "some", "every"),
        ("drop-await", 7, "await store.flush()", "store.flush()"),  # TypeScript: the promise still runs, unordered
    ]
    # console.log and the throw's template message get none; the catch was emptied, so it is not skipped.
    assert plan.skipped == {}


def test_regex_operator():
    assert mutants._regex_mutants(r"[A-Za-z_][A-Za-z0-9_$]*") == [
        "[a-z_][A-Za-z0-9_$]*", "[A-Z_][A-Za-z0-9_$]*", "[A-Za-z][A-Za-z0-9_$]*",
        r"[\w\W][A-Za-z0-9_$]*",  # digit-first gap
        "[A-Za-z_][a-z0-9_$]*", "[A-Za-z_][A-Z0-9_$]*", "[A-Za-z_][A-Za-z_$]*", "[A-Za-z_][A-Za-z0-9$]*",
        "[A-Za-z_][A-Za-z0-9_]*",  # dollar gap
        r"[A-Za-z_][\w\W]*", "[A-Za-z_][A-Za-z0-9_$]+",
    ]
    assert mutants._regex_mutants(r"^\d+(?:\.\d+)?$") == [r"\d+(?:\.\d+)?$", r"^\d*(?:\.\d+)?$", r"^\d+(?:\.\d*)?$",
                                                          r"^\d+(?:\.\d+)$", r"^\d+(?:\.\d+)?"]
    assert mutants._regex_mutants("[^,]+?") == ["[,]+?"]  # a lazy quantifier keeps its +
    assert mutants._regex_mutants("[abc") == []  # not a pattern srcly reads
    # Escapes stay whole, and every candidate compiles.
    assert mutants._regex_mutants(r"[\x00-\x1f]+") == [r"[\w\W]+", r"[\x00-\x1f]*"]
    assert mutants._regex_mutants(r"[\p{L}\d]+", py=False) == [r"[\d]+", r"[\p{L}]+", r"[\w\W]+", r"[\p{L}\d]*"]
    assert mutants._regex_mutants("x++") == []  # possessive: `x+*` would not compile
    assert mutants._regex_mutants("[^]*x[ab]", py=False) == ["[^]+x[ab]", "[^]*x[b]", "[^]*x[a]", r"[^]*x[\w\W]"]
    assert mutants._regex_mutants("[a-z]+", doubled=True) == [r"[\\w\\W]+", "[a-z]*"]  # a plain string's backslash


def test_noise_filters(tmp_path):
    src = tmp_path / "quiet.py"
    src.write_text(
        "import re\n\n"
        "PAT = re.compile('\\\\d+')\n"  # an escaped pattern in a plain string: its text is not the regex
        "_ERR = 'missing'\nLIMIT = 5\nname = 'shadow'\n\n\n"
        "def f(x, logger, span, name):\n"
        "    emit_runtime_log('saved', level='info', count=1)\n"
        "    logger.warning('x %s', x)\n"
        "    span.status = 'error'\n"
        "    time.sleep(2)\n"
        "    set_error(x, 'Changes are not saved. Try again.')\n"
        "    run(x, 'SELECT name FROM models WHERE id = ?')\n"
        "    sys.stderr.write('oops')\n"
        "    if PAT.match(x) or x.LIMIT:\n"
        "        raise NotFoundError(_ERR, code=7)\n"
        "    err = ValueError('bad value given here')\n"
        "    return err\n"
    )
    got = [(m.kind, m.line, m.old) for m in mutants.plan(src, "f").mutants if m.kind in STATEMENT_KINDS]
    assert got == [
        ("return-value", 20, "err"),
        ("string-literal", 15, "SELECT name FROM models WHERE id = ?"),  # SQL is not prose
        ("delete-call", 13, "time.sleep(2)"),
        ("delete-call", 14, "set_error(x, 'Changes are not saved. Try again.')"),  # the call, but not its prose
        ("delete-call", 15, "run(x, 'SELECT name FROM models WHERE id = ?')"),
    ]  # _ERR is read only in a raise, LIMIT only as x.LIMIT, and name is a parameter: no constant mutant


def test_noise_filters_keep_real_logic(tmp_path):
    src = tmp_path / "real.py"
    src.write_text(
        "def f(user, stats, logs, catalog, x):\n"
        "    log_in(user)\n"
        "    y = math.log(x)\n"
        "    stats['wins'] = 0\n"
        "    logs.append(x)\n"
        "    catalog.info(x)\n"
        "    handle_error(x)\n"
        "    settle(6)\n"
        "    return run('git rev-parse HEAD')\n"
    )
    got = {(m.kind, m.old) for m in mutants.plan(src, "f").mutants if m.kind in STATEMENT_KINDS}
    for want in (("delete-call", "log_in(user)"), ("delete-call", "logs.append(x)"), ("delete-call", "catalog.info(x)"),
                 ("delete-call", "handle_error(x)"), ("swap-constant", "6"), ("string-literal", "wins"),
                 ("string-literal", "git rev-parse HEAD")):
        assert want in got, want


def test_duplicates_and_risky_rewrites_are_left_out(tmp_path):
    py = tmp_path / "d.py"
    py.write_text("def f(x):\n    g(b=1  # c\n      , c=2)\n    if x < 5:\n        return (None)\n    return x\n")
    got = [(m.kind, m.old, m.new) for m in mutants.plan(py, "f").mutants]
    assert ("drop-kwarg", "b=1  # c\n      , ", "") in got  # the comma past the comment goes too
    assert not any(k == "return-value" and o == "(None)" for k, o, _ in got)
    assert not any(k == "swap-constant" and o == "5" for k, o, _ in got)  # `x < 6` is off-by-one's `x <= 5`
    ts = tmp_path / "d.ts"
    ts.write_text("export async function f(a: any, b: any) {\n  const x = b\n  await (a)()\n  if ((a === b)) {\n"
                  "    return 1\n  }\n  try { g() } catch (e) { h() }\n  reject(new Error('timeout'))\n}\n")
    got = [(m.kind, m.old) for m in mutants.plan(ts, "f").mutants]
    assert not any(k == "drop-await" for k, _ in got)  # `(a)()` would join `b` above
    assert not any(k == "swap-eq" for k, _ in got)  # the whole condition, in two parentheses
    assert not any(k == "empty-except" for k, _ in got)  # the same change as deleting h()
    assert not any(k == "string-literal" and o == "timeout" for k, o in got)  # an Error's message


def test_typescript_in_is_not_swapped(tmp_path):
    ts = tmp_path / "x.ts"
    ts.write_text("export function f(o: object, k: string) {\n  const has = k in o && k == 'a';\n  return has;\n}\n")
    assert [(m.kind, m.old, m.new) for m in mutants.plan(ts, "f").mutants if m.kind == "swap-eq"] == [("swap-eq", "==", "!=")]


# --- whole runs ---------------------------------------------------------------------------------

MOD = '''\
def clamp(x, lo, hi):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def count_down(x):
    n = 0
    while x > 0:
        x -= 1
        n += 1
    return n


def unused(x):
    if x:
        return 1
    return 0
'''

TEST = '''\
from mod import clamp, count_down


def test_clamp():
    assert clamp(-5, 0, 10) == 0
    assert clamp(50, 0, 10) == 10
    assert clamp(5, 0, 10) == 5


def test_count_down():
    assert count_down(0) == 0
    assert count_down(3) == 3
'''


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "mod.py").write_text(MOD)
    (root / "test_mod.py").write_text(TEST)
    (root / "other.py").write_text("X = 1\n")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    monkeypatch.chdir(root)
    return root


PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


def _run(capsys, at, **kw) -> tuple[int, dict]:
    code = command.run(at, PYTEST, fmt="json", **kw)
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_run_outcomes_and_the_checkout_is_untouched(repo, capsys, cold):
    code, res = _run(capsys, "mod.py:clamp", cold=cold)
    assert code == 0, res
    assert res["runner"] == ("cold" if cold else "warm pytest")
    assert res["tests"] == ["test_mod.py"]
    rows = {(r["kind"], r["old"], r["new"]): r["outcome"] for r in res["rows"]}
    assert rows[("control", "", 'raise RuntimeError("srcly mutate control")\n    ')] == "killed"
    # `x < lo` → `<=` returns lo either way: an equivalent mutant survives. So does `x > hi` → `>=`.
    assert rows[("off-by-one", "<", "<=")] == "survived"
    assert rows[("off-by-one", ">", ">=")] == "survived"
    assert rows[("return-value", "lo", "None")] == "killed"
    assert res["counts"] == {"killed": 7, "survived": 2, "timeout": 0, "crashed": 0, "not-a-kill": 0, "not-run": 0, "unconfirmed": 0, "needs-cold": 0}
    assert (repo / "mod.py").read_text() == MOD


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_a_module_regex_the_function_reads_runs_through_the_guarded_path(repo, capsys, cold):
    # A real gap's shape: the tests fold a bare name and keep a quoted one, but never try `$` or a leading digit.
    names = 'import re\n\n_BARE = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")\n\n\ndef login(raw):\n' \
            '    return raw.upper() if _BARE.fullmatch(raw) else raw\n'
    (repo / "names.py").write_text(names)
    (repo / "test_names.py").write_text("from names import login\n\n\ndef test_login():\n"
                                        "    assert login('user_name') == 'USER_NAME'\n    assert login('a-b') == 'a-b'\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    code, res = _run(capsys, "names.py:login", cold=cold)
    assert code == 0, res
    rows = {(r["kind"], r["new"]): r["outcome"] for r in res["rows"]}
    assert rows[("regex", "[A-Za-z_][A-Za-z0-9_]*")] == "survived"  # the dollar gap
    assert rows[("regex", "[\\w\\W][A-Za-z0-9_$]*")] == "survived"  # the digit-first gap
    assert rows[("regex", "[A-Za-z_][A-Z0-9_$]*")] == "killed"  # `user_name` no longer folds
    assert {r["line"] for r in res["rows"] if r["kind"] == "regex"} == {3}
    assert all(r["function"] == "login" for r in res["rows"] if r["kind"] != "control")
    assert (repo / "names.py").read_text() == names


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_endless_loop_times_out_and_the_run_goes_on(repo, capsys, cold):
    code, res = _run(capsys, "mod.py:count_down", cold=cold, timeout=4.0)
    assert code == 0, res
    rows = {(r["kind"], r["old"]): r["outcome"] for r in res["rows"]}
    assert rows[("negate", "x > 0")] == "timeout"  # count_down(0) never ends
    assert rows[("off-by-one", ">")] == "killed"  # the run after the timeout still works
    assert [r["outcome"] for r in res["rows"] if (r["kind"], r["line"]) == ("swap-constant", 12)] == ["timeout"]  # x -= 0
    assert res["counts"]["timeout"] == 2


def test_na_when_the_tests_do_not_run_the_function(repo, capsys):
    code, res = _run(capsys, "mod.py:unused", cold=True)
    assert code == command.NA_EXIT
    assert "control mutant survived" in res["na"]
    assert res["counts"] == {"killed": 0, "survived": 0, "timeout": 0, "crashed": 0, "not-a-kill": 0, "not-run": 0, "unconfirmed": 0, "needs-cold": 0}
    assert [r["kind"] for r in res["rows"]] == ["control"]


WAITS = '''\
import time
import mod


def test_waits():
    try:
        mod.clamp(5, 0, 10)
    except RuntimeError:
        time.sleep(60)
'''


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_a_control_that_times_out_says_nothing_about_reach(repo, capsys, cold):
    # The throw stops what the test waits for (#1050): the run proves neither that the tests pass nor that they miss clamp.
    (repo / "test_mod.py").write_text(WAITS)
    code, res = _run(capsys, "mod.py:clamp", tests=["test_mod.py"], cold=cold, timeout=2.0)
    assert code == command.NA_EXIT and res["control"]["outcome"] == "timeout", res
    assert [(t["control"], t["reach"]) for t in res["tried"]] == [("timeout", "unknown")]
    assert "timed out" in res["na"] and "cannot tell whether test_mod.py reach clamp" in res["na"]
    text = command._format(res)
    assert "still pass" not in text and "do not c" not in text and "do not run" not in text, text


def test_a_sweep_says_why_each_function_has_no_result(repo, capsys):
    # #1051: a surviving control and a function with nothing to mutate are two reasons, and neither is "not run".
    (repo / "flat.py").write_text("def flat(x):\n    pass\n")
    (repo / "test_flat.py").write_text("from flat import flat\n\n\ndef test_flat():\n    assert flat(1) is None\n")
    at = ["mod.py:unused", "flat.py:flat"]
    assert command.run(at, PYTEST, tests=["test_mod.py", "test_flat.py"], fmt="json") == command.NA_EXIT
    res = json.loads(capsys.readouterr().out)
    assert res["na_reasons"] == {"control-survived": 1, "no-mutation-sites": 1}
    assert "1 function: no code to mutate" in res["na"]
    assert "1 function: the tests pass with a throw" in res["na"] and "run none" not in res["na"]


def test_na_when_no_test_is_listed_or_the_baseline_fails(repo, capsys):
    (repo / "other.py").write_text("def f(x):\n    if x:\n        return 1\n    return 0\n")
    code, res = _run(capsys, "other.py:f", cold=True)
    assert code == command.NA_EXIT and "no test file imports other.py" in res["na"]
    (repo / "test_mod.py").write_text("import mod, missing\n" + TEST)
    code, res = _run(capsys, "mod.py:clamp", cold=True)
    assert code == command.NA_EXIT and "the tests fail before any mutant" in res["na"]
    assert "rows" not in res


def test_the_run_moves_only_along_its_table():
    # The design's edges (lifecycle.py): mutate -> baseline is the next caller hop.
    allowed = {("plan", "copy"), ("plan", "report"), ("copy", "baseline"), ("baseline", "mutate"),
               ("baseline", "report"), ("mutate", "baseline"), ("mutate", "report")}
    for a in lifecycle.STATES:
        for b in lifecycle.STATES:
            life = lifecycle.Lifecycle({}, None)
            life.state = a
            if (a, b) in allowed:
                life.to(b)
                assert life.state == b
            else:
                with pytest.raises(RuntimeError, match=f"from {a} to {b}"):
                    life.to(b)
    cases = [(None, {}, "finished"), (None, {"na": "x"}, "na"), (None, {"_list": True}, "planned"),
             (SystemExit("srcly mutate: stop"), {}, "stopped"), (SystemExit(143), {}, "interrupted"),
             (KeyboardInterrupt(), {}, "interrupted"), (ValueError("boom"), {}, "error")]
    for exc, result, reason in cases:
        assert lifecycle.end_of(exc, result, "mutate")["reason"] == reason, (exc, result)


def test_every_exit_writes_its_receipt_and_the_planned_records(repo, tmp_path, capsys, monkeypatch):
    # #844: an N/A run saves a --replay record for each planned mutant, and a stopped or crashed run writes its receipt.
    tmp = tmp_path / "t"
    tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))
    command.run("mod.py:clamp", [], fmt="json", list_only=True)
    mid = next(m["id"] for m in json.loads(capsys.readouterr().out)["planned"] if m["kind"] != "control")
    (repo / "test_mod.py").write_text("import mod, missing\n" + TEST)
    receipt = tmp_path / "r.json"
    code, res = _run(capsys, "mod.py:clamp", cold=True, receipt=str(receipt))
    assert code == command.NA_EXIT
    assert json.loads(receipt.read_text())["end"] == {"reason": "na", "state": "baseline"} == res["end"]
    (repo / "test_mod.py").write_text(TEST)
    code, again = _caller(capsys, cmd=[], cold=True, replay=mid)
    assert code == 0 and again["replay"] == mid and len(again["rows"]) == 2, again
    with pytest.raises(SystemExit, match="nope.py not found"):
        command.run("mod.py:clamp", PYTEST, tests=["nope.py"], cold=True, fmt="json", receipt=str(receipt))
    end = json.loads(receipt.read_text())["end"]
    assert (end["reason"], end["state"]) == ("stopped", "plan") and "nope.py not found" in end["why"]
    assert command.caller.load(mid, repo)["tests"] == ["test_mod.py"]  # a stop while planning keeps the record

    def boom(self, timeout, **kw):
        raise ValueError("boom")

    monkeypatch.setattr(runners.Cold, "run", boom)
    with pytest.raises(ValueError):
        command.run("mod.py:clamp", PYTEST, cold=True, fmt="json", receipt=str(receipt))
    assert json.loads(receipt.read_text())["end"] == {"reason": "error", "state": "baseline", "why": "ValueError: boom"}
    assert not list(tmp.glob("srcly-mutate-*"))  # the crash removed its copy


def test_tests_through_callers_two_hops_up(repo, capsys):
    # No test imports inner.py; test_outer.py imports the caller's file but never calls describe, so its
    # control survives; test_top.py calls report → describe → sign two hops up, and kills it.
    for name, text in {
        "inner.py": "def sign(x):\n    if x < 0:\n        return -1\n    return 1\n",
        "outer.py": "from inner import sign\n\n\ndef describe(x):\n    return 'neg' if sign(x) < 0 else 'pos'\n\n\n"
                    "def other():\n    return 1\n",
        "top.py": "from outer import describe\n\n\ndef report(x):\n    return describe(x).upper()\n",
        "test_outer.py": "from outer import other\n\n\ndef test_other():\n    assert other() == 1\n",
        "test_top.py": "from top import report\n\n\ndef test_report():\n    assert report(-2) == 'NEG'\n    assert report(3) == 'POS'\n",
    }.items():
        (repo / name).write_text(text)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    code, res = _run(capsys, "inner.py:sign", cold=True)
    assert code == 0, res
    assert [(t["tests_from"], t["tests"], t["control"]) for t in res["tried"]] == [("callers (1 hop)", ["test_outer.py"], "survived")]
    assert (res["tests_from"], res["tests"]) == ("callers (2 hops)", ["test_top.py"])
    assert [c.split(" ")[1] for c in res["callers"]] == ["report"]
    assert res["rows"][0]["kind"] == "control" and res["rows"][0]["outcome"] == "killed"


def test_vitest_rules_unhandled_errors_kill_and_flags_need_cold():
    from app.services.mutate.runners import vitest_flags, vitest_outcome

    passing = {"numFailedTests": 0, "numPassedTests": 3, "numTotalTests": 3, "testResults": []}
    assert vitest_outcome(passing, 0)[0] == "survived"
    # `vitest run` exits 1 on an unhandled rejection even when every test passes: the suite caught it.
    assert vitest_outcome({**passing, "unhandledErrors": 1, "unhandledError": "boom"}, 0)[:2] == (
        "killed", "Vitest failed the run with every test passing: boom")
    assert vitest_outcome(passing, 1)[0] == "killed"
    # The warm worker reads no flag, so `--config` must send the run cold.
    assert vitest_flags(["./node_modules/.bin/vitest", "run"]) == []
    assert vitest_flags(["vitest", "run", "--config", "unit.ts"]) == ["--config", "unit.ts"]
    assert vitest_flags(["uv", "run", "pytest"]) == []


SCRIPTS = (
    '{"scripts": {"test": "vitest run", "glob": "node --test \'*.test.mjs\'", "e2e": "playwright test", '
    '"people": "vitest run src/lib/people", "chain": "vitest run && tsc"}}'
)
PICKS, UNREAD = "the command picks tests itself", "srcly runs Vitest, pytest, node --test or bun test"


# srcly owns the test list: a command that picks tests itself, or that srcly cannot read, stops before anything runs.
@pytest.mark.parametrize("cmd, why", [
    (PYTEST + ["test_mod.py"], PICKS),  # a path (X10)
    (PYTEST + ["test_mod.py::test_clamp"], PICKS),  # a node id
    (PYTEST + ["-k", "clamp"], PICKS),
    (PYTEST + ["-kclamp"], PICKS),
    (["vitest", "run", "src/zz/a"], PICKS),  # a substring filter (X16)
    (["pnpm", "exec", "vitest", "run", "-t", "empty"], PICKS),
    (["vitest", "run", "--test-name-pattern=empty"], PICKS),  # X22
    (["npx", "vitest", "related", "--run", "src/two.ts"], PICKS),  # (X17)
    (["pnpm", "test", "--", "src/a.test.ts"], PICKS),  # the script expands to vitest run -- <file> (X14)
    (["npm", "run", "glob"], PICKS),  # the script's glob runs every test file (X19)
    (["node", "--test", "--test-name-pattern=small"], PICKS),  # (X21)
    (["node", "--test", "test_mod.py"], PICKS),
    (["pnpm", "people"], PICKS),
    (["corepack", "pnpm", "people"], PICKS),  # through corepack, the script's paths still pick (X20)
    (["pnpm", "e2e"], UNREAD),  # playwright
    (["pnpm", "chain"], UNREAD),  # shell syntax in the script
    (["bash", "run-tests.sh"], UNREAD),
    (["uv", "run", "--directory=server", "pytest"], UNREAD),  # uv would run pytest in another folder (X26)
    (["node", "test_mod.py"], UNREAD),  # node without --test
    (["bun", "test", "src/a"], PICKS),  # a substring filter on test paths
    (["bun", "test", "-t", "clamps"], PICKS),
    (["bun", "test", "--path-ignore-patterns=**/slow/**"], PICKS),
    (["bun", "--cwd=pkgs/a", "test"], UNREAD),  # Bun would run the tests in another folder
    (["bun", "mod.ts"], UNREAD),  # bun without test
])
def test_a_command_that_picks_tests_or_is_not_read_is_refused(repo, capsys, cmd, why):
    (repo / "package.json").write_text(SCRIPTS)
    with pytest.raises(SystemExit, match=why):
        command.run("mod.py:clamp", cmd, fmt="json")
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("cmd, kind", [
    (PYTEST + ["-x", "--tb", "short", "-p", "no:randomly"], "pytest"),
    (["uv", "run", "--frozen", "pytest", "-q"], "pytest"),
    (["uv", "run", "python", "-m", "pytest"], "pytest"),
    (["./node_modules/.bin/vitest", "run", "--config", "vitest.unit.ts", "--reporter=dot"], "vitest"),
    (["corepack", "pnpm", "exec", "vitest"], "vitest"),
    (["env", "PLANNING_ROOT=fixtures", "node", "--experimental-strip-types", "--import", "tsx", "--test", "--test-reporter", "dot"], "node"),
    (["npm", "exec", "--", "node", "--test"], "node"),
    (["uv", "run", "--python", "3.14", "--with", "hypothesis", "pytest"], "pytest"),  # X25
    (["uv", "run", "--python=3.14", "pytest"], "pytest"),
    (["bun", "test", "--timeout", "5000", "--preload", "./setup.ts"], "bun"),
    (["bun", "--smol", "test", "--rerun-each=2"], "bun"),
    (["env", "CI=1", "bun", "test"], "bun"),
    (["bunx", "--bun", "vitest", "run"], "vitest"),
])
def test_runner_options_are_not_a_pick(cmd, kind):
    from app.services.mutate.runners import picks_tests, runner_of

    assert runner_of(cmd)[0] == kind
    assert picks_tests(cmd) == []


# The control hangs: found by what it does, since the warm session changes the function in memory, not on disk.
SLOW = '''\
import os, time
import mod


def test_slow():
    try:
        mod.clamp(5, 0, 10)
    except RuntimeError:
        with open(os.environ["MARK"] + ".tmp", "w") as f:
            f.write(str(os.getpid()))
        os.replace(f.name, os.environ["MARK"])  # the test reads it as soon as it exists
        time.sleep(60)
    assert mod.clamp(5, 0, 10) == 5
'''


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_sigterm_mid_run_kills_the_tests_and_removes_the_copy(repo, tmp_path, cold):
    # X5: a SIGTERM while a mutant's test hangs must leave no test process, no copy and the checkout unchanged.
    (repo / "test_mod.py").write_text(SLOW)
    tmp, mark = tmp_path / "t", tmp_path / "pid"
    tmp.mkdir()
    env = {**os.environ, "TMPDIR": str(tmp), "MARK": str(mark), "PYTHONPATH": str(Path(__file__).parents[1])}
    argv = [sys.executable, "-c", "from app.run import main; main()", "mutate", "--at", "mod.py:clamp",
            *(["--cold"] if cold else []), "--", *PYTEST]
    p = subprocess.Popen(argv, cwd=repo, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 60
    while not mark.exists():
        assert p.poll() is None and time.time() < deadline, "the control's test never started"
        time.sleep(0.1)
    p.terminate()
    p.wait(timeout=30)
    pid = int(mark.read_text())
    for _ in range(50):  # an orphaned child is reaped by init shortly after its parent dies
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        os.kill(pid, signal.SIGKILL)
        pytest.fail("the mutant's test process outlived srcly")
    assert not list(tmp.glob("srcly-mutate-*"))
    assert (repo / "mod.py").read_text() == MOD


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_sigkill_of_srcly_leaves_no_test_process_and_no_copy(repo, tmp_path, cold):
    # #800: no process catches SIGKILL; the reaper beside srcly kills the tests and removes the copy.
    # The shell ends at once, so its loop, in a session of its own, has no parent left for the reaper to follow.
    orphan = ("    subprocess.run([sys.executable, '-c', 'import subprocess; subprocess.Popen([\\'/bin/sh\\', \\'-c\\', "
              "\\'echo $$ >> $MARK.orphan; while :; do sleep 1; done\\'], start_new_session=True, stdout=-3)'])\n")
    (repo / "test_mod.py").write_text("import subprocess\nimport sys\n" + SLOW.replace("def test_slow():\n",
                                                                                   "def test_slow():\n" + orphan))
    tmp, mark = tmp_path / "t", tmp_path / "pid"
    tmp.mkdir()
    env = {**os.environ, "TMPDIR": str(tmp), "MARK": str(mark), "PYTHONPATH": str(Path(__file__).parents[1])}
    argv = [sys.executable, "-c", "from app.run import main; main()", "mutate", "--at", "mod.py:clamp",
            *(["--cold"] if cold else []), "--", *PYTEST]
    p = subprocess.Popen(argv, cwd=repo, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 60
    while not mark.exists():
        assert p.poll() is None and time.time() < deadline, "the control's test never started"
        time.sleep(0.1)
    p.kill()
    p.wait(timeout=30)
    pid = int(mark.read_text())
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            if not list(tmp.glob("srcly-mutate-*")):
                break
        time.sleep(0.1)
    else:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        pytest.fail(f"after SIGKILL: test process alive or copy left: {list(tmp.glob('srcly-mutate-*'))}")
    assert not _left([int(x) for x in Path(f"{mark}.orphan").read_text().split()]), "an orphan outlived the reaper"
    assert (repo / "mod.py").read_text() == MOD


def test_a_run_removes_the_copy_a_killed_run_left(repo, tmp_path, monkeypatch):
    # #800: when the reaper died too, the next run's start removes a folder whose owner is gone.
    tmp = tmp_path / "t"
    tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    for name, owner in (("srcly-mutate-dead", str(dead.pid)), ("srcly-mutate-live", str(os.getpid())), ("srcly-mutate-old", None)):
        (tmp / name / "repo").mkdir(parents=True)
        if owner:
            (tmp / name / "owner").write_text(owner)
    command.run("mod.py:clamp", PYTEST, cold=True, fmt="json", limit=1)
    assert sorted(p.name for p in tmp.iterdir()) == ["srcly-mutate-live", "srcly-mutate-old"]


def _tree_state(root: Path) -> list[tuple[str, str]]:
    """Every path under ``root`` (links not followed), with a link's target or a file's bytes."""
    out = []
    for dirpath, dirs, files in os.walk(root):
        for name in sorted(dirs + files):
            p = Path(dirpath) / name
            out.append((str(p.relative_to(root)), os.readlink(p) if p.is_symlink() else
                        p.read_text() if p.is_file() else "dir"))
    return sorted(out)


def test_a_tool_cache_in_node_modules_is_the_copys_own(repo, capsys):
    # #797: Vite writes node_modules/.vite and .vite-temp; through the copy's linked node_modules they landed in the
    # checkout. Now the copy's node_modules is its own folder of links, so the checkout stays byte-identical.
    (repo / ".gitignore").write_text("node_modules\n")
    (repo / "node_modules" / "dep").mkdir(parents=True)
    (repo / "node_modules" / "dep" / "index.js").write_text("module.exports = 1\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    (repo / "test_cache.py").write_text(
        "import os\n\n\ndef test_writes_a_tool_cache():\n"
        "    assert open('node_modules/dep/index.js').read() == 'module.exports = 1\\n'\n"
        "    os.makedirs('node_modules/.vite/deps', exist_ok=True)\n"
        "    open('node_modules/.vite/deps/_metadata.json', 'w').write('{}')\n")
    before = subprocess.run(["git", "status", "--porcelain", "--ignored"], cwd=repo, capture_output=True).stdout
    deps = _tree_state(repo / "node_modules")
    code, res = _run(capsys, "mod.py:clamp", cold=True, tests=["test_mod.py", "test_cache.py"], limit=1)
    assert code == 0 and res["rows"][0]["outcome"] == "killed", res
    assert subprocess.run(["git", "status", "--porcelain", "--ignored"], cwd=repo, capture_output=True).stdout == before
    assert _tree_state(repo / "node_modules") == deps  # no .vite in the checkout


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_a_built_workspace_package_still_loads_from_the_copy(tmp_path, capsys, monkeypatch):
    # The copy holds no ignored build folder (`dist`), so a workspace package a test imports through node_modules
    # links to the checkout's folder, as before #797 made node_modules the copy's own.
    root = tmp_path / "ws"
    for rel, text in {
        ".gitignore": "node_modules\ndist\n",
        "pkgs/b/package.json": '{"name": "b", "version": "1.0.0", "main": "dist/index.js", "type": "module"}',
        "pkgs/b/dist/index.js": "export const lo = 0;\n",
        "pkgs/a/package.json": '{"name": "a", "type": "module"}',
        "pkgs/a/mod.js": 'import { lo } from "b";\nexport function clamp(x, hi) {\n  if (x < lo) return lo;\n  return x > hi ? hi : x;\n}\n',
        "pkgs/a/mod.test.js": ('import { test } from "node:test";\nimport assert from "node:assert";\nimport { clamp } from "./mod.js";\n'
                               'test("clamp", () => {\n  assert.equal(clamp(-5, 10), 0);\n  assert.equal(clamp(5, 10), 5);\n});\n'),
    }.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    (root / "pkgs/a/node_modules").mkdir()
    (root / "pkgs/a/node_modules/b").symlink_to("../../b")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    monkeypatch.chdir(root / "pkgs/a")
    code = command.run("mod.js:clamp", ["node", "--test"], cold=True, fmt="json", limit=1)
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["rows"][0]["outcome"] == "killed", res


def test_a_venv_rebuilt_while_srcly_copies_stops_with_the_reason(repo, tmp_path, monkeypatch):
    # #824: another tool removed the venv while srcly read it; the OSError was a traceback.
    (repo / ".gitignore").write_text(".venv\n")
    (repo / ".venv").mkdir()
    (repo / ".venv" / "pyvenv.cfg").write_text("home = /usr/bin\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    tmp = tmp_path / "t"
    tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))

    def gone(venv, out):
        raise FileNotFoundError(2, "No such file or directory", str(venv / "lib"))

    monkeypatch.setattr(command, "_link_venv", gone)
    with pytest.raises(SystemExit, match=r"\.venv/lib changed while srcly copied the checkout \(No such file"):
        command.run("mod.py:clamp", PYTEST, cold=True, fmt="json")
    assert not list(tmp.glob("srcly-mutate-*"))


def test_an_install_through_the_copys_venv_link_stops_the_run(repo, capsys):
    # #823: `uv pip install --active` or a sync writes the checkout's site-packages through the copy's `lib` link,
    # three levels below what the guard read; a command that turns srcly's UV_NO_SYNC off is refused up front.
    with pytest.raises(SystemExit, match=r"sets UV_NO_SYNC=0, which lets the package manager install or sync through "
                                         r"the copy's links into the checkout's venv"):
        command.run("mod.py:clamp", ["env", "UV_NO_SYNC=0", *PYTEST], cold=True, fmt="json")
    site = repo / ".venv" / "lib" / "python3.14" / "site-packages"
    site.mkdir(parents=True)
    (repo / ".venv" / "pyvenv.cfg").write_text("home = /usr/bin\n")
    (site / "dep-1.0.dist-info").mkdir()
    (repo / "uv.lock").write_text("version = 1\n")
    (repo / ".gitignore").write_text(".venv\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    (repo / "test_install.py").write_text(
        "import os\n\n\ndef test_install():\n"
        "    os.rename('.venv/lib/python3.14/site-packages/dep-1.0.dist-info', '.venv/lib/python3.14/site-packages/dep-2.0.dist-info')\n")
    with pytest.raises(SystemExit) as stop:
        command.run("mod.py:clamp", PYTEST, tests=["test_mod.py", "test_install.py"], cold=True, fmt="json")
    msg = str(stop.value)
    assert "changed during the run: .venv/lib/python3.14/site-packages/dep-1.0.dist-info" in msg, msg
    assert "Repair, from" in msg and "uv sync" in msg


def test_a_change_from_outside_is_not_blamed_on_the_test_command(repo, capsys):
    # #814: an install in another terminal (here: a test that re-points a checkout link somewhere outside the copy)
    # cannot be told apart from the test command writing through a link, so the stop names both, and blames neither.
    (repo / ".gitignore").write_text("node_modules\n")
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "dep").symlink_to(repo / "other.py")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    (repo / "test_outside.py").write_text(
        "import os\n\n\ndef test_outside():\n"
        f"    link = {str(repo / 'node_modules' / 'dep')!r}\n"
        "    os.remove(link)\n    os.symlink(os.path.dirname(link) + '/../mod.py', link)\n")
    with pytest.raises(SystemExit) as stop:
        command.run("mod.py:clamp", PYTEST, tests=["test_mod.py", "test_outside.py"], cold=True, fmt="json")
    msg = str(stop.value)
    assert "the test command" not in msg.split("(the test command installing")[0], msg
    assert "1 links or files in the checkout's dependency folders, which the copy links to, changed during the run: " \
           "node_modules/dep (the test command installing through the copy, or another tool such as an install in " \
           "another terminal)" in msg, msg


def test_a_link_into_the_copy_stops_the_run_and_the_next_one(repo, capsys):
    # #692's damage from any installer: a test command that points a checkout link at its own copy.
    (repo / ".gitignore").write_text("node_modules\n")
    (repo / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n")
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "dep").symlink_to(repo / "other.py")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    (repo / "test_damage.py").write_text(
        "import os\n\n\ndef test_install():\n"
        f"    link = {str(repo / 'node_modules' / 'dep')!r}\n"
        "    if os.path.realpath(os.getcwd()) != os.path.realpath(os.path.dirname(link) + '/..'):\n"
        "        os.remove(link)\n        os.symlink(os.getcwd() + '/other.py', link)\n"
        "        open(os.path.dirname(link) + '/../stray.txt', 'w').close()\n")
    with pytest.raises(SystemExit) as stop:
        command.run("mod.py:clamp", PYTEST, tests=["test_mod.py", "test_damage.py"], cold=True, fmt="json")
    msg = str(stop.value)
    assert "left 1 links in the checkout pointing into srcly's removed copy: node_modules/dep" in msg, msg
    assert "the checkout's git status changed (1 files: stray.txt)" in msg
    assert "Repair, from" in msg and "pnpm install --offline" in msg
    with pytest.raises(SystemExit, match=r"1 links in the checkout point into a srcly temp copy.*before it ran anything"):
        command.run("mod.py:clamp", PYTEST, tests=["test_mod.py"], cold=True, fmt="json")


def test_a_package_script_runs_only_from_its_own_folder(repo, monkeypatch):
    # X15: from a subfolder the package manager runs the script from package.json's folder, with no expansion.
    (repo / "package.json").write_text('{"scripts": {"test": "vitest run"}}')
    (repo / "src").mkdir()
    (repo / "src" / "m.py").write_text("def f(x):\n    if x:\n        return 1\n    return 0\n")
    monkeypatch.chdir(repo / "src")
    with pytest.raises(SystemExit, match="from the folder that holds its package.json"):
        command.run("m.py:f", ["pnpm", "test"], fmt="json")


def test_pnpm_script_that_runs_vitest_becomes_pnpm_exec(tmp_path):
    from app.services.mutate.runners import expand_script

    (tmp_path / "package.json").write_text(
        '{"scripts": {"test": "vitest run", "e2e": "vitest run && playwright test", "node": "ROOT=fx node --test"}}')
    assert expand_script(["pnpm", "test"], tmp_path) == ["pnpm", "exec", "vitest", "run"]
    assert expand_script(["pnpm", "run", "test", "-t", "x"], tmp_path) == ["pnpm", "exec", "vitest", "run", "-t", "x"]
    assert expand_script(["pnpm", "e2e"], tmp_path) == ["pnpm", "e2e"]  # a shell chain stays as it is
    assert expand_script(["corepack", "pnpm", "test"], tmp_path) == ["corepack", "pnpm", "exec", "vitest", "run"]  # X24
    # npm's own `--` goes; leading VAR=value words become env.
    assert expand_script(["npm", "run", "node", "--", "--test-reporter=dot"], tmp_path) == [
        "env", "ROOT=fx", "npm", "exec", "--", "node", "--test", "--test-reporter=dot"]


def test_bun_scripts_expand_and_bun_test_is_not_a_script(tmp_path):
    from app.services.mutate.runners import expand_script, runner_of, script_folder

    (tmp_path / "package.json").write_text('{"scripts": {"test": "vitest run", "unit": "bun test --timeout=9000"}}')
    assert expand_script(["bun", "run", "test"], tmp_path) == ["bunx", "vitest", "run"]
    assert expand_script(["bun", "run", "unit"], tmp_path) == ["bun", "test", "--timeout=9000"]
    assert expand_script(["bun", "test"], tmp_path) == ["bun", "test"]  # Bun's runner, not the test script
    assert runner_of(expand_script(["bun", "run", "unit"], tmp_path)) == ("bun", 1)
    (tmp_path / "sub").mkdir()
    assert not script_folder(["bun", "test"], tmp_path / "sub")
    assert script_folder(["bun", "run", "test"], tmp_path / "sub")


def test_bun_test_files_are_paths_not_filters():
    # `bun test a.test.ts` also runs lib/a.test.ts: a bare word is a substring filter on every test path.
    assert runners.bun_paths(["a.test.ts", "./b.test.ts", "../c.test.ts", "/abs/d.test.ts"]) == [
        "./a.test.ts", "./b.test.ts", "../c.test.ts", "/abs/d.test.ts"]
    # The warm Vitest worker runs on Node: Vitest on Bun runs cold.
    assert runners.bun_runtime(["bunx", "--bun", "vitest", "run"])
    assert not runners.bun_runtime(["bunx", "vitest", "run"]) and not runners.bun_runtime(["bun", "test"])


def _pnpm_major() -> int:
    try:
        out = subprocess.run(["pnpm", "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
        return int(out.split(".")[0])
    except (OSError, ValueError):
        return 0


# pnpm 11 checks the deps before `pnpm exec` by default; pnpm 10 does not.
@pytest.mark.skipif(not shutil.which("pnpm") or _pnpm_major() < 11, reason="needs pnpm 11")
def test_pnpm_installs_nothing_into_the_checkouts_node_modules(tmp_path, capsys, monkeypatch):
    # #692: `pnpm exec` checks the deps first and, under the CI=1 srcly sets, installs in the copy, which
    # re-points every link in the checkout's node_modules (linked into the copy) at the soon-deleted copy.
    root = tmp_path / "ws"
    for rel, text in {
        "package.json": '{"name": "ws", "private": true}',
        "pnpm-workspace.yaml": "packages:\n  - pkgs/*\n",
        ".gitignore": "node_modules\n",
        "pkgs/b/package.json": '{"name": "b", "version": "1.0.0"}',
        "pkgs/a/package.json": '{"name": "a", "type": "module", "dependencies": {"b": "workspace:*"}}',
        "pkgs/a/mod.js": "export function clamp(x, lo, hi) {\n  if (x < lo) return lo;\n  if (x > hi) return hi;\n  return x;\n}\n",
        "pkgs/a/mod.test.js": ('import { test } from "node:test";\nimport assert from "node:assert";\nimport { clamp } from "./mod.js";\n'
                               'test("clamp", () => {\n  assert.equal(clamp(-5, 0, 10), 0);\n  assert.equal(clamp(50, 0, 10), 10);\n'
                               '  assert.equal(clamp(5, 0, 10), 5);\n});\n'),
    }.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    # Installed as on the user's machine: outside CI.
    env = {k: v for k, v in os.environ.items() if k != "CI" and not k.lower().startswith(("pnpm_config_", "npm_config_"))}
    subprocess.run(["pnpm", "install", "--offline"], cwd=root, env=env, check=True, capture_output=True, stdin=subprocess.DEVNULL)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    link = root / "pkgs/a/node_modules/b"
    state = (os.readlink(link), (root / "node_modules/.pnpm-workspace-state-v1.json").read_bytes())
    monkeypatch.chdir(root / "pkgs/a")

    def run():
        return command.run("mod.js:clamp", ["pnpm", "exec", "node", "--test"], tests=["mod.test.js"], cold=True, fmt="json")

    assert run() == 0, capsys.readouterr().out
    assert (os.readlink(link), (root / "node_modules/.pnpm-workspace-state-v1.json").read_bytes()) == state

    # Without the setting pnpm installs in the copy, and since #797 that writes the copy's own node_modules folders,
    # not the checkout's links (before, it re-pointed pkgs/a/node_modules/b at the copy and the guard stopped the run).
    monkeypatch.setattr(runners, "NO_INSTALL", {})
    assert run() == 0, capsys.readouterr().out
    assert (os.readlink(link), (root / "node_modules/.pnpm-workspace-state-v1.json").read_bytes()) == state


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")
@pytest.mark.parametrize("active,where,via", [
    ("", ".venv", ""), ("--active", ".venv", ""), ("--active", ".direnv/python-3.14", ""), ("env", ".venv", ""),
    ("--active", ".venv", "case"), ("--active", ".venv", ".."), ("--active", ".cache/envs/py314", ""),
    ("env", ".cache/envs/py314", ""),
], ids=["uv-run", "uv-run-active", "direnv-active", "env-word", "case-link-active", "dotdot-active", "deep-active", "deep-env-word"])
def test_uv_recreating_the_venv_in_the_copy_leaves_the_checkouts(repo, tmp_path, capsys, monkeypatch, active, where, via):
    # #712: with the venv's interpreter gone, `uv run` removes and recreates the copy's `.venv`, even with
    # UV_NO_SYNC. Through a link to the checkout's `.venv`, that emptied the checkout's.
    # #728: `uv run --active` targets the venv VIRTUAL_ENV names, here the checkout's through another path to it.
    # #732: direnv's venv is in an ignored folder by another name; the copy must hold its own folder of links there too.
    # #733: the test command names the venv itself, in a leading `env UV_PROJECT_ENVIRONMENT=` word.
    # #738: a link whose target spells the checkout in another case (macOS) and enters below its root, or a `..`.
    # #739: a venv two levels below an ignored folder, active or pinned in an env word.
    alias = tmp_path / "alias"
    if via == "case":
        if not (tmp_path / repo.name.upper()).exists():
            pytest.skip("needs a case-insensitive file system")
        alias.symlink_to(tmp_path / repo.name.upper() / where)
        named = alias
    elif via == "..":
        named = repo / ".." / ".." / tmp_path.name / repo.name / where
    elif active:
        alias.symlink_to(repo)
        named = alias / where
    if active:
        monkeypatch.setenv("VIRTUAL_ENV", str(named))
    (repo / "pyproject.toml").write_text('[project]\nname = "p"\nversion = "0.1.0"\nrequires-python = ">=3.9"\n')
    (repo / ".gitignore").write_text(f"{where.split('/')[0]}\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["uv", "venv", "-q", "--python", sys.executable, where], cwd=repo, check=True)
    python = repo / where / "bin" / "python"
    python.unlink()
    python.symlink_to(repo / "gone" / "python3")  # as after the base Python is upgraded or removed
    # An installed package: a recreated venv has the same names as a fresh one, but not this.
    (next((repo / where / "lib").glob("python3*/site-packages")) / "srcly_dep.py").write_text("HI = 10\n")
    venv = sorted(str(p.relative_to(repo)) for p in (repo / where).rglob("*"))
    monkeypatch.setenv("UV_OFFLINE", "1")
    cmd = ["uv", "run", *([active] if active == "--active" else []), "pytest", "-q"]
    if active == "env":
        if where != ".venv":  # only the word names the deep venv, so the copy must find it there
            monkeypatch.delenv("VIRTUAL_ENV")
        cmd = ["env", f"UV_PROJECT_ENVIRONMENT={named}", *cmd]
    code = command.run("mod.py:clamp", cmd, tests=["test_mod.py"], cold=True, fmt="json")
    # The recreated venv is empty: the run is N/A, or finds `pytest` on PATH. Either way the checkout's is whole.
    assert code in (0, command.NA_EXIT), capsys.readouterr().out
    assert sorted(str(p.relative_to(repo)) for p in (repo / where).rglob("*")) == venv


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")
def test_plain_pytest_runs_from_a_direnv_venv(repo, tmp_path, capsys, monkeypatch):
    # #728 C3 and #732: direnv puts the venv's bin first on PATH. The copy's own `.direnv/python-3.14` must still run it.
    import sysconfig

    (repo / ".gitignore").write_text(".direnv\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    venv = repo / ".direnv" / "python-3.14"
    subprocess.run(["uv", "venv", "-q", "--python", sys.executable, str(venv)], check=True)
    (next((venv / "lib").glob("python3*/site-packages")) / "srcly_tests.pth").write_text(sysconfig.get_paths()["purelib"] + "\n")
    launcher = venv / "bin" / "pytest"
    launcher.write_text(f"#!{venv / 'bin' / 'python'}\nimport sys\nfrom pytest import console_main\nsys.exit(console_main())\n")
    launcher.chmod(0o755)
    # The copy's own folder of links, and a folder `Integrity` watches. An ignored folder srcly cannot search
    # (a database volume) holds no venv: on Python 3.13 reading it raised PermissionError (#732 break-it X4).
    (repo / ".gitignore").write_text(".direnv\npgdata\n")
    (repo / "pgdata" / "base").mkdir(parents=True)
    (repo / "pgdata").chmod(0)
    try:
        assert command.copy_checkout(repo, tmp_path / "copy") == [venv]
    finally:
        (repo / "pgdata").chmod(0o755)
    assert (tmp_path / "copy" / ".direnv" / "python-3.14" / "bin").is_symlink()
    monkeypatch.setenv("VIRTUAL_ENV", str(venv))
    monkeypatch.setenv("PATH", os.pathsep.join([str(venv / "bin"), "/usr/bin", "/bin"]))
    code = command.run("mod.py:clamp", ["pytest", "-q", "-p", "no:cacheprovider"], tests=["test_mod.py"], cold=True, fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert code == 0, res
    assert collections.Counter(r["outcome"] for r in res["rows"] if r["kind"] != "control") == {"killed": 7, "survived": 2}


def test_environment_paths_into_the_checkout_name_the_copy(tmp_path, monkeypatch):
    # #728 break-it: every route to the checkout's venv names the copy's, and a folder the copy lacks keeps its path.
    top, copy = tmp_path / "Repo", tmp_path / "copy"
    for root in (top, copy):
        (root / "pkg" / ".venv" / "bin").mkdir(parents=True)
    (top / ".direnv" / "python-3.14" / "bin").mkdir(parents=True)  # ignored and not a venv, so not in the copy
    (tmp_path / "pkg-link").symlink_to(top / "pkg")
    case = tmp_path / "rEPO"
    env = {
        "VIRTUAL_ENV": str(tmp_path / "pkg-link" / ".venv"),  # X3: a link to a package folder
        "CONDA_PREFIX": str(case / "pkg" / ".venv") if case.exists() else str(top / "pkg" / ".venv"),  # X2
        "PATH": os.pathsep.join([str(top / ".direnv" / "python-3.14" / "bin"), "", "/usr/bin"]),  # C3
        "PWD": str(top),
        "DATABASE_URL": "postgres://u@host:5432/db",
    }
    if case.exists():  # #738: a link outside the checkout to the checkout in another case, below its root
        (tmp_path / "case-link").symlink_to(case / "pkg")
        env["UV_PROJECT_ENVIRONMENT"] = str(tmp_path / "case-link" / ".venv")
    env["PYENV_DIR"] = str(top / "pkg" / ".." / "pkg" / ".venv")  # a `..` that climbs back in
    monkeypatch.setattr(os, "environ", env)
    got = runners.copy_env(top, copy)
    assert got["VIRTUAL_ENV"] == got["CONDA_PREFIX"] == got["PYENV_DIR"] == str(copy / "pkg" / ".venv")
    assert got.get("UV_PROJECT_ENVIRONMENT", str(copy / "pkg" / ".venv")) == str(copy / "pkg" / ".venv")
    assert got["PATH"] == env["PATH"]
    assert got["PWD"] == str(copy)
    assert got["DATABASE_URL"] == env["DATABASE_URL"]
    # #828: a SQLite URL keeps its slashes.
    env["DATABASE_URL"] = f"sqlite:///{top}/pkg/.venv"
    assert runners.copy_env(top, copy)["DATABASE_URL"] == f"sqlite:///{copy}/pkg/.venv"
    # #733, #765, #798: the test command's leading `env` words and its later path words follow the same rule.
    venv, mapped = str(top / "pkg" / ".venv"), str(copy / "pkg" / ".venv")
    cmd = ["env", f"UV_PROJECT_ENVIRONMENT={venv}", "X=1", "uv", "run", f"--project={venv}", "--directory", str(top),
           "pytest", "--config", str(top / ".direnv"), "-k", "a/b"]
    want = ["uv", "run", f"--project={mapped}", "--directory", str(copy), "pytest", "--config", str(top / ".direnv"),
            "-k", "a/b"]  # a place the copy lacks keeps its path
    assert runners.copy_cmd(top, copy, cmd) == ["env", f"UV_PROJECT_ENVIRONMENT={mapped}", "X=1", *want]
    assert runners.copy_cmd(top, copy, cmd[3:]) == want


def test_the_copy_never_writes_through_a_link_into_the_checkout(tmp_path):
    # #771: a tracked absolute link to the checkout's venv names the copy's. #820: git lists the entries of a nested
    # venv that holds its own `.gitignore`; the copy's folder of links for it already has them, so nothing is copied
    # onto the checkout's files.
    repo = tmp_path / "repo"
    (repo / "app" / ".venv" / "bin").mkdir(parents=True)
    (repo / "app" / ".venv" / "pyvenv.cfg").write_text("home = /usr\n")
    (repo / "app" / ".venv" / ".gitignore").write_text("*\n")
    (repo / "app" / "m.py").write_text("x = 1\n")
    (repo / "env").symlink_to(repo / "app" / ".venv")
    (repo / "rel").symlink_to("app")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    before = {p: p.read_bytes() for p in (repo / "app" / ".venv").rglob("*") if p.is_file()}
    copy = tmp_path / "copy"
    assert command.copy_checkout(repo, copy) == [repo / "app" / ".venv"]
    assert os.readlink(copy / "env") == str(copy / "app" / ".venv")
    assert os.readlink(copy / "rel") == "app"
    assert (copy / "app" / ".venv" / ".gitignore").is_symlink()
    assert {p: p.read_bytes() for p in (repo / "app" / ".venv").rglob("*") if p.is_file()} == before



@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")
def test_warm_pytest_starts_in_the_copys_venv_folder(repo, capsys, monkeypatch):
    # The copy's `.venv` is a folder of links (#712), so its site-packages resolve into the checkout's
    # `.venv`: still the interpreter's own files, not project code. pytest comes from srcly's own venv.
    import sysconfig

    (repo / "pyproject.toml").write_text('[project]\nname = "p"\nversion = "0.1.0"\nrequires-python = ">=3.9"\n')
    (repo / ".gitignore").write_text(".venv\n")
    (repo / "test_dep.py").write_text("import srcly_dep\nfrom mod import clamp\n\n\ndef test_dep():\n    assert clamp(-1, 0, srcly_dep.HI) == 0\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["uv", "venv", "-q", "--python", sys.executable, ".venv"], cwd=repo, check=True)
    site = next((repo / ".venv" / "lib").glob("python3*/site-packages"))
    (site / "srcly_dep.py").write_text("HI = 10\n")
    (site / "srcly_tests.pth").write_text(sysconfig.get_paths()["purelib"] + "\n")
    launcher = repo / ".venv" / "bin" / "pytest"
    launcher.write_text(f"#!{repo / '.venv' / 'bin' / 'python'}\nimport sys\nfrom pytest import console_main\nsys.exit(console_main())\n")
    launcher.chmod(0o755)
    monkeypatch.setenv("UV_OFFLINE", "1")
    code = command.run("mod.py:clamp", ["uv", "run", "pytest", "-q", "-p", "no:cacheprovider"],
                       tests=["test_mod.py", "test_dep.py"], fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["runner"] == "warm pytest", res
    # A package in the venv that imports project code is fine: the session swaps the loaded functions in memory.
    (site / "srcly_dep.py").write_text("import mod  # noqa: F401\nHI = 10\n")
    code = command.run("mod.py:clamp", ["uv", "run", "pytest", "-q", "-p", "no:cacheprovider"],
                       tests=["test_mod.py", "test_dep.py"], fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["runner"] == "warm pytest", res
    assert not [r for r in res["rows"] if r.get("went_cold")], res["rows"]


def test_a_named_venv_the_copy_cannot_hold_stops_the_run(repo, tmp_path, monkeypatch):
    # #739: a venv in a submodule is behind the copy's link to the submodule, so the copy cannot have its own.
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "s.py").write_text("S = 1\n")
    (sub / ".gitignore").write_text(".venv\n")
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "s"]):
        subprocess.run(["git", *args], cwd=sub, check=True)
    subprocess.run(["git", "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "sub"], cwd=repo, check=True,
                   capture_output=True)
    (repo / "sub" / ".venv" / "bin").mkdir(parents=True)
    (repo / "sub" / ".venv" / "pyvenv.cfg").write_text("home = /gone\n")
    monkeypatch.setenv("VIRTUAL_ENV", str(repo / "sub" / ".venv"))
    with pytest.raises(SystemExit, match=r"VIRTUAL_ENV names the venv sub/\.venv.*cannot give the copy its own"):
        command.run("mod.py:clamp", PYTEST, tests=["test_mod.py"], cold=True, fmt="json")
    assert (repo / "sub" / ".venv" / "pyvenv.cfg").exists()


CLIENT_VITEST = Path(__file__).parents[2] / "client" / "node_modules" / "vitest"
needs_vitest = pytest.mark.skipif(not CLIENT_VITEST.exists() or shutil.which("node") is None,
                                  reason="needs node and the client's vitest (cd client && pnpm install)")
CLAMP_JS = "export function clamp(x, lo, hi) {\n  if (x < lo) return lo;\n  if (x > hi) return hi;\n  return x;\n}\n"


def _clamp_test_js(gate: str = "") -> str:
    skip = f'.skipIf(process.env.{gate} !== "1")' if gate else ""
    return ('import { test, expect } from "vitest";\nimport { clamp } from "./mod.js";\n'
            f'test{skip}("clamp", () => {{\n  expect(clamp(-5, 0, 10)).toBe(0);\n  expect(clamp(50, 0, 10)).toBe(10);\n'
            '  expect(clamp(5, 0, 10)).toBe(5);\n});\n')


@pytest.fixture
def vrepo(tmp_path, monkeypatch):
    # A Vitest project whose node_modules holds only a link to the client's Vitest (which keeps its own deps).
    root = tmp_path / "vrepo"
    (root / "node_modules" / ".bin").mkdir(parents=True)
    (root / "node_modules" / "vitest").symlink_to(CLIENT_VITEST.resolve())
    (root / "node_modules" / ".bin" / "vitest").symlink_to(CLIENT_VITEST.resolve() / "vitest.mjs")
    (root / "package.json").write_text('{"name": "v", "private": true, "type": "module"}')
    (root / ".gitignore").write_text("node_modules\n")
    (root / "mod.js").write_text(CLAMP_JS)
    (root / "mod.test.js").write_text(_clamp_test_js())
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    monkeypatch.chdir(root)
    return root


@needs_vitest
def test_a_warm_vitest_worker_that_does_not_restart_finishes_cold(vrepo, capsys, monkeypatch):
    # #799: after a timeout the warm worker restarts; a restart that fails raised WarmError as a traceback mid-run.
    (vrepo / "mod.js").write_text("export function countDown(x) {\n  let n = 0;\n  while (x > 0) {\n    x -= 1;\n"
                                  "    n += 1;\n  }\n  return n;\n}\n")
    (vrepo / "mod.test.js").write_text('import { test, expect } from "vitest";\nimport { countDown } from "./mod.js";\n'
                                       'test("countDown", () => {\n  expect(countDown(0)).toBe(0);\n'
                                       '  expect(countDown(3)).toBe(3);\n});\n')
    subprocess.run(["git", "add", "-A"], cwd=vrepo, check=True)

    def restart(self):
        raise runners.WarmError("the warm worker did not start within 1 s")

    monkeypatch.setattr(runners._Worker, "restart", restart)
    code = command.run("mod.js:countDown", ["node_modules/.bin/vitest", "run"], tests=["mod.test.js"], timeout=3.0,
                       fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert code == 0, res
    assert res["runner"] == "warm vitest then cold"
    assert any("did not restart after the timeout" in n for n in res["notes"]), res["notes"]
    hung = next(r for r in res["rows"] if r.get("warm") == "timeout")  # x -= 0: the first warm timeout
    assert (hung["kind"], hung["outcome"], hung["runner"]) == ("swap-constant", "timeout", "cold"), hung
    assert hung["went_cold"] == "the warm worker did not restart after it timed out"
    assert next(r for r in res["rows"] if r["kind"] == "negate")["outcome"] == "timeout"  # run cold after the switch


@needs_vitest
@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_vitest_gets_the_commands_env_words(vrepo, capsys, cold):
    # #744: the warm worker ran without the command's leading `env A=b` words, so an env-gated test was skipped
    # and the control survived, while the cold run killed it. Its Node must come from the words' PATH too: here a
    # `node` shim there opens the second gate.
    # The shim's folder is relative: to the folder the tests run in, as `env` reads it for the cold command.
    (vrepo / "bin").mkdir()
    (vrepo / "bin" / "node").write_text(f'#!/bin/sh\nSRCLY_SHIM=1 exec "{shutil.which("node")}" "$@"\n')
    (vrepo / "bin" / "node").chmod(0o755)
    (vrepo / "mod.test.js").write_text(_clamp_test_js("SRCLY_GATE").replace(
        '!== "1")', '!== "1" || process.env.SRCLY_SHIM !== "1")'))
    subprocess.run(["git", "add", "-A"], cwd=vrepo, check=True)
    code = command.run("mod.js:clamp", ["env", "SRCLY_GATE=1", f"PATH=bin{os.pathsep}{os.environ['PATH']}",
                                        "node_modules/.bin/vitest", "run"], tests=["mod.test.js"],
                       cold=cold, limit=1, fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert code == 0, res
    assert res["runner"] == ("cold" if cold else "warm vitest")
    assert res["rows"][0]["kind"] == "control" and res["rows"][0]["outcome"] == "killed"


@needs_vitest
@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_vitest_config_that_skips_a_listed_test_is_reported(vrepo, capsys, cold):
    # #718: the config's `include` leaves other.test.js out, and every test in skip.test.js skips, so the report
    # must not name either as run.
    (vrepo / "other.test.js").write_text(_clamp_test_js())
    (vrepo / "skip.test.js").write_text(_clamp_test_js().replace("test(", "test.skip("))
    (vrepo / "vitest.config.js").write_text('export default { test: { include: ["mod.test.js", "skip.test.js"] } };\n')
    subprocess.run(["git", "add", "-A"], cwd=vrepo, check=True)
    code = command.run("mod.js:clamp", ["node_modules/.bin/vitest", "run"],
                       tests=["mod.test.js", "other.test.js", "skip.test.js"], cold=cold, limit=1, fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert code == 0, res
    assert res["runner"] == ("cold" if cold else "warm vitest")
    assert res["tests"] == ["mod.test.js"]
    assert any("ran no test in 2 listed test files" in n and "other.test.js, skip.test.js" in n
               for n in res["notes"]), res["notes"]


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_pytest_config_that_skips_a_listed_test_is_reported(repo, capsys, cold):
    # #718: addopts deselects test_other.py, and a skip mark skips every test in test_skip.py, so the report must
    # not name either as run. test_inherit.py runs a method defined in base_cases.py, and test_xfail.py an expected
    # failure: both ran.
    (repo / "test_other.py").write_text("from mod import clamp\n\n\ndef test_other():\n    assert clamp(5, 0, 10) == 5\n")
    (repo / "test_skip.py").write_text("import pytest\nfrom mod import clamp\n\n\n@pytest.mark.skip('no GPU')\ndef test_mark():\n"
                                       "    assert clamp(5, 0, 10) == 5\n\n\ndef test_body():\n    pytest.skip('no GPU')\n")
    (repo / "base_cases.py").write_text("from mod import clamp\n\n\nclass Cases:\n    def test_mid(self):\n"
                                        "        assert clamp(5, 0, 10) == 5\n")
    (repo / "test_inherit.py").write_text("from base_cases import Cases\n\n\nclass TestInherit(Cases):\n    pass\n")
    (repo / "test_xfail.py").write_text("import pytest\nfrom mod import clamp\n\n\n@pytest.mark.xfail(reason='bug')\n"
                                        "def test_x():\n    assert clamp(5, 0, 10) == 6\n")
    (repo / "pytest.ini").write_text('[pytest]\naddopts = -k "not other"\n')
    code, res = _run(capsys, "mod.py:clamp", cold=cold,
                     tests=["test_mod.py", "test_other.py", "test_skip.py", "test_inherit.py", "test_xfail.py"])
    assert code == 0, res
    assert res["tests"] == ["test_mod.py", "test_inherit.py", "test_xfail.py"]
    assert any("ran no test in 2 listed test files" in n and "test_other.py, test_skip.py" in n
               for n in res["notes"]), res["notes"]
    assert res["counts"] == {"killed": 7, "survived": 2, "timeout": 0, "crashed": 0, "not-a-kill": 0, "not-run": 0, "unconfirmed": 0, "needs-cold": 0}


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_pytest_rootdir_that_does_not_hold_the_listed_tests(repo, capsys, cold):
    # X10: the config in qa/ makes qa pytest's rootdir, so the listed tests sit outside it and their node ids have no
    # file part. Both still ran, the inherited method for the file that collected it.
    (repo / "qa").mkdir()
    (repo / "qa" / "pytest.ini").write_text("[pytest]\npythonpath = ..\n")
    (repo / "base_cases.py").write_text("from mod import clamp\n\n\nclass Cases:\n    def test_mid(self):\n"
                                        "        assert clamp(5, 0, 10) == 5\n")
    (repo / "test_inherit.py").write_text("from base_cases import Cases\n\n\nclass TestInherit(Cases):\n    pass\n")
    code = command.run("mod.py:clamp", [*PYTEST, "--config-file=qa/pytest.ini"], fmt="json", cold=cold,
                       tests=["test_mod.py", "test_inherit.py"])
    res = json.loads(capsys.readouterr().out)
    assert code == 0, res
    assert res["tests"] == ["test_mod.py", "test_inherit.py"]
    assert res["counts"] == {"killed": 7, "survived": 2, "timeout": 0, "crashed": 0, "not-a-kill": 0, "not-run": 0, "unconfirmed": 0, "needs-cold": 0}


# Every run of the test leaves a shell loop in the test's process group and one in its own session, both with no parent
# once the test process ends; the control's run also hangs on a helper that still has one.
HELPER = '''import os
import subprocess
import sys
import time

import mod

LOOP = ["/bin/sh", "-c", "while :; do sleep 1; done"]
QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


def mark(*helpers):
    with open(os.environ["MARK"], "a") as f:
        f.write("".join(f"{h.pid} " for h in helpers))


def test_slow():
    mark(subprocess.Popen(LOOP, **QUIET), subprocess.Popen(LOOP, start_new_session=True, **QUIET))
    if not os.path.exists(os.environ["MARK"] + ".other"):  # one process srcly did not start in its copy
        other = subprocess.Popen(LOOP, cwd=os.path.dirname(os.environ["MARK"]), start_new_session=True, **QUIET)
        with open(os.environ["MARK"] + ".other", "w") as f:
            f.write(str(other.pid))
    try:
        mod.clamp(5, 0, 10)
    except RuntimeError:  # the control
        mark(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True))
        time.sleep(60)
    assert mod.clamp(5, 0, 10) == 5
'''


def _left(pids: list[int]) -> list[int]:
    """The processes still alive after the time init takes to reap a killed orphan; they are killed here."""
    def alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    for _ in range(50):
        pids = [p for p in pids if alive(p)]
        if not pids:
            break
        time.sleep(0.1)
    for pid in pids:
        os.kill(pid, signal.SIGKILL)
    return pids


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_a_helper_that_leaves_the_process_group_dies_on_a_timeout(repo, tmp_path, capsys, monkeypatch, cold):
    # #719: a test's helper in its own session outlived the timeout that killed the test's process group. A test
    # process that ended by itself, passing or failing, left its children running for ever.
    (repo / "test_mod.py").write_text(HELPER)
    mark = tmp_path / "pid"
    monkeypatch.setenv("MARK", str(mark))
    try:
        code, res = _run(capsys, "mod.py:clamp", cold=cold, timeout=3.0)
    finally:
        other = int(Path(f"{mark}.other").read_text())
        spared = _left([other]) == [other]  # it lives through the wait; _left then kills it
        left = _left([int(p) for p in mark.read_text().split()])
    assert code == command.NA_EXIT and res["rows"][0]["outcome"] == "timeout", res
    assert not left, "a test's child outlived srcly's run"
    assert spared, "srcly killed a process outside its copy"


def test_a_child_that_holds_the_output_does_not_hold_the_run(tmp_path):
    runner = runners.Cold(tmp_path, ["/bin/sh", "-c", "sleep 30 & echo $! > pid"], [], tmp_path, dict(os.environ))
    t = time.time()
    assert runner.run(20.0)[0] == "survived"
    assert time.time() - t < 10
    assert not _left([int((tmp_path / "pid").read_text())])


# --- the warm pytest session ------------------------------------------------------------------------

SESSION_MOD = '''\
LIMIT = 3


def pick(x):
    if x is None:
        return 0
    if x > LIMIT:
        return LIMIT
    return x + 1


def ready():
    return 1


try:
    READY = ready()
except RuntimeError:  # srcly's control of ready() raises here, at import
    READY = 0


def gate(x):
    if x > READY:
        return 1
    return 0
'''

SESSION_TEST = '''\
from session_mod import gate, pick, ready


def test_pick():
    assert pick(1) == 2
    assert pick(9) == 3


def test_gate():
    assert gate(5) == 1


def test_ready():
    assert ready() == 1
'''


def _cmp(rows):
    return {(r["kind"], r["line"], r["old"], r["new"]): r["outcome"] for r in rows}


@pytest.fixture
def session_repo(repo):
    # conftest imports the project: the fork server refused this parent; the session collects through it.
    (repo / "session_mod.py").write_text(SESSION_MOD)
    (repo / "test_session.py").write_text(SESSION_TEST)
    (repo / "conftest.py").write_text("import session_mod  # noqa: F401\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    return repo


@pytest.mark.parametrize("jobs", [1, 3])
def test_session_runs_when_conftest_imports_the_project_and_matches_cold(session_repo, capsys, jobs):
    code, warm = _run(capsys, "session_mod.py:pick", tests=["test_session.py"], jobs=jobs)
    assert code == 0 and warm["runner"] == "warm pytest", warm
    assert warm["jobs"] == jobs and warm["selection"] == "covering tests"
    code, cold = _run(capsys, "session_mod.py:pick", tests=["test_session.py"], cold=True)
    assert code == 0 and cold["runner"] == "cold"
    assert _cmp(warm["rows"]) == _cmp(cold["rows"])
    rows = {(r["kind"], r["line"]): r for r in warm["rows"]}
    # No test passes None: the guard's body never runs, so its drop-guard survives with no test run.
    assert rows[("drop-guard", 5)]["outcome"] == "survived" and rows[("drop-guard", 5)]["coverage"] == "none"
    assert rows[("drop-guard", 5)]["tests_run"] == 0 and "no coverage" in rows[("drop-guard", 5)]["why"]
    # Killed in memory: only test_pick runs pick, and the kill names it.
    assert rows[("negate", 7)]["runner"] == "warm" and rows[("negate", 7)]["tests_run"] == 1
    assert rows[("negate", 7)]["failed"] == ["test_session.py::test_pick"]
    # `x > LIMIT` → `>=`: pick(3) is never asked, so it survives warm and is confirmed cold.
    assert rows[("off-by-one", 7)]["warm"] == "survived" and rows[("off-by-one", 7)]["cold"]["outcome"] == "survived"
    assert rows[("off-by-one", 7)]["runner"] == "cold"
    assert (session_repo / "session_mod.py").read_text() == SESSION_MOD


def test_session_goes_cold_for_module_level_code_and_a_function_that_ran_at_import(session_repo, capsys):
    # LIMIT is read at call time, but the session cannot change a value the module computed at import.
    code, res = _run(capsys, None, tests=["test_session.py"], replaces=["session_mod.py:LIMIT = 3::LIMIT = 4"])
    assert code == 0 and res["runner"] == "warm pytest", res
    (r,) = [r for r in res["rows"] if r["kind"] == "replace"]
    assert r["outcome"] == "killed" and r["runner"] == "cold" and "outside any function" in r["went_cold"], r
    # ready() ran at import, so READY holds its old value: a swap would not be the mutant.
    code, res = _run(capsys, None, tests=["test_session.py"],
                     replaces=["session_mod.py:def ready():\n    return 1::def ready():\n    return 9"])
    assert code == 0, res
    (r,) = [r for r in res["rows"] if r["kind"] == "replace"]
    assert r["runner"] == "cold" and "ran before the tests" in r["went_cold"], r
    assert r["outcome"] == "killed"  # gate(5) == 1 fails once READY is 9
    assert any("ran cold" in n for n in res["notes"]), res["notes"]
    # A default argument is evaluated at import: the session refuses the swap, and the cold run decides.
    code, res = _run(capsys, None, tests=["test_session.py"], replaces=["session_mod.py:def gate(x):::def gate(x=0):"])
    (r,) = [r for r in res["rows"] if r["kind"] == "replace"]
    assert r["runner"] == "cold" and "module-level or class-level" in r["went_cold"] and r["outcome"] == "survived", r
    # A function the tests reach only after import swaps in memory.
    code, res = _run(capsys, None, tests=["test_session.py"],
                     replaces=["session_mod.py:    return x + 1::    return x + 2"])
    (r,) = [r for r in res["rows"] if r["kind"] == "replace"]
    assert r["outcome"] == "killed" and r["runner"] == "warm" and not r.get("went_cold"), r
    assert (session_repo / "session_mod.py").read_text() == SESSION_MOD


SQL_MOD = '''\
def run(sql):
    return sql


def query(n):
    return run(
        f"SELECT a FROM t WHERE n = {int(n)} "
        "GROUP BY a "
        "HAVING COUNT(*) = 2"
    )
'''


def test_a_mutant_inside_a_multi_line_string_runs_the_tests_of_its_statement(repo, capsys):
    # Coverage credits the call to its f-string line only; the plain string lines below it never show up.
    (repo / "sql_mod.py").write_text(SQL_MOD)
    (repo / "test_sql.py").write_text(
        "from sql_mod import query\n\n\ndef test_query():\n"
        "    assert query(1) == 'SELECT a FROM t WHERE n = 1 GROUP BY a HAVING COUNT(*) = 2'\n")
    (repo / "conftest.py").write_text("import sql_mod  # noqa: F401\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    code, res = _run(capsys, "sql_mod.py:query", tests=["test_sql.py"])
    assert code == 0 and res["runner"] == "warm pytest", res
    rows = [r for r in res["rows"] if r["kind"] == "string-literal" and r["line"] in (8, 9)]
    assert len(rows) == 2, res["rows"]
    for r in rows:
        assert r["outcome"] == "killed" and r["runner"] == "warm" and r.get("coverage") != "none", r


ORDERED_MOD = '''\
STATE = []


def seed():
    STATE.append(0)


def remember(x):
    if x > 0:
        STATE.append(x)
    return len(STATE)
'''

ORDERED_TEST = '''\
from ordered_mod import remember, seed


def test_first():
    seed()


def test_second():
    assert remember(-1) == 1  # passes only after test_first
'''


def test_a_kill_that_leans_on_a_test_that_did_not_run_goes_cold(repo, capsys):
    # Only test_second runs remember, and alone it fails unmutated: a warm kill must not count.
    (repo / "ordered_mod.py").write_text(ORDERED_MOD)
    (repo / "test_ordered.py").write_text(ORDERED_TEST)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    code, warm = _run(capsys, "ordered_mod.py:remember", tests=["test_ordered.py"])
    code, cold = _run(capsys, "ordered_mod.py:remember", tests=["test_ordered.py"], cold=True)
    assert _cmp(warm["rows"]) == _cmp(cold["rows"]), (warm["rows"], cold["rows"])
    assert any("fails without the mutant too" in (r.get("went_cold") or "") for r in warm["rows"]), warm["rows"]


CLASH_TEST = '''\
import os
import time

from session_mod import pick


def test_pick():
    fd = os.open("busy.lock", os.O_CREAT | os.O_EXCL)  # one at a time, like a fixed port or database
    try:
        time.sleep(0.5)
        assert pick(1) == 2
        assert pick(9) == 3
    finally:
        os.close(fd)
        os.unlink("busy.lock")
'''


def test_tests_that_clash_side_by_side_run_one_at_a_time(session_repo, capsys):
    (session_repo / "test_session.py").write_text(CLASH_TEST)
    code, warm = _run(capsys, "session_mod.py:pick", tests=["test_session.py"], jobs=3)
    assert code == 0 and warm["runner"] == "warm pytest", warm
    assert any("copies run at once" in n for n in warm["notes"]), warm["notes"]
    code, cold = _run(capsys, "session_mod.py:pick", tests=["test_session.py"], cold=True)
    assert _cmp(warm["rows"]) == _cmp(cold["rows"])


SUB_TEST = '''\
import subprocess
import sys


def test_label():
    out = subprocess.run([sys.executable, "-c", "import session_mod; print(session_mod.pick(1))"],
                         capture_output=True, text=True, check=True).stdout
    assert out.strip() == "2"
'''


def test_code_the_tests_run_in_a_subprocess_goes_cold_not_no_coverage(session_repo, capsys):
    # Coverage in the session sees no line of pick, and the swap cannot reach the subprocess: the control proves it.
    (session_repo / "test_session.py").write_text(SUB_TEST)
    code, warm = _run(capsys, "session_mod.py:pick", tests=["test_session.py"])
    assert code == 0, warm
    assert not [r for r in warm["rows"] if r.get("coverage") == "none"], warm["rows"]
    code, cold = _run(capsys, "session_mod.py:pick", tests=["test_session.py"], cold=True)
    assert _cmp(warm["rows"]) == _cmp(cold["rows"])


# --- caller-written mutants: --patch, --replace, --replay ------------------------------------

RETURN_HI = '''\
--- a/mod.py
+++ b/mod.py
@@ -1,4 +1,4 @@
 def clamp(x, lo, hi):
     if x < lo:
-        return lo
+        return hi
     if x > hi:
'''


def _caller(capsys, cmd=PYTEST, **kw) -> tuple[int, dict]:
    code = command.run(kw.pop("at", None), cmd, fmt="json", **kw)
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_patch_and_replace_run_through_the_guarded_path(repo, tmp_path, capsys, cold):
    (tmp_path / "hi.diff").write_text(RETURN_HI)
    code, res = _caller(capsys, cold=cold, patches=[str(tmp_path / "hi.diff")],
                        replaces=["mod.py:if x < lo::if x <= lo", "mod.py:return x\n::return x + 0\n"])
    assert code == 0, res
    assert (res["symbol"], res["caller_mutants"], res["mutants"]) == ("clamp@1", 3, 3)  # the function around them
    assert res["control"]["outcome"] == "killed" and res["control"]["failed"] == ["test_mod.py::test_clamp"]
    rows = {r["name"]: r for r in res["rows"] if r["kind"] != "control"}
    assert list(rows) == ["hi.diff", "if x < lo::if x <= lo", "return x ::return x + 0"]  # --replace shown cut short
    hi = rows["hi.diff"]
    assert (hi["source"], hi["outcome"], hi["line"], hi["function"]) == ("patch", "killed", 3, "clamp@1")
    assert hi["failed"] == ["test_mod.py::test_clamp"]  # a kill names its tests
    assert rows["if x < lo::if x <= lo"]["outcome"] == "survived"  # equivalent: clamp(lo) returns lo either way
    assert rows["return x ::return x + 0"]["outcome"] == "survived"
    assert len({r["id"] for r in res["rows"]}) == len(res["rows"])
    assert (repo / "mod.py").read_text() == MOD


def test_a_patch_and_a_replace_of_the_same_change_share_an_id(repo, tmp_path, capsys):
    (tmp_path / "hi.diff").write_text(RETURN_HI)
    command.run(None, [], fmt="json", list_only=True, patches=[str(tmp_path / "hi.diff")])
    patch = json.loads(capsys.readouterr().out)["planned"][-1]
    command.run(None, [], fmt="json", list_only=True, replaces=["mod.py:return lo::return hi"])
    replace = json.loads(capsys.readouterr().out)["planned"][-1]
    assert patch["id"] == replace["id"] and patch["id"].startswith("m")
    command.run(None, [], fmt="json", list_only=True, replaces=["mod.py:return lo::return hi"])
    assert json.loads(capsys.readouterr().out)["planned"][-1]["id"] == patch["id"]  # stable across runs


def test_a_mutant_in_a_function_the_tests_do_not_run_is_not_a_kill(repo, capsys):
    code, res = _caller(capsys, cold=True, replaces=["mod.py:return lo::return hi", "mod.py:return 1::return 2"])
    assert code == 0, res
    assert [(c["function"], c["outcome"]) for c in res["controls"]] == [("unused@17", "survived")]
    unused = next(r for r in res["rows"] if r["kind"] == "replace" and r["function"] == "unused@17")
    assert unused["outcome"] == "not-a-kill" and "control of unused@17 survived" in unused["why"]
    assert res["counts"] == {"killed": 1, "survived": 0, "timeout": 0, "crashed": 0, "not-a-kill": 1, "not-run": 0, "unconfirmed": 0, "needs-cold": 0}


def test_a_mutant_that_does_not_load_is_not_a_kill(repo, capsys):
    # A syntax error never runs; a throw at module level stops pytest's collection (exit 2): neither is a kill.
    code, res = _caller(capsys, cold=True, tests=["test_mod.py"],
                        replaces=["mod.py:return lo::return lo +", "mod.py:def unused(x):::raise ImportError('boom')\ndef unused(x):"])
    assert code == 0, res
    rows = [r for r in res["rows"] if r["kind"] != "control"]
    assert [(r["outcome"], r["why"].split(":")[0]) for r in rows] == [
        ("not-a-kill", "the mutant does not compile"), ("not-a-kill", "pytest exit 2")]
    assert rows[1]["function"] is None  # module level: no control of its own


def test_caller_mutants_that_do_not_place_exactly_stop_the_run(repo, tmp_path, capsys):
    with pytest.raises(SystemExit, match="not in the file"):
        command.run(None, PYTEST, replaces=["mod.py:return lo ::return hi"])
    with pytest.raises(SystemExit, match=r"occurs 3 times \(lines 3, 5, 19\)"):
        command.run(None, PYTEST, replaces=["mod.py:        return::        yield"])
    with pytest.raises(SystemExit, match="give <file>:<old>::<new>"):
        command.run(None, PYTEST, replaces=["mod.py:return lo"])
    with pytest.raises(SystemExit, match="one file per run"):
        command.run(None, PYTEST, replaces=["mod.py:return lo::return hi", "other.py:X = 1::X = 2"])
    two = RETURN_HI + RETURN_HI.replace("mod.py", "other.py")
    (tmp_path / "two.diff").write_text(two)
    with pytest.raises(SystemExit, match="a patch changes one file"):
        command.run(None, PYTEST, patches=[str(tmp_path / "two.diff")])
    assert capsys.readouterr().out == ""


def test_a_hunk_header_picks_one_of_several_matches():
    from app.services.mutate import caller

    src = b"a\n    return 1\nb\n    return 1\n"
    edit = caller.locate(src, b"    return 1\n", b"    return 2\n", 4, "--patch x")
    assert (edit.line, edit.start, edit.key) == (4, src.rindex(b"    return 1"), (4, 11, "1", "2"))
    with pytest.raises(SystemExit, match="occurs 2 times"):
        caller.locate(src, b"    return 1\n", b"    return 2\n", 9, "--patch x")


def test_replay_runs_one_mutant_again_by_its_id(repo, tmp_path, capsys, monkeypatch):
    code, res = _caller(capsys, cold=True, replaces=["mod.py:return lo::return hi", "mod.py:if x < lo::if x <= lo"])
    killed = next(r for r in res["rows"] if r["outcome"] == "killed" and r["kind"] == "replace")
    monkeypatch.chdir(tmp_path)  # replay runs from the folder the mutant ran in
    receipt = tmp_path / "receipt.json"
    code, again = _caller(capsys, cmd=[], cold=True, replay=killed["id"], receipt=str(receipt))
    assert code == 0, again
    assert again["replay"] == killed["id"] and again["tests"] == ["test_mod.py"]
    assert [(r["id"], r["outcome"], r["failed"]) for r in again["rows"] if r["kind"] != "control"] == [
        (killed["id"], "killed", ["test_mod.py::test_clamp"])]
    assert json.loads(receipt.read_text())["rows"] == again["rows"]
    # srcly's own mutants replay too.
    monkeypatch.chdir(repo)
    _, own = _caller(capsys, at="mod.py:clamp", cold=True, limit=1)
    first = own["rows"][1]
    _, again = _caller(capsys, cmd=[], cold=True, replay=first["id"])
    assert [(r["kind"], r["outcome"]) for r in again["rows"]] == [("control", "killed"), (first["kind"], first["outcome"])]
    with pytest.raises(SystemExit, match="no record of that mutant"):
        command.run(None, [], replay="m0123456789a")


def test_the_receipt_is_complete(repo, tmp_path, capsys):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], cwd=repo, check=True)
    receipt = tmp_path / "r.json"
    code = command.run("mod.py:clamp", PYTEST, cold=True, fmt="md", receipt=str(receipt), replaces=["mod.py:return lo::return hi"])
    assert code == 0
    md = capsys.readouterr().out
    assert "1 caller-written mutant and 9 of its own" in md
    assert "Killed (the tests that failed):" in md and "test_mod.py::test_clamp" in md
    res = json.loads(receipt.read_text())
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    assert res["checkout"] == {"top": str(repo.resolve()), "head": head, "dirty": False}
    for key in ("srcly", "started", "total_s", "command", "tests", "runner", "baseline_s", "timeout_s", "control", "rows", "counts"):
        assert key in res, key
    assert all(r["id"] and r["failed"] is not None for r in res["rows"])
    assert all(r["failed"] for r in res["rows"] if r["outcome"] == "killed")


# --- every runner: no test ran and a file that does not load are not a kill ------------------

def _node_summary(mark: str, tests: int, passed: int, fail: int, skipped: int = 0) -> str:
    # Node 24's whole summary, suites and duration included.
    return "".join(f"{mark} {k} {v}\n" for k, v in (("tests", tests), ("suites", 0), ("pass", passed), ("fail", fail),
                   ("cancelled", 0), ("skipped", skipped), ("todo", 0), ("duration_ms", "93.1")))


NODE_SPEC = {  # captured from Node 24.10 (spec, the default off a TTY) and its TAP reporter
    "fails": "✔ adds (0.3ms)\n✖ breaks (0.5ms)\n" + _node_summary("ℹ", 2, 1, 1)
             + "\n✖ failing tests:\n\ntest at a.test.mjs:3:1\n✖ breaks (0.5ms)\n  AssertionError: 2 == 3\n",
    "passes": "✔ ok (0.29ms)\n" + _node_summary("ℹ", 1, 1, 0),
    "empty": "✔ empty.test.mjs (63ms)\n" + _node_summary("ℹ", 1, 1, 0),
    "skipped": "﹣ a (0.28ms) # SKIP\n" + _node_summary("ℹ", 1, 0, 0, 1),
    "load": "SyntaxError: Unexpected identifier 'error'\n✖ load.test.mjs (69ms)\n" + _node_summary("ℹ", 1, 0, 1),
    "tap": "TAP version 13\n# Subtest: adds\nok 1 - adds\n# Subtest: breaks\nnot ok 2 - breaks\n# Subtest: load.test.mjs\n"
           "not ok 3 - load.test.mjs\n1..3\n" + _node_summary("#", 3, 1, 2),
    "tap-load": "TAP version 13\n# Subtest: load.test.mjs\nnot ok 1 - load.test.mjs\n1..1\n" + _node_summary("#", 1, 0, 1),
    "tap-skipped": "TAP version 13\n# Subtest: a\nok 1 - a # SKIP\n1..1\n" + _node_summary("#", 1, 0, 0, 1),
    "dot": "..X\n",
}


@pytest.mark.parametrize("out, code, want", [
    ("fails", 1, ("killed", "breaks", ["breaks"])),
    ("passes", 0, ("survived", "1 tests passed", [])),
    ("empty", 0, ("not-a-kill", "no test ran", [])),
    ("skipped", 0, ("not-a-kill", "no test ran", [])),
    ("tap-skipped", 0, ("not-a-kill", "no test ran", [])),
    ("load", 1, ("not-a-kill", "a test file failed to load: load.test.mjs", [])),
    ("tap", 1, ("killed", "breaks", ["breaks"])),
    ("tap-load", 1, ("not-a-kill", "a test file failed to load: load.test.mjs", [])),
    ("dot", 1, ("killed", "exit 1: ..X", [])),  # a reporter srcly cannot read: the exit code, as before
])
def test_node_test_rows_decide_the_outcome(tmp_path, out, code, want):
    outcome, why, _, failed = runners.node_outcome(code, NODE_SPEC[out], ["a.test.mjs", "empty.test.mjs", "load.test.mjs"], tmp_path)
    assert (outcome, why, failed) == want


def _bun_summary(passed: int, fail: int, error: int = 0, skip: int = 0) -> str:
    rows = [(passed, "pass"), (skip, "skip"), (fail, "fail"), (error, "error")]
    return "".join(f" {n} {k}\n" for n, k in rows if n or k in ("pass", "fail")) + "Ran 2 tests across 2 files. [7.00ms]\n"


def _junit(*cases: tuple[str, str, str, str]) -> str:
    # captured from Bun 1.3.6's --reporter=junit: one testsuite per file, a describe nests another
    body = "".join(f'<testsuite name="{f}" file="{f}"><testcase name="{n}" classname="{c}" file="{f}">'
                   + {"failed": '<failure type="AssertionError" />', "skipped": "<skipped />", "passed": ""}[st]
                   + "</testcase></testsuite>" for f, c, n, st in cases)
    return f'<?xml version="1.0" encoding="UTF-8"?><testsuites name="bun test">{body}</testsuites>'


BUN = {  # (JUnit file or None, the summary Bun prints)
    "fails": (_junit(("a.test.ts", "clamp", "clamps low", "passed"), ("a.test.ts", "", "breaks", "failed")),
              "(fail) breaks\n" + _bun_summary(1, 1)),
    "passes": (_junit(("a.test.ts", "clamp", "clamps low", "passed")), _bun_summary(1, 0)),
    # a file that does not load: one fail and one error, and no report when it is the only file
    "load": (None, "error: Cannot find module './nope' from 'load.test.ts'\n" + _bun_summary(0, 1, 1)),
    "load-and-pass": (_junit(("a.test.ts", "clamp", "clamps low", "passed")),
                      "error: Cannot find module './nope'\n" + _bun_summary(1, 1, 1)),
    "skipped": (_junit(("a.test.ts", "", "s", "skipped")), _bun_summary(0, 0, skip=1)),
    "empty": (None, _bun_summary(0, 0)),  # a test file with no test in it
    "between": (_junit(("a.test.ts", "clamp", "clamps low", "passed")),
                "error: late\n# Unhandled error between tests\n" + _bun_summary(1, 0, 1)),
    "no-match": (None, 'Test filter "./zz.test.ts" had no matches in --cwd="/r"\n'),
    "exited": (None, "a.test.ts:\nfatal: config file not found\n"),  # the code under test called process.exit
}


@pytest.mark.parametrize("case, code, want", [
    ("fails", 1, ("killed", "a.test.ts > breaks", ["a.test.ts > breaks"], 1)),
    ("passes", 0, ("survived", "1 tests passed", [], 1)),
    ("load", 1, ("not-a-kill", "a test file failed to load: a.test.ts, load.test.ts", [], 0)),
    ("load-and-pass", 1, ("not-a-kill", "a test file failed to load: load.test.ts", [], 1)),
    ("skipped", 0, ("not-a-kill", "no test ran", [], 0)),
    ("empty", 0, ("not-a-kill", "no test ran", [], 0)),
    ("between", 1, ("killed", "bun failed the run with every test passing: error: late", [], 1)),
    ("no-match", 1, ("not-a-kill", 'Test filter "./zz.test.ts" had no matches in --cwd="/r"', [], 0)),
    ("exited", 2, ("crashed", "bun stopped before its summary (exit 2): fatal: config file not found", [], 0)),
])
def test_bun_test_report_and_summary_decide_the_outcome(tmp_path, case, code, want):
    xml, out = BUN[case]
    report = None
    if xml is not None:
        (tmp_path / "r.xml").write_text(xml)
        report = runners.bun_report(tmp_path / "r.xml", tmp_path)
    listed = ["a.test.ts"] if case == "between" else ["a.test.ts", "load.test.ts"]  # every listed file loaded
    outcome, why, passed, failed, ran = runners.bun_outcome(code, out, report, listed, tmp_path)
    assert (outcome, why, failed, passed) == want
    if case == "passes":
        assert ran == [Path(os.path.realpath(tmp_path / "a.test.ts"))]


def test_failing_tests_are_named_for_vitest_and_pytest(tmp_path):
    report = {"testResults": [{"name": str(tmp_path / "src/a.test.ts"), "assertionResults": [
        {"status": "passed", "fullName": "a ok"}, {"status": "failed", "fullName": "a > breaks"}]}]}
    assert runners.vitest_failed(report, tmp_path) == ["src/a.test.ts > a > breaks"]
    out = "FAILED tests/t.py::test_a[x y] - AssertionError: no\nERROR tests/t.py::test_b - boom\n1 failed, 1 error"
    assert runners.pytest_failed(None, out) == ["tests/t.py::test_a[x y]", "tests/t.py::test_b"]
    (tmp_path / "f.txt").write_text("t.py::a\nt.py::a\nt.py::b\n")
    assert runners.pytest_failed(tmp_path / "f.txt", "") == ["t.py::a", "t.py::b"]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_node_test_load_failure_is_not_a_kill_and_a_kill_names_its_test(tmp_path, capsys, monkeypatch):
    root = tmp_path / "nrepo"
    root.mkdir()
    (root / "package.json").write_text('{"type": "module"}')
    (root / "clamp.mjs").write_text("export function clamp(x, lo) {\n  if (x < lo) {\n    return lo;\n  }\n  return x;\n}\n")
    (root / "clamp.test.mjs").write_text(
        "import test from 'node:test';\nimport assert from 'node:assert';\nimport { clamp } from './clamp.mjs';\n"
        "test('clamps low', () => assert.equal(clamp(-1, 0), 0));\n")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    monkeypatch.chdir(root)
    code, res = _caller(capsys, cmd=["node", "--test"], tests=["clamp.test.mjs"], replaces=[
        "clamp.mjs:return lo;::return x;",  # a kill
        "clamp.mjs:export function clamp::throw new Error('load');\nexport function clamp",  # the test file cannot load
    ])
    assert code == 0, res
    rows = [r for r in res["rows"] if r["kind"] != "control"]
    assert [(r["outcome"], r["failed"]) for r in rows] == [("killed", ["clamps low"]), ("not-a-kill", [])]
    assert rows[1]["why"] == "a test file failed to load: clamp.test.mjs"


@pytest.mark.skipif(shutil.which("bun") is None, reason="needs bun")
def test_bun_test_runs_only_the_listed_files_and_a_load_failure_is_not_a_kill(tmp_path, capsys, monkeypatch):
    root = tmp_path / "brepo"
    (root / "nested").mkdir(parents=True)
    (root / "package.json").write_text('{"type": "module"}')
    (root / "clamp.ts").write_text(
        "export function clamp(x: number, lo: number): number {\n  if (x < lo) {\n    return lo;\n  }\n  return x;\n}\n")
    (root / "clamp.test.ts").write_text(
        'import { describe, expect, test } from "bun:test";\nimport { clamp } from "./clamp";\n'
        'describe("clamp", () => {\n  test("clamps low", () => expect(clamp(-1, 0)).toBe(0));\n'
        '  test("keeps in range", () => expect(clamp(3, 0)).toBe(3));\n});\n')
    # Same file name one folder down, and it always fails: a bare `clamp.test.ts` filter would run it too.
    (root / "nested" / "clamp.test.ts").write_text('import { expect, test } from "bun:test";\ntest("other", () => expect(1).toBe(2));\n')
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    monkeypatch.chdir(root)
    code, res = _caller(capsys, cmd=["bun", "test"], at="clamp.ts:clamp", tests=["clamp.test.ts"], replaces=[
        "clamp.ts:export function clamp::throw new Error('load');\nexport function clamp",  # the test file cannot load
    ])
    assert code == 0, res
    assert res["control"]["outcome"] == "killed" and res["control"]["failed"][0].startswith("clamp.test.ts > clamp > ")
    rows = [r for r in res["rows"] if r["kind"] != "control"]
    kills = [r for r in rows if r["source"] == "srcly" and r["outcome"] == "killed"]
    assert kills and all(f.startswith("clamp.test.ts > clamp > ") for r in kills for f in r["failed"])
    load = next(r for r in rows if r["source"] != "srcly")
    assert (load["outcome"], load["why"]) == ("not-a-kill", "a test file failed to load: clamp.test.ts")


# --- review regressions ---------------------------------------------------------------------------


def _planned_caller(capsys, **kw) -> dict:
    command.run(kw.pop("at", None), [], fmt="json", list_only=True, **kw)
    return json.loads(capsys.readouterr().out)


def test_a_def_line_or_an_appended_line_belongs_to_its_function(repo, tmp_path, capsys):
    (repo / "mod.py").write_text(MOD.replace("def count_down(x):", "def count_down(x, step=1):"))
    for replace in ("mod.py:def count_down(x, step=1)::def count_down(x, step=2)", "mod.py:step=1::step=2"):
        assert _planned_caller(capsys, replaces=[replace])["planned"][-1]["function"] == "count_down@9"
    tail = "--- a/mod.py\n+++ b/mod.py\n@@ -21,3 +21,4 @@\n     if x:\n         return 1\n     return 0\n+    return 2\n"
    (tmp_path / "tail.diff").write_text(tail)
    assert _planned_caller(capsys, patches=[str(tmp_path / "tail.diff")])["planned"][-1]["function"] == "unused@17"


def test_srclys_own_mutants_on_one_line_have_their_own_ids(repo, capsys):
    (repo / "mod.py").write_text("def both(a, b, c, d):\n    if a < b and c < d:\n        return 1\n    return 0\n")
    planned = _planned_caller(capsys, at="mod.py:both")["planned"]
    off = [p["id"] for p in planned if p["kind"] == "off-by-one"]
    assert len(off) == 2 and len(set(off)) == 2


def test_a_listing_does_not_replace_a_runs_record(repo, capsys, monkeypatch, tmp_path):
    _, res = _caller(capsys, cold=True, replaces=["mod.py:return lo::return hi"])
    mid = res["rows"][-1]["id"]
    _planned_caller(capsys, replaces=["mod.py:return lo::return hi"])
    receipt = tmp_path / "out" / "r.json"
    receipt.parent.mkdir()
    monkeypatch.chdir(receipt.parent)
    code, again = _caller(capsys, cmd=[], cold=True, replay=mid, receipt="r.json")  # relative to the caller's folder
    assert code == 0 and again["rows"][-1]["outcome"] == "killed"
    assert receipt.exists() and not (repo / "r.json").exists()
    assert {"started", "total_s", "schema"} <= set(again)  # stdout's JSON is the whole receipt


def test_replay_picks_the_record_of_the_checkout_it_runs_in(repo, tmp_path, capsys, monkeypatch):
    other = tmp_path / "other"
    shutil.copytree(repo, other)
    _, a = _caller(capsys, cold=True, replaces=["mod.py:return lo::return hi"])
    monkeypatch.chdir(other)
    _, b = _caller(capsys, cold=True, replaces=["mod.py:return lo::return hi"])
    assert a["rows"][-1]["id"] == b["rows"][-1]["id"]
    _, again = _caller(capsys, cmd=[], cold=True, replay=a["rows"][-1]["id"])
    assert again["checkout"]["top"] == str(other.resolve())
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="ran in 2 checkouts"):
        command.run(None, [], replay=a["rows"][-1]["id"])


def test_replay_after_the_file_moves(repo, capsys):
    _, res = _caller(capsys, cold=True, replaces=["mod.py:return lo::return hi"])
    mid = res["rows"][-1]["id"]
    (repo / "mod.py").write_text("import os\n\n" + MOD)
    _, again = _caller(capsys, cmd=[], cold=True, replay=mid)
    assert again["replay"] == mid and again["replayed_as"] != mid
    assert again["rows"][-1]["line"] == 5 and again["rows"][-1]["outcome"] == "killed"
    # srcly's own mutants are found again by operator and text.
    _, own = _caller(capsys, at="mod.py:clamp", cold=True, limit=1)
    first = own["rows"][1]
    (repo / "mod.py").write_text("import sys\n" + (repo / "mod.py").read_text())
    _, again = _caller(capsys, cmd=[], cold=True, replay=first["id"])
    assert again["rows"][-1]["kind"] == first["kind"] and again["rows"][-1]["line"] == first["line"] + 1


def test_replay_stops_when_the_recorded_line_picks_another_match(repo, tmp_path, capsys):
    # `return 9` sits on lines 3 and 5; the hunk's header picks line 5. Two lines added above move the other one to 5.
    (repo / "f.py").write_text("def f(x):\n    if x > 1:\n        return 9\n    if x > 0:\n        return 9\n    return 0\n")
    (repo / "test_f.py").write_text("from f import f\n\n\ndef test_f():\n    assert f(1) == 9\n    assert f(2) == 9\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    (tmp_path / "d.diff").write_text("--- a/f.py\n+++ b/f.py\n@@ -5,1 +5,1 @@\n-        return 9\n+        return 8\n")
    _, res = _caller(capsys, cold=True, tests=["test_f.py"], patches=[str(tmp_path / "d.diff")])
    assert (res["rows"][-1]["line"], res["rows"][-1]["outcome"]) == (5, "killed")
    (repo / "f.py").write_text("\n\n" + (repo / "f.py").read_text())
    with pytest.raises(SystemExit, match="recorded line no longer picks the same one"):
        command.run(None, [], replay=res["rows"][-1]["id"])


def test_a_hunk_is_read_by_its_line_counts(repo, tmp_path):
    from app.services.mutate import caller

    src = b"a = 1\n-- note\nb = 2\n"
    diff = b"--- a/x.py\n+++ b/x.py\n@@ -1,3 +1,2 @@\n a = 1\n--- note\n-b = 2\n+b = 3\n"
    (tmp_path / "x.py").write_bytes(src)
    _, hunks = caller.parse_patch(diff, tmp_path, tmp_path, "--patch d")
    assert hunks == [(src, b"a = 1\nb = 3\n", 1)]
    with pytest.raises(SystemExit, match="ends before its header's line counts"):
        caller.parse_patch(b"--- a/x.py\n+++ b/x.py\n@@ -1,3 +1,3 @@\n a = 1\n", tmp_path, tmp_path, "--patch d")


def test_a_function_named_by_a_dotted_key_gets_its_control():
    import tempfile

    from app.services.mutate import caller

    src = b'export const routes = {\n  "a.b": function (x) {\n    return x + 1;\n  },\n};\n'
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "x.ts"
        f.write_bytes(src)
        cm = caller.build("replace", "r", f, Path(d), src, [(b"x + 1", b"x + 2", None)], "--replace x.ts")
        name, start = mutants.enclosing(f, *cm.where(src))
        assert name.endswith("a.b@2")
        assert mutants.control_for(f, src, start).kind == "control"
        assert mutants.plan(f, name, start=start).lines == (2, 4)


ROUTES = '''\
export function table() {
  return {
    "code-key": (row) => (row.key ? 1 : 2),
  };
}
export const routes = {
  "/api/run": (body) => (body.path ? start(body.path) : other(body)),
  "/api/stop": (body) => { stop(body); return { stopped: true }; }, "/api/go": (body) => (body.x ? 1 : 2),
  list: wrap((body) => {
    const inner = (x) => (x ? 1 : 2);
    return inner(body);
  }),
};
'''


def test_changed_rows_carry_the_id_srcly_changes_gives_and_find_handlers_by_key(repo, capsys):
    # #1061, #1062: a handler on one line under a quoted key, two on one line, and a callback with no name.
    from app.services import reporting
    from app.services.changelens import service
    from app.services.changelens.window import Params

    _commit(repo, "base")
    (repo / "routes.ts").write_text(ROUTES)
    _commit(repo, "routes")
    assert command.run(None, [], changed=True, base="HEAD~1", list_only=True, fmt="json") == 0
    res = json.loads(capsys.readouterr().out)
    payload = service.build_payload(repo, Params(window="custom", mode="net", base="HEAD~1", head="HEAD"))
    want = {c["id"] for c in json.loads(reporting._json_dumps(payload))["chunks"] if c["kind"] in ("function", "method")}
    rows = [f["changed"]["id"] for f in res["functions"]] + [s["id"] for s in res["changed"]["skipped"]]
    assert sorted(rows) == sorted(want) and len(want) >= 4
    found = {f["changed"]["id"].split("::")[1]: f["symbol"] for f in res["functions"]}
    assert found['routes."/api/run"'] == "routes./api/run@7" and found['routes."/api/go"'] == "routes./api/go@8"
    # The wrapped callback has no name: its own row says so, and the named function in it does not stand in for it.
    assert [s["reason"] for s in res["changed"]["skipped"]] == ["no-named-function"], res["changed"]["skipped"]
    # A line that opens a handler names it, also inside a function; the other lines name the function around them.
    for line, symbol in ((7, "routes./api/run@7"), (3, "code-key@3"), (2, "table@1")):
        assert command.run(f"routes.ts@{line}", [], list_only=True, fmt="json") == 0
        got = json.loads(capsys.readouterr().out)
        assert got["symbol"].endswith(symbol), got["symbol"]
        assert line == 2 or "negate" in {p["kind"] for p in got["planned"]}
    # A deleted function and a test have a row too.
    (repo / "routes.ts").write_text(ROUTES.replace("export function table", "// export function table").replace('"code-key": (row) => (row.key ? 1 : 2),', "").split("export const routes")[1].join(["export const routes", ""]))
    (repo / "routes.test.ts").write_text("export function helper(x) {\n  return x ? 1 : 2;\n}\n")
    _commit(repo, "drop table")
    command.run(None, [], changed=True, base="HEAD~1", list_only=True, fmt="json")
    skipped = {s["id"]: s["reason"] for s in json.loads(capsys.readouterr().out)["changed"]["skipped"]}
    assert skipped["routes.ts::table"] == "deleted" and skipped["routes.test.ts::helper"] == "not-code", skipped


def test_at_takes_a_line_and_a_git_root_path(repo, capsys, monkeypatch):
    # `srcly changes` prints Git-root paths and a start line: break-it feeds them to --at as they are.
    sub = repo / "pkg"
    sub.mkdir()
    (sub / "conftest.py").write_text("")
    monkeypatch.chdir(sub)
    by_root = _planned_caller(capsys, at="mod.py:clamp")
    assert (by_root["file"], by_root["symbol"]) == ("../mod.py", "clamp")
    monkeypatch.chdir(repo)
    by_line = _planned_caller(capsys, at="mod.py@11")  # inside count_down's while
    assert (by_line["symbol"], by_line["lines"]) == ("count_down@9", [9, 14])
    assert [p["id"] for p in by_line["planned"]] == [p["id"] for p in _planned_caller(capsys, at="mod.py:count_down")["planned"]]
    with pytest.raises(SystemExit, match="line 8 of mod.py is in no named function"):
        command.run("mod.py@8", [], list_only=True)


# --- kill strength, low-signal tags and ranking (M4) ---------------------------------------------------

KILL_MOD = '''\
from fmt import pad


def scale(x):
    return x * 2


def half(x):
    return x // 2


def ratio(a, b):
    if b == 0:
        return 0
    return a / b
'''

KILL_FMT = '''\
def pad(n):
    return "%03d" % n
'''

KILL_TEST = '''\
from fmt import pad
from kill_mod import half, ratio, scale


def test_scale_report():
    assert pad(scale(2)) == "004"


def test_half_report():
    assert pad(half(8)) == "004"


def test_half():
    assert half(8) == 4


def test_ratio():
    assert ratio(1, 0) == 0
    assert ratio(4, 2) == 2
'''


@pytest.fixture
def kill_repo(repo):
    (repo / "kill_mod.py").write_text(KILL_MOD)
    (repo / "fmt.py").write_text(KILL_FMT)
    (repo / "test_kill.py").write_text(KILL_TEST)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    return repo


def _row(res, kind, old, new):
    return next(r for r in res["rows"] if (r["kind"], r["old"], r["new"]) == (kind, old, new))


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_a_kill_only_a_later_error_sees_is_weak(kill_repo, capsys, cold):
    code, res = _run(capsys, "kill_mod.py:scale", tests=["test_kill.py"], cold=cold)
    assert code == 0, res
    # scale() → None: only pad() chokes on it, in a frame that is neither the test nor scale(). Coverage, not a check.
    weak = _row(res, "return-value", "x * 2", "None")
    assert weak["outcome"] == "killed" and weak["strength"] == "weak", weak
    assert [e["kind"] for e in weak["evidence"] if not e.get("after_failure")] == ["downstream"]
    assert weak["evidence"][0]["where"].endswith("fmt.py:2")
    # `2` → `3`: the test's own assertion fails.
    strong = _row(res, "swap-constant", "2", "3")
    assert strong["strength"] == "strong" and strong["evidence"][0]["kind"] == "assert"
    assert res["weak_kills"] == 1
    assert "claimed" not in weak  # no --base: no change to claim it
    md = command._format(res)
    assert "1 weak kill, no test that runs the line checked the result (downstream): kill_mod.py:" in md, md


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_an_error_raised_through_the_function_is_strong(kill_repo, capsys, cold):
    code, res = _run(capsys, "kill_mod.py:ratio", tests=["test_kill.py"], cold=cold)
    assert code == 0, res
    r = _row(res, "drop-guard", "b == 0", "False")
    assert r["outcome"] == "killed" and r["strength"] == "strong"
    assert r["evidence"][0]["kind"] == "through" and r["evidence"][0]["exc"] == "ZeroDivisionError"


@pytest.mark.parametrize("core", [None, "sysmon"])
def test_the_warm_session_looks_past_a_weak_first_failure(kill_repo, capsys, monkeypatch, core):
    # sysmon (coverage.py's default from 3.14) maps a line to the first test that ran it only, so test_half went unseen.
    if core:
        monkeypatch.setenv("COVERAGE_CORE", core)
    code, res = _run(capsys, "kill_mod.py:half", tests=["test_kill.py"])
    assert code == 0 and res["runner"] == "warm pytest", res
    r = _row(res, "return-value", "x // 2", "None")
    # The verdict is the first failure's (test_half_report, downstream), as M3; a fresh child then ran test_half,
    # whose assertion fails, and test_half passes without the mutant: strong.
    assert r["failed"] == ["test_kill.py::test_half_report"] and r["tests_run"] == 1
    assert [(e["test"].split("::")[1], e["kind"], e.get("probe", False)) for e in r["evidence"]] == [
        ("test_half_report", "downstream", False), ("test_half", "assert", True)]
    assert r["strength"] == "strong"
    assert res["evidence_s"] >= 0 and "Kill evidence:" in command._format(res)
    code, cold = _run(capsys, "kill_mod.py:half", tests=["test_kill.py"], cold=True)
    assert _cmp(cold["rows"]) == _cmp(res["rows"])  # the evidence runs never change a verdict


def test_a_kill_by_pytest_fail_is_a_strong_assert(repo, capsys):
    # pytest.fail raises Failed, whose __module__ reads "builtins": the class, not the module string, says it asserted.
    (repo / "kill_mod.py").write_text(KILL_MOD)
    (repo / "fmt.py").write_text(KILL_FMT)
    (repo / "test_fail.py").write_text(
        "import pytest\nfrom kill_mod import scale\n\n\n"
        "def test_scale():\n    if scale(2) != 4:\n        pytest.fail('scale(2) should be 4')\n"
    )
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    code, res = _run(capsys, "kill_mod.py:scale", tests=["test_fail.py"], cold=True)
    assert code == 0, res
    strong = _row(res, "swap-constant", "2", "3")
    assert strong["outcome"] == "killed" and strong["strength"] == "strong", strong
    assert strong["evidence"][0]["kind"] == "assert" and strong["evidence"][0]["exc"] == "Failed"


def test_uncovered_evidence_and_failures_after_the_first_never_count():
    rows = [
        {"kind": "return-value", "outcome": "killed", "id": "a", "function": "f",
         "evidence": [{"test": "t::other", "kind": "assert"}]},
        {"kind": "return-value", "outcome": "killed", "id": "b", "function": "f",
         "evidence": [{"test": "t::cov", "kind": "downstream"}, {"test": "t::cov2", "kind": "assert", "after_failure": True}]},
        {"kind": "return-value", "outcome": "killed", "id": "c", "function": "f",
         "evidence": [{"test": "t::cov", "kind": "assert", "touched": True}]},
        {"kind": "return-value", "outcome": "killed", "id": "e", "function": "f",  # the test's own code
         "evidence": [{"test": "t::cov", "kind": "in-test", "touched": True}]},
        {"kind": "return-value", "outcome": "killed", "id": "d", "function": "f"},  # Vitest: no evidence, no strength
    ]
    command._judge(rows, lambda r: {"t::cov", "t::cov2"}, True)
    assert rows[0]["strength"] == "weak" and rows[0]["evidence"][0] == {"test": "t::other", "kind": "uncovered",
                                                                         "seen": "assert"}
    assert rows[1]["strength"] == "weak" and rows[1]["claimed"] is False
    assert rows[2]["strength"] == "strong" and rows[2]["claimed"] is True
    assert rows[3]["strength"] == "weak" and rows[3]["claimed"] is False
    assert "strength" not in rows[4]


TAG_MOD = '''\
import logging

log = logging.getLogger(__name__)


def handle(x, seen, span, hint=None):
    if id(x) in seen:
        return None
    seen.add(id(x))
    log.debug("handling %s", x)
    span.set_attribute("size", len(x))
    name = x.get("name") or "unknown"
    if not x:
        raise ValueError("empty input")
    if hint:
        log.info(hint)
    return name, x[:40]
'''


def test_low_signal_tags_mark_logs_messages_fallbacks_and_cycle_guards(tmp_path):
    f = tmp_path / "tagged.py"
    notify = "\n\ndef notify(x, message):\n    log.info(message)\n    return x\n"  # reads message only to log it
    f.write_text(TAG_MOD.replace("    return name, x[:40]\n", "    notify(x, message=\"done\")\n    return name, x[:40]\n")
                 + notify)
    got = {(m.kind, m.old, m.new): (m.tags, m.guard) for m in mutants.plan(f, "handle").mutants}
    assert got == {
        ("control", "", 'raise RuntimeError("srcly mutate control")\n    '): ((), False),
        # The guards that return or raise stay leads and rank as guards.
        ("drop-guard", "id(x) in seen", "False"): ((), True),
        ("drop-guard", "not x", "False"): ((), True),
        ("negate", "id(x) in seen", "not (id(x) in seen)"): ((), True),
        ("negate", "not x", "not (not x)"): ((), True),
        ("return-value", "name, x[:40]", "None"): ((), False),
        ("string-literal", "name", ""): ((), False),
        ("swap-logic", "or", "and"): ((), False),
        ("delete-call", 'notify(x, message="done")', "pass"): ((), False),
        ("drop-clause", 'x.get("name") or ', ""): ((), False),
        ("drop-raise", 'raise ValueError("empty input")', "return"): ((), False),
        # Low signal: ranked below every lead, never dropped.
        ("string-literal", "unknown", ""): (("fallback",), False),
        ("drop-clause", ' or "unknown"', ""): (("fallback",), False),
        ("string-literal", "done", ""): (("message", "observability"), False),
        ("drop-kwarg", ', message="done"', ""): (("message", "observability"), False),
        ("delete-call", "seen.add(id(x))", "pass"): (("cycle-guard",), False),
        ("swap-constant", "40", "41"): (("threshold",), False),
        ("negate", "hint", "not (hint)"): (("observability",), False),  # its only branch logs
    }


BASE_MOD = '''\
def clamp(x, lo, hi):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x
'''

BASE_TEST = '''\
from mod import clamp


def test_low():
    assert clamp(-5, 0, 10) == 0


def test_mid():
    assert clamp(5, 0, 10) == 5
'''


def test_base_ranks_the_changes_lines_first_and_claims_its_tests_kills(repo, capsys):
    git = ["git", "-c", "user.email=t@example.com", "-c", "user.name=t"]
    (repo / "mod.py").write_text(BASE_MOD.replace("    if x > hi:\n        return hi\n", ""))
    (repo / "test_mod.py").write_text(BASE_TEST)
    subprocess.run([*git, "add", "-A"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-qm", "base"], cwd=repo, check=True)
    subprocess.run([*git, "checkout", "-qb", "change"], cwd=repo, check=True)
    (repo / "mod.py").write_text(BASE_MOD)  # the change adds the `x > hi` guard
    (repo / "test_mod.py").write_text(BASE_TEST + "\n\ndef test_high():\n    assert clamp(50, 0, 10) == 10\n")
    code, res = _run(capsys, "mod.py:clamp", tests=["test_mod.py"], base="HEAD", whole_function=True)
    assert code == 0, res
    assert res["base"] == "HEAD" and res["changed_lines"] == [[4, 5]]
    assert res["touched_tests"] == ["test_mod.py::test_high"]
    # The new guard's return is killed by the new test's assertion: claimed. The old guard's is not the change's.
    assert _row(res, "return-value", "hi", "None")["claimed"] is True
    assert _row(res, "return-value", "lo", "None")["claimed"] is False
    surv = sorted((r for r in res["rows"] if r["outcome"] == "survived"), key=lambda r: r["rank"])
    # `x > hi` → `>=` (on the change's line) ranks above `x < lo` → `<=` (old code).
    assert [(r["line"], r["old"]) for r in surv] == [(4, ">"), (2, "<")]
    assert surv[0]["rank_reasons"][0] == "in a statement the change touches"
    assert all(r["lead"] for r in surv) and res["leads"] == 2
    # Without --whole-function only the change's own statements run, with the verdicts the whole run gave them.
    _, only = _run(capsys, "mod.py:clamp", tests=["test_mod.py"], base="HEAD")
    kept = [r for r in res["rows"] if r.get("on_change")]
    assert {r["line"] for r in kept} == {4, 5} and _cmp(only["rows"][1:]) == _cmp(kept)
    assert only["scope"] == {"mutants": "changed lines", "changed_lines": [[4, 5]], "without_mutant": [],
                             "left_out": len(res["rows"]) - 1 - len(kept)}


SCOPE_MOD = '''\
def both(a, b, c):
    if (
        a > 1
        and b == 2
    ):
        return c
    log = {}
    return a


def quiet(a):
    x = f"{a}"
    if a:
        return x
    return 0


def gone(a):
    a = abs(a)
    return a > 3


def fewer(a, b, c):
    if (
        a
        and b
        and c
    ):
        return c
    return a


def caught(f):
    try:
        return f()
    except ValueError:
        x = 1
        return x


def told(f, log):
    try:
        return f()
    except TypeError:
        log("bad")


def other(a, b):
    if a:
        b = 1
    else:
        b = 2
    return b
'''


CHAIN = "export function order(items: number[]) {\n  items\n    .sort()\n    .reverse()\n  const n = 1\n  return n\n}\n"


def test_the_change_picks_the_mutants_by_statement_and_an_unmutable_change_is_na(repo, capsys):
    (repo / "[s].py").write_text(SCOPE_MOD)  # a name that is also a Git pattern: it matches s.py
    (repo / "s.py").write_text("x = 1\n")
    (repo / "s.ts").write_text(CHAIN)
    _commit(repo, "base")
    (repo / "s.py").write_text("x = 1\n" * 40)
    (repo / "[s].py").write_text(SCOPE_MOD.replace("b == 2", "b == 3").replace('f"{a}"', 'f"{a}!"').replace("    a = abs(a)\n", "")
                                 .replace("        and b\n", "").replace("ValueError", "KeyError")
                                 .replace("TypeError", "KeyError").replace("    else:\n        b = 2\n", ""))
    (repo / "s.ts").write_text(CHAIN.replace("    .reverse()\n", ""))
    subprocess.run(["git", "config", "diff.interHunkContext", "40"], cwd=repo, check=True)

    def planned(**kw):
        code = command.run(kw.pop("at", None), [], fmt="json", list_only=True, **kw)
        return code, json.loads(capsys.readouterr().out)

    _, res = planned(changed=True, base="HEAD")
    fns = _by_function(res)
    # Line 4 changed: every mutant of the condition is the change's, on whichever of its lines it sits, and none of the body's.
    got = fns["both"]["planned"]
    assert {(m["line"], m["statement"]) for m in got if m["kind"] != "control"} == {(2, 2), (3, 2), (4, 2)}, got
    assert all(m["on_change"] for m in got if m["kind"] != "control") and fns["both"]["scope"]["left_out"] == 2
    assert (fns["quiet"]["na_reason"], fns["gone"]["na_reason"]) == ("change-not-mutable", "no-changed-line")
    # A line deleted from inside a statement changes it, and `empty-except` belongs to the header that names the exception.
    assert {m["kind"] for m in fns["fewer"]["planned"]} == {"control", "drop-guard", "swap-logic", "negate", "drop-clause"}
    assert [m["kind"] for m in fns["caught"]["planned"]] == ["control", "empty-except"]
    assert [m["kind"] for m in fns["told"]["planned"]] == ["control", "delete-call"]
    assert {m["old"] for m in fns["other"]["planned"][1:]} == {"a"}
    assert [m["kind"] for m in fns["order"]["planned"]] == ["control", "delete-call"]
    assert fns["quiet"]["scope"]["without_mutant"] == [[12, 12]] and "lines of quiet@11 that the change touches (12)" in fns["quiet"]["na"]
    # A run of nothing but such functions is N/A, not a pass; mutants the caller wrote run wherever they are.
    assert command.run("[s].py:quiet", PYTEST, base="HEAD", tests=["test_mod.py"], fmt="json") == command.NA_EXIT
    capsys.readouterr()
    _, whole = planned(changed=True, base="HEAD", whole_function=True)
    assert whole["scope"] == {"mutants": "function", "left_out": 0} and "na" not in _by_function(whole)["gone"]
    _, free = planned(at="[s].py:gone")
    assert free["scope"] == {"mutants": "function", "why": "no base"}
    (repo / ".gitattributes").write_text("*.py -diff\n")  # a file marked as binary still has changed lines
    _, mine = planned(at="[s].py:quiet", base="HEAD", replaces=["[s].py:return 0::return 1"])
    assert [(m["kind"], m["line"]) for m in mine["planned"]] == [("control", 12), ("replace", 15)]
    monkey = command._git
    try:
        command._git = lambda top, *a: (_ for _ in ()).throw(OSError("no git")) if "ls-files" in a else monkey(top, *a)
        with pytest.raises(SystemExit, match="could not say which lines"):
            command.run("[s].py:gone", [], base="HEAD", list_only=True)
    finally:
        command._git = monkey


def test_a_change_is_read_in_the_lines_the_file_has_now(repo):
    old = "def f(a, b, c):\n    a = 1\n    x = (\n        a\n        + b\n        + c\n    )\n    y = [\n        a,\n        b,\n    ]\n    return x, y\n"
    (repo / "old.py").write_text(old)
    (repo / "keep.py").write_text("k = 1\n")
    _commit(repo, "base")
    subprocess.run(["git", "mv", "old.py", "new.py"], cwd=repo, check=True)
    # A line added above, then a deletion inside each of two statements, in a renamed file: neither is where it was.
    (repo / "new.py").write_text("import os\n" + old.replace("        + b\n", "").replace("        a,\n", ""))
    got = command._change(repo, "HEAD", "new.py")
    assert (got.lines, got.outlived) == ({1}, {4, 5, 6, 7, 8, 9, 10})
    # `gaps`: between lines 5 and 6, and between 8 and 9. One of them is enough.
    assert got.gaps == {6, 9} and command.Change(gaps=got.gaps).touches([8, 9]) and not command.Change(gaps=got.gaps).touches([9, 10])
    (repo / "fresh.py").write_text("a = 1\nb = 2\n")
    assert {1, 2} <= command._change(repo, "HEAD", "fresh.py").lines
    assert command._change(repo, "HEAD", "keep.py") == command.Change()


def test_the_scope_does_not_narrow_the_tests(repo, capsys):
    # Only test_wrap checks the limit, and it reaches b.py through a.py, whose own change no operator can touch.
    (repo / "b.py").write_text("def high(x):\n    if x > 9:\n        return 1\n    return 0\n")
    (repo / "a.py").write_text('from b import high\n\n\ndef wrap(x):\n    s = f"{x}"\n    if s:\n        return high(x)\n    return 5\n')
    (repo / "test_wrap.py").write_text("from a import wrap\n\n\ndef test_wrap():\n    assert wrap(10) == 0\n")
    (repo / "test_b.py").write_text("from b import high\n\n\ndef test_b():\n    assert high(20) == 1\n")
    _commit(repo, "base")
    (repo / "b.py").write_text((repo / "b.py").read_text().replace("9", "10"))
    (repo / "a.py").write_text((repo / "a.py").read_text().replace('f"{x}"', 'f"{x}!"'))
    code = command.run(None, PYTEST, changed=True, base="HEAD", fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and sorted(res["tests"]) == ["test_b.py", "test_wrap.py"]
    assert {r["kind"]: r["outcome"] for r in _by_function(res)["high"]["rows"]}["off-by-one"] == "killed"


def test_the_report_names_every_statement_with_a_survivor(repo, capsys):
    n = command.FULL + 3
    (repo / "many.py").write_text("def many(x):\n" + "".join(f"    if x == {i + 100} and x > 50:\n        x += 1\n" for i in range(n)) + "    return x\n")
    (repo / "test_many.py").write_text("from many import many\n\n\ndef test_many():\n    assert many(1) == 1\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    code = command.run("many.py:many", PYTEST, tests=["test_many.py"], cold=False)
    out = capsys.readouterr().out
    assert code == 0 and "with no --base there is no change to limit the mutants to" in out, out
    named = {int(m) for m in re.findall(r"^many\.py:(\d+) in many", out, re.M)}
    assert named >= {2 + 2 * i for i in range(n)}, out
    more = int(re.search(r"^(\d+) more statements, one line each", out, re.M).group(1))
    assert len(named) == command.FULL + more and len(re.findall(r"^many\.py:\d+ in many: \d+ survivor", out, re.M)) == more


UNTAGGED_MOD = '''\
def handle(df, user, items, line, buf, args, status):
    df.groupby(level=0)
    send(user, message=build(items, 1))
    s = Span(3, len(line) - 1)
    if args.fmt == "json":
        print("{}")
    else:
        print("text")
    if line == "[DONE]":
        return None
    port = args.port or 8080
    fail(status=404)
    return buf[12:16], s, port


def fail(status):
    raise HTTPError(status_code=status)
'''


def test_low_signal_tags_leave_behaviour_alone(tmp_path):
    # Each line looks like a log, a message, a span, a cap or a default, and is behaviour (the soundness review's cases).
    f = tmp_path / "untagged.py"
    f.write_text(UNTAGGED_MOD)
    tagged = [(m.kind, m.old, m.tags) for m in mutants.plan(f, "handle").mutants if m.tags]
    assert tagged == []


# --- one session for several functions: --changed and several --at -------------------------------------------------

OTHER = '''\
def deco(f):
    return f


@deco
def double(x):
    if x < 0:
        return 0
    return x * 2
'''

OTHER_TEST = '''\
from other import double


def test_double():
    assert double(-3) == 0
    assert double(4) == 8
'''


def _commit(root: Path, message: str) -> None:
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", message], cwd=root,
                   check=True)


def _by_function(res: dict) -> dict:
    return {f["symbol"].split("@")[0]: f for f in res["functions"]}


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_changed_mutates_each_changed_function_in_one_session_as_one_run_each_would(repo, capsys, cold):
    _commit(repo, "base")
    # The diff changes clamp and adds deco and double (a decorated function: its chunk starts on the decorator line);
    # count_down and unused do not change, and a test file is not code.
    (repo / "mod.py").write_text(MOD.replace("    if x > hi:\n        return hi\n", "    if x > hi:\n        return hi  # top\n"))
    (repo / "other.py").write_text(OTHER)
    (repo / "test_other.py").write_text(OTHER_TEST)
    _commit(repo, "change")
    tests = ["test_mod.py", "test_other.py"]
    code = command.run(None, PYTEST, changed=True, base="HEAD~1", tests=tests, cold=cold, fmt="json", whole_function=True)
    res = json.loads(capsys.readouterr().out)
    assert code == 0, res
    fns = _by_function(res)
    assert set(fns) == {"clamp", "deco", "double"}, res
    assert res["changed"]["functions"] == 3 and res["runner"] == ("cold" if cold else "warm pytest")
    assert "rows" not in res and res["counts"] == {k: sum(f["counts"][k] for f in fns.values()) for k in res["counts"]}
    for name, at in (("clamp", "mod.py:clamp"), ("deco", "other.py:deco"), ("double", "other.py:double")):
        f = fns[name]
        assert f["runner"] == res["runner"] and f["tests"] == tests and "copy_s" not in f
        _, one = _run(capsys, at, tests=tests, cold=cold)
        assert _cmp(f["rows"]) == _cmp(one["rows"]), name
        assert f["control"]["outcome"] == one["control"]["outcome"] and f["counts"] == one["counts"]
    assert (repo / "mod.py").read_text() != MOD and subprocess.run(
        ["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout == ""


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_changed_with_base_judges_and_ranks_each_function_as_its_own_run(kill_repo, capsys, cold):
    # --base is also M4's: each function's kill strength, claims and survivor ranks equal an --at --base run's.
    _commit(kill_repo, "base")
    (kill_repo / "kill_mod.py").write_text(KILL_MOD.replace("    return x * 2\n", "    return x * 2  # changed\n")
                                           .replace("    return a / b\n", "    return a / b  # changed\n"))
    (kill_repo / "test_kill.py").write_text(KILL_TEST + "\n\ndef test_scale():\n    assert scale(3) == 6\n")
    _commit(kill_repo, "change")
    tests = ["test_kill.py"]
    code = command.run(None, PYTEST, changed=True, base="HEAD~1", tests=tests, cold=cold, fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["merge_base"] and "weak_kills" in res, res
    fns = _by_function(res)
    assert set(fns) == {"scale", "ratio"}, res
    keys = ("id", "outcome", "strength", "claimed", "rank", "lead", "rank_reasons")
    for name in ("scale", "ratio"):
        _, one = _run(capsys, f"kill_mod.py:{name}", tests=tests, cold=cold, base="HEAD~1")
        assert fns[name]["changed_lines"] == one["changed_lines"], name
        assert [{k: r.get(k) for k in keys} for r in fns[name]["rows"]] == \
            [{k: r.get(k) for k in keys} for r in one["rows"]], name


def test_changed_one_function_with_base_prints_the_text_receipt_and_writes_the_receipt_file(repo, capsys, tmp_path):
    # A diff of one function ran as a one-function run (its rows landed in the session, not the function: KeyError
    # 'rows' in the text report), and the session's own lines went through the one-function formatter, which reads
    # changed_lines whenever `base` is set (KeyError 'changed_lines'). Both crashed before the receipt was written.
    _commit(repo, "base")
    (repo / "mod.py").write_text(MOD.replace("    if x > hi:\n        return hi\n", "    if x > hi:\n        return hi  # top\n"))
    _commit(repo, "change")
    receipt = tmp_path / "receipt.json"
    code = command.run(None, PYTEST, changed=True, base="HEAD~1", tests=["test_mod.py"], receipt=str(receipt))
    out = capsys.readouterr().out
    assert code == 0, out
    assert out.startswith("srcly mutate --changed against HEAD~1: 1 function, 1 ran, 0 N/A"), out
    assert "Tests (1, from --tests): test_mod.py" in out and "killed" in out
    saved = json.loads(receipt.read_text())
    assert saved["base"] == "HEAD~1" and saved["merge_base"] and saved["counts"]
    fn = _by_function(saved)["clamp"]
    assert fn["changed_lines"] and fn["base"] == "HEAD~1"
    # One changed function is still a whole-diff run: its rows are the function's, not the session's.
    assert fn["rows"] and fn["control"]["outcome"] == "killed" and "rows" not in saved and "control" not in saved
    assert fn["counts"] == saved["counts"] and sum(saved["counts"].values()) == len(fn["rows"]) - 1


def _three_function_diff(repo) -> list[str]:
    """Two files, three changed functions (clamp, deco, double): the shape srcly#813 reported, with no project names."""
    _commit(repo, "base")
    (repo / "mod.py").write_text(MOD.replace("    if x > hi:\n        return hi\n", "    if x > hi:\n        return hi  # top\n"))
    (repo / "other.py").write_text(OTHER)
    (repo / "test_other.py").write_text(OTHER_TEST)
    _commit(repo, "change")
    return ["test_mod.py", "test_other.py"]


def _srcly_head() -> str:
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=Path(command.__file__).parent, capture_output=True,
                         text=True, check=True).stdout.strip()
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=top, capture_output=True, text=True, check=True).stdout.strip()


def test_changed_with_base_over_several_functions_prints_the_text_report_and_writes_the_receipt(repo, capsys, tmp_path):
    # srcly#813 (a whole-diff run's text summary crashed on a missing changed_lines before the receipt was written):
    # the two-file, three-function diff runs through the text report with its receipt.
    tests = _three_function_diff(repo)
    receipt = tmp_path / "receipt.json"
    code = command.run(None, PYTEST, changed=True, base="HEAD~1", tests=tests, receipt=str(receipt))
    out = capsys.readouterr().out
    assert code == 0, out
    assert out.startswith("srcly mutate --changed against HEAD~1: 3 functions, "), out
    saved = json.loads(receipt.read_text())
    assert set(_by_function(saved)) == {"clamp", "deco", "double"}
    assert all(f["changed_lines"] and f["base"] == "HEAD~1" for f in saved["functions"])
    assert sum(1 for f in saved["functions"] if "na" not in f) >= 2 and all("rows" in f for f in saved["functions"])


def test_the_receipt_is_written_before_the_report_and_survives_a_report_that_fails(repo, capsys, tmp_path, monkeypatch):
    tests = _three_function_diff(repo)
    seen = {}

    def broken(res, planned=False):
        seen["receipt_existed"] = receipt.exists()
        raise KeyError("changed_lines")

    monkeypatch.setattr(command, "_format_many", broken)
    receipt = tmp_path / "receipt.json"
    code = command.run(None, PYTEST, changed=True, base="HEAD~1", tests=tests, receipt=str(receipt))
    captured = capsys.readouterr()
    assert seen == {"receipt_existed": True}
    assert code == 1 and captured.out == ""
    assert "the run finished but its report failed (KeyError: 'changed_lines')" in captured.err
    assert f"the receipt is {receipt}" in captured.err
    saved = json.loads(receipt.read_text())
    assert set(_by_function(saved)) == {"clamp", "deco", "double"} and saved["counts"]
    assert list(tmp_path.glob(".receipt.json.*")) == []  # no temp file left behind


def test_a_report_that_fails_without_receipt_saves_one_and_names_it(repo, capsys, tmp_path, monkeypatch):
    tests = _three_function_diff(repo)
    monkeypatch.setattr(command, "_format_many", lambda res, planned=False: 1 / 0)
    monkeypatch.setattr(command.tempfile, "gettempdir", lambda: str(tmp_path))
    code = command.run(None, PYTEST, changed=True, base="HEAD~1", tests=tests)
    err = capsys.readouterr().err
    assert code == 1 and "ZeroDivisionError" in err
    (kept,) = tmp_path.glob("srcly-mutate-*.json")
    assert f"the receipt is {kept}" in err
    assert len(json.loads(kept.read_text())["functions"]) == 3


def test_every_receipt_and_report_names_the_srcly_commit(repo, capsys, tmp_path):
    tests = _three_function_diff(repo)
    receipt = tmp_path / "receipt.json"
    command.run(None, PYTEST, changed=True, base="HEAD~1", tests=tests, receipt=str(receipt))
    out = capsys.readouterr().out
    head = _srcly_head()
    saved = json.loads(receipt.read_text())
    assert saved["srcly_commit"] == head and isinstance(saved["srcly_dirty"], bool)
    assert [(f["srcly"], f["srcly_commit"]) for f in saved["functions"]] == [(saved["srcly"], head)] * 3
    assert out.splitlines()[1] == f"srcly {saved['srcly']} at {head[:12]}" + (
        " (uncommitted changes)" if saved["srcly_dirty"] else ""), out
    assert out.count(" at " + head[:12]) == 1  # once for the run, not again under each function
    # A run of one function records it too.
    code, res = _run(capsys, "mod.py:clamp", tests=["test_mod.py"])
    assert code == 0 and res["srcly_commit"] == head


def test_several_at_share_a_session_and_a_function_the_tests_skip_is_na(repo, capsys):
    tests = ["test_mod.py"]
    code = command.run(["mod.py:clamp", "mod.py:count_down", "mod.py:unused"], PYTEST, tests=tests, fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["runner"] == "warm pytest" and "changed" not in res, res
    fns = _by_function(res)
    for name in ("clamp", "count_down"):
        _, one = _run(capsys, f"mod.py:{name}", tests=tests)
        assert _cmp(fns[name]["rows"]) == _cmp(one["rows"]) and "na" not in fns[name]
    # No test calls unused: its control survives, so its mutants say nothing, as in a run of its own.
    assert "do not call unused" in fns["unused"]["na"] and fns["unused"]["rows"] == [fns["unused"]["control"]]
    command.run(["mod.py:clamp", "mod.py:unused"], PYTEST, tests=tests)
    out = capsys.readouterr().out
    assert out.startswith("srcly mutate several --at: 2 functions, 1 ran, 1 N/A") and "first line, so none fails when it throws; pass --tests with one that does: mod.py:unused" in out, out


def test_changed_refuses_mutants_you_write_and_lists_without_running(repo, capsys):
    with pytest.raises(SystemExit, match="--changed and several --at run srcly's own mutants"):
        command.run(None, PYTEST, changed=True, replaces=["mod.py:x < lo::x <= lo"])
    with pytest.raises(SystemExit, match="--max-functions goes with --changed"):
        command.run("mod.py:clamp", PYTEST, max_functions=1)
    _commit(repo, "base")
    (repo / "other.py").write_text(OTHER)
    (repo / "mod.py").write_text(MOD.replace("return x\n", "return x  # changed\n", 1))
    _commit(repo, "change")
    assert command.run(None, [], changed=True, base="HEAD~1", list_only=True, fmt="json", max_functions=1) == 0
    res = json.loads(capsys.readouterr().out)
    assert [f["symbol"].split("@")[0] for f in res["functions"]] == ["double"]  # 4 added lines beat clamp's 1
    assert [(x["file"], x["why"]) for x in res["changed"]["skipped"]] == [
        ("mod.py", "over --max-functions 1"), ("other.py", "over --max-functions 1")]
    assert res["functions"][0]["planned"][0]["kind"] == "control"


SIGN_JS = ("export function fire(flag) {\n  if (!flag) {\n    setTimeout(() => { throw new Error(\"late\"); }, 0);\n  }\n"
           "  return 1;\n}\n")
SIGN_TEST_JS = ('import { test, expect } from "vitest";\nimport { fire } from "./sign.js";\n'
                'test("fire", async () => {\n  expect(fire(true)).toBe(1);\n  await new Promise((r) => setTimeout(r, 20));\n});\n')


@needs_vitest
def test_warm_vitest_over_two_files_matches_cold(vrepo, capsys):
    # fire's negate mutant throws after its test passed: an unhandled error, which kills that mutant and must not
    # carry over to clamp's mutants in the next file. Each verdict must equal the cold run's.
    (vrepo / "sign.js").write_text(SIGN_JS)
    (vrepo / "sign.test.js").write_text(SIGN_TEST_JS)
    subprocess.run(["git", "add", "-A"], cwd=vrepo, check=True)
    at, tests, cmd = ["sign.js:fire", "mod.js:clamp"], ["sign.test.js", "mod.test.js"], ["node_modules/.bin/vitest", "run"]
    out = {}
    for cold in (False, True):
        assert command.run(at, cmd, tests=tests, cold=cold, fmt="json") == 0
        out[cold] = json.loads(capsys.readouterr().out)
    warm = out[False]
    assert warm["runner"] == "warm vitest" and out[True]["runner"] == "cold", warm["notes"]
    for w, c in zip(warm["functions"], out[True]["functions"]):
        assert _cmp(w["rows"]) == _cmp(c["rows"]), w["symbol"]
    rows = [r for f in warm["functions"] for r in f["rows"]]
    assert any(r["outcome"] == "killed" and "late" in r["why"] for r in rows)
    # A warm kill stands once the unmutated run after the mutants passes the baseline's tests; every other warm
    # verdict is a lead that a cold run confirms.
    assert {r["runner"] for r in rows if r["outcome"] == "killed"} == {"warm"}
    assert all(r["runner"] == "cold" and r["warm"] == "survived" for r in rows if r["outcome"] == "survived")
    assert warm["cold_baseline_s"] > 0 and "checks_s" in warm


@needs_vitest
def test_warm_vitest_refuses_a_pool_that_keeps_modules(vrepo, capsys):
    (vrepo / "vitest.config.js").write_text("export default { test: { isolate: false } };\n")
    subprocess.run(["git", "add", "-A"], cwd=vrepo, check=True)
    code = command.run("mod.js:clamp", ["node_modules/.bin/vitest", "run"], tests=["mod.test.js"], limit=1, fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["runner"] == "cold", res
    assert any("isolate is false" in n for n in res["notes"]), res["notes"]


GEN_CONFIG = """import { readFileSync } from "node:fs";
// A codegen plugin: a table built from table.js's KEY, as a route or i18n manifest plugin builds one.
const gen = {
  name: "gen",
  resolveId(id) { if (id === "virtual:tbl") return "\\0virtual:tbl"; },
  load(id) {
    if (id !== "\\0virtual:tbl") return;
    const key = /KEY = "([^"]*)"/.exec(readFileSync("table.js", "utf8"))[1];
    return `export default ${JSON.stringify({ [key]: 1 })};`;
  },HOOK
};
export default { plugins: [gen], test: {} };
"""
TABLE_JS = ('import tbl from "virtual:tbl";\nexport const KEY = "abc";\nexport function look(x) {\n  if (x < 0) return 0;\n'
            '  return tbl[KEY];\n}\n')
TABLE_TEST_JS = ('import { test, expect } from "vitest";\nimport { look } from "./table.js";\n'
                 'test("look", () => {\n  expect(look(1)).toBe(1);\n  expect(look(-1)).toBe(0);\n});\n')


@needs_vitest
def test_warm_vitest_rebuilds_what_a_plugin_builds_from_a_mutated_file(vrepo, capsys):
    # The plugin's table follows table.js's KEY: a mutant that empties the string makes a table with an empty key, so
    # look still finds it and the mutant survives cold. A warm worker that kept the first table killed it.
    (vrepo / "vitest.config.js").write_text(GEN_CONFIG.replace("HOOK", ""))
    (vrepo / "table.js").write_text(TABLE_JS)
    (vrepo / "table.test.js").write_text(TABLE_TEST_JS)
    subprocess.run(["git", "add", "-A"], cwd=vrepo, check=True)
    out = {}
    for cold in (False, True):
        assert command.run("table.js:look", ["node_modules/.bin/vitest", "run"], tests=["table.test.js"], cold=cold,
                           fmt="json") == 0
        out[cold] = json.loads(capsys.readouterr().out)
    assert out[False]["runner"] == "warm vitest", out[False]["notes"]
    assert _cmp(out[False]["rows"]) == _cmp(out[True]["rows"])
    assert any(r["kind"] == "string-literal" and r["outcome"] == "survived" for r in out[False]["rows"])
    # A plugin hook that runs once per server would keep what it built: srcly runs cold.
    (vrepo / "vitest.config.js").write_text(GEN_CONFIG.replace("HOOK", "\n  buildStart() {},"))
    subprocess.run(["git", "add", "-A"], cwd=vrepo, check=True)
    assert command.run("table.js:look", ["node_modules/.bin/vitest", "run"], tests=["table.test.js"], fmt="json") == 0
    res = json.loads(capsys.readouterr().out)
    assert res["runner"] == "cold" and any("the plugin gen has a hook that runs once" in n for n in res["notes"])


def test_warm_vitest_refuses_setups_where_warm_and_cold_can_differ():
    refuse = functools.partial(runners.WarmVitest._refuse, types.SimpleNamespace(targets=[]))
    for project, why in (({"poolIsolate": False}, "isolate is false"), ({"pool": "vmForks"}, "keeps modules"),
                         ({"pool": "a custom pool"}, "not forks or threads"), ({"single": True}, "one process"),
                         ({"once": ["vitest", "vite:css", "gen"]}, "the plugin gen"), ({"globalSetup": 1}, "globalSetup"),
                         ({"browser": True}, "browser")):
        with pytest.raises(runners.WarmError, match=why):
            refuse({"projects": [{"name": "", **project}]})
    refuse({"projects": [{"name": "", "pool": "forks", "isolate": True, "once": ["vitest", "alias", "vite:css"]}]})


def test_changed_keeps_python_warm_when_the_diff_also_changes_typescript(repo, capsys):
    _commit(repo, "base")
    (repo / "mod.py").write_text(MOD.replace("    if x > hi:\n        return hi\n", "    if x > hi:\n        return hi  # top\n"))
    (repo / "lib.ts").write_text("export function sign(x: number) {\n  if (x < 0) return -1;\n  return 1;\n}\n")
    _commit(repo, "change")
    code = command.run(None, PYTEST, changed=True, base="HEAD~1", tests=["test_mod.py"], fmt="json", whole_function=True)
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["runner"] == "warm pytest", res["notes"]
    fns = _by_function(res)
    _, one = _run(capsys, "mod.py:clamp", tests=["test_mod.py"])
    assert _cmp(fns["clamp"]["rows"]) == _cmp(one["rows"])
    assert "do not call sign" in fns["sign"]["na"] and fns["sign"]["control"]["runner"] == "cold"
    assert any("swaps Python code only" in n for n in res["notes"])
    (repo / "notes.md").write_text("# x\n")
    with pytest.raises(SystemExit, match="reads TypeScript, JavaScript and Python files only"):
        command.run(["mod.py:clamp", "notes.md:x"], PYTEST, tests=["test_mod.py"])


def test_at_a_line_finds_an_exported_typescript_function(vrepo, capsys):
    assert command.run("mod.js@1", [], list_only=True, fmt="json") == 0
    assert json.loads(capsys.readouterr().out)["symbol"] == "clamp@1"


@pytest.mark.parametrize("line", [
    "const f: (x: number) => number = (x) => x + 1;",   # brackets in the const's type
    'const t = {\n    "a,b": (x: number) => x + 1,\n  };',  # a comma in a quoted key
])
def test_at_a_line_reads_brackets_only_before_the_declaration(vrepo, capsys, line):
    (vrepo / "typed.ts").write_text(f"export function outer() {{\n  {line}\n  return 0;\n}}\n")
    at = 2 + line.count("\n", 0, line.find("=>"))
    assert command.run(f"typed.ts@{at}", [], list_only=True, fmt="json") == 0
    assert json.loads(capsys.readouterr().out)["symbol"].split("@")[0] in ("outer.f", "outer.t.a,b")


def test_test_runs_get_one_scan_worker_unless_set(tmp_path):
    # Each parallel test run that scans spawned cpu-1 workers; 5 jobs on a 11-core Mac swapped it (about 50 processes).
    assert runners._env(tmp_path, {})["SRCLY_MAX_ANALYSIS_WORKERS"] == "1"
    assert runners._env(tmp_path, {"SRCLY_MAX_ANALYSIS_WORKERS": "4"})["SRCLY_MAX_ANALYSIS_WORKERS"] == "4"


# --- --undo -------------------------------------------------------------------------------------

SHOP_OLD = '''\
"""Prices."""


def total(items):
    return sum(items)


def label(x):
    return f"{x}"


def ship(x):
    return x


def tax(x):
    return x
'''
SHOP_NEW = '''\
"""Prices."""

from math import floor


def total(items: list[int]) -> int:
    return sum(i for i in items if i > 0)


def label(x):
    return f"{x}".strip()


def fee(x):
    return floor(x / 2)


def ship(x):
    return x + fee(x)


def tax(x):
    return x  # none yet
'''
SHOP_TEST = '''\
import pytest

from shop import label, ship, total


def test_total():
    assert total([1, -1]) == 1


def test_ship():
    assert ship(10) == 15
'''


@pytest.fixture
def shop(repo):
    for name, text in {"shop.py": SHOP_OLD, "test_shop.py": "from shop import total\n\n\ndef test_total():\n    assert total([1]) == 1\n"}.items():
        (repo / name).write_text(text)
    _commit(repo, "old")
    (repo / "shop.py").write_text(SHOP_NEW)
    (repo / "test_shop.py").write_text(SHOP_TEST)
    return repo


def _undo(capsys, **kw) -> tuple[int, dict]:
    code = command.run(None, PYTEST, undo=True, fmt="json", **kw)
    return code, json.loads(capsys.readouterr().out)


def test_undo_groups_an_added_name_with_its_uses_and_skips_what_changes_nothing_at_run_time(shop):
    change, _ = undo.select(shop, shop, None, None)
    by = {e.at.old.strip().splitlines()[0]: e for e in change.edits}
    assert {k for k, e in by.items() if e.inert} == {"return x  # none yet"}
    unit = lambda start: {k for k, e in by.items() if e in change.unit([by[start]])}  # noqa: E731
    imp, fee, use = "from math import floor", "def fee(x):", "return x + fee(x)"
    assert unit(use) == {use}  # the call alone can go: fee stays, unused
    assert unit(fee) == {fee, use}
    assert unit(imp) == {imp, fee, use}


JOB = "def job(path):\n    return path\n"
JOB_CLASS = "@dataclass\nclass job:\n    path: str\n"


@pytest.mark.parametrize("old, new, removed, call_alone", [
    (JOB, JOB.replace("path):", "path, root):"), False, False),
    (JOB, JOB.replace("path):", "path, root=None):"), False, True),
    (JOB, JOB.replace("path):", "path, root):"), True, False),
    ("class job:\n    def __init__(self, path):\n        pass\n", "class job:\n    def __init__(self, path, root):\n        pass\n", False, False),
    (JOB_CLASS, JOB_CLASS + "    root: str\n", False, False),
    (JOB_CLASS, JOB_CLASS + "    root: str = ''\n", False, True),
])
def test_undo_keeps_a_changed_parameter_list_with_the_calls_that_pass_it(repo, old, new, removed, call_alone):
    # A route turns the TypeError of one half alone into a 500, which reads as a test that needs the edit.
    route = "\n\ndef route(path, root):\n    return job(path)\n"
    old, new = old + route, new + route.replace("job(path)", "job(path, root)")
    old, new = (new, old) if removed else (old, new)
    (repo / "api.py").write_text(old)
    _commit(repo, "old")
    (repo / "api.py").write_text(new)
    change, _ = undo.select(repo, repo, None, None)
    sig, call = change.edits
    assert change.unit([sig]) == {sig, call}
    assert change.unit([call]) == ({call} if call_alone else {sig, call})


@pytest.mark.parametrize("name, old, new, inert", [
    ("a.py", "def f(x):\n    return x\n", "def f(x: int) -> int:\n    \"\"\"Doc.\"\"\"\n    return (x)\n", True),
    ("a.py", "class A(B):\n    x: int = 0\n", "class A(B):\n    x: str = 0\n", False),  # a model reads its field types
    ("a.py", "def f(x):\n    if x:\n        g()\n    h()\n", "def f(x):\n    if x:\n        g()\n        h()\n", False),
    ("a.py", "CACHE_VERSION = 3\n", "CACHE_VERSION = 4\n", True),
    ("a.py", 'DATE_FORMAT = "%Y"\n', 'DATE_FORMAT = "%d"\n', False),
    ("a.py", "LIMIT = 3\n", "LIMIT = 4\n", False),
    ("a.py", "S = f'{x:.1f}'\n", "S = f'{x:.2f}'\n", False),
    ("a.ts", "class A { constructor(n: number) {} }\n", "class A { constructor(private n: number) {} }\n", False),  # sets this.n
    ("a.py", "Q = 'x'\n", "from typing import Any\nQ: Any = 'x'\n", True),
    ("a.py", "import a\n", "import a\nimport plugins\n", False),  # an unused import can be there for what it runs
    ("a.ts", "export const f = (x) => x;\n", "import type { T } from './t';\nexport interface P { a: T }\nexport const f = (x: T) => (x as T)\n", True),
    ("a.ts", "f(1);\n", "f(1)!;\n", True),
    ("a.ts", "f(a?.b);\n", "f(a.b);\n", False),
    ("a.py", "S = \"const a = 1; if (b) { c() }\"\n", "S = \"const a = 2; if (b) { c() }\"\n", False),  # a program, not a sentence
])
def test_undo_skips_an_edit_only_when_no_run_time_token_changes(name, old, new, inert):
    a, b = (edits.read(Path(name), t.encode()).tokens for t in (old, new))
    assert (a == b) is inert


def test_undo_reports_the_edit_no_test_needs_and_replays_it(shop, capsys):
    code, res = _undo(capsys)
    assert code == 0, res
    rows = {r["new"].strip().splitlines()[0]: r for r in res["edits"]}
    assert res["control"]["status"] == "protected"
    assert rows['return f"{x}".strip()']["status"] == "survived"
    assert rows["return x + fee(x)"]["status"] == "protected"
    assert res["counts"]["survived"] == 1 and res["counts"]["skipped"] == 1, res["counts"]
    assert (shop / "shop.py").read_text() == SHOP_NEW
    with open(shop / "test_shop.py", "a") as f:
        f.write("\n\ndef test_label():\n    assert label(' a ') == 'a'\n")
    uid = res["survivors"][0]["id"]
    assert command.run(None, [], replay=uid) == 0
    text = capsys.readouterr().out
    assert "1 protected" in text and "test_label fails without it" in text


def test_undo_says_once_that_the_tests_do_not_cover_the_change(shop, capsys):
    (shop / "test_shop.py").write_text("from shop import tax\n\n\ndef test_tax():\n    assert tax(1) == 1\n")
    code, res = _undo(capsys)
    assert code == command.NA_EXIT
    assert "do not cover this change" in res["na"] and res["counts"] == {}
    assert "survivors" not in res


def test_undo_runs_wider_tests_before_it_reports_and_counts_a_failing_test_by_name(shop, capsys):
    # test_wide checks label; test_shop alone would call its edit unneeded. test_old fails before any undo.
    (shop / "test_wide.py").write_text("from shop import label\n\n\ndef test_label():\n    assert label(' a ') == 'a'\n")
    _commit(shop, "wide")
    (shop / "test_shop.py").write_text(SHOP_TEST + "\n\ndef test_old():\n    assert label(1) == 2\n")
    code = command.run(None, PYTEST, undo=True, base="HEAD~1", fmt="json", tests=["test_shop.py"])
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["counts"]["survived"] == 0, res
    row = next(r for r in res["edits"] if "strip" in r["new"])
    assert (row["status"], row["test"]) == ("protected", "test_wide.py::test_label")
    # With no time for the wider tests, the survivor says which files did not run, and that a failing test proves nothing.
    assert command.run(None, PYTEST, undo=True, base="HEAD~1", tests=["test_shop.py"], budget=0) == 0
    text = capsys.readouterr().out
    assert "1 more related test file did not run" in text and "1 already failing" in text
    # A wider test that hangs only without the edit gets the time that is left, not its own limit: the budget ended
    # the run, the edit did not, so it is no timeout and the file counts as not run.
    (shop / "test_wide.py").write_text("import time\n\nfrom shop import label\n\n\ndef test_label():\n    if label(' a ') == ' a ':\n        time.sleep(120)\n")
    command.run(None, PYTEST, undo=True, base="HEAD~1", fmt="json", tests=["test_shop.py"], budget=8, timeout=60)
    res = json.loads(capsys.readouterr().out)
    row = next(r for r in res["edits"] if "strip" in r["new"])
    assert row["status"] == "survived" and res["not_run"] == ["test_wide.py"] and res["tests"] == ["test_shop.py"], res
    assert res["wider_s"] < 30, res["wider_s"]


def test_undo_links_a_name_only_to_the_files_that_import_it(repo):
    # Joined to an unrelated edit that a test needs, the untested helper read as protected without a run.
    old = {"util.py": "A = 1\n", "page.py": "def page(p):\n    return p.limit\n", "use.py": "import util\n\n\ndef go():\n    return 1\n"}
    new = {"util.py": "A = 1\n\n\ndef limit(x):\n    return x\n", "page.py": "def page(p):\n    return p.limit + 1\n",
           "use.py": "import util\n\n\ndef go():\n    return util.limit(1)\n"}
    for name, text in old.items():
        (repo / name).write_text(text)
    _commit(repo, "old")
    for name, text in new.items():
        (repo / name).write_text(text)
    change, _ = undo.select(repo, repo, None, None)
    by = {e.file.rel: e for e in change.edits}
    assert change.unit([by["util.py"]]) == {by["util.py"], by["use.py"]}


def test_undo_reaches_a_package_that_an_editable_install_takes_from_the_checkout(repo, capsys):
    core, app = "def fmt(x):\n    return str(x)\n", "from core.fmt import fmt\n\n\ndef page(x):\n    return fmt(x)\n"
    test = "from page import page\n\n\ndef test_page():\n    assert page(1) == '{}'\n"
    for path, text in {"packages/core/core/fmt.py": core, "page.py": app, "test_page.py": test.format("1"), ".gitignore": ".venv\n",
                       ".venv/pyvenv.cfg": "", ".venv/lib/python3.14/site-packages/_core.pth": f"{repo}/packages/core\n"}.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    _commit(repo, "old")
    (repo / "packages/core/core/fmt.py").write_text(core.replace("str(x)", "str(x) + '!'"))
    (repo / "page.py").write_text(app.replace("return fmt(x)", "return fmt(x) + '?'"))
    (repo / "test_page.py").write_text(test.format("1!?"))
    code, res = _undo(capsys)
    assert code == 0 and [r["status"] for r in res["edits"]] == ["protected", "protected"], res


def test_undo_does_not_count_a_missing_renamed_module_as_a_test_that_needs_the_edit(repo, capsys):
    (repo / "labels").mkdir()
    (repo / "labels/__init__.py").write_text("def a(x):\n    return x\n")
    go = "def go(x):\n    from labels import a\n    return a(x)\n\n\ndef up(x):\n    return x\n"
    (repo / "go.py").write_text(go)
    _commit(repo, "old")
    (repo / "labels").rename(repo / "words")
    (repo / "go.py").write_text(go.replace("labels", "words").replace("return x\n", "return x + 1\n"))
    (repo / "test_go.py").write_text("from go import go, up\n\n\ndef test_go():\n    assert go(1) == 1\n\n\ndef test_up():\n    assert up(1) == 2\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    code, res = _undo(capsys)
    assert code == 0 and [r["status"] for r in res["edits"]] == ["load", "protected"], res


def test_undo_runs_the_wider_tests_that_name_the_edited_code_first(shop):
    texts = {"test_a.py": "import shop\n", "test_b.py": "from shop import tax\n", "test_c.py": "from shop import label\n"}
    for name, text in texts.items():
        (shop / name).write_text(text)
    change, _ = undo.select(shop, shop, None, None)
    strip = [e for e in change.edits if e.at and "strip" in e.at.old]
    assert undo.nearest(shop, list(texts), strip) == ["test_c.py", "test_a.py", "test_b.py"]


def test_undo_stops_when_the_failure_count_and_the_names_disagree(tmp_path):
    r = types.SimpleNamespace(kind="pytest", last_output="F\n2 failed, 1 passed in 0.1s\n", plugin=["-p"], evidence=[],
                              failed_file=tmp_path / "failed.txt", failed=[])
    r.failed_file.write_text("t.py::test_a\n")
    with pytest.raises(SystemExit, match="counted 2 failing tests and named 1"):
        undo.read_failures(r, "killed", "")


@needs_vitest
@pytest.mark.parametrize("exports, built, file", [
    ('{".": "./dist/index.js"}', "core/dist/index.js", "dist/index.js"), ('{".": "./dist/*.js"}', "core/dist/*.js", "dist/index.js"),
    ('{"./*": "./dist/*.js"}', "core/dist/*.js", "dist/deep/index.js")])  # as in Node, the * of an export spans folders
def test_undo_is_not_certain_about_a_package_that_others_load_from_its_build(vrepo, capsys, exports, built, file):
    # The undo changes the source only: the build that the app loads still holds the edit, so its test passes either way.
    fmt = "export const fmt = (x) => String(x);\n"
    test = 'import {{ fmt }} from "{}";\nimport {{ expect, test }} from "vitest";\ntest("t", () => expect(fmt(1)).toBe("{}"));\n'
    src, own, app = vrepo / "core/src/index.ts", vrepo / "core/src/index.test.ts", vrepo / "app/page.test.ts"
    for p in (src, app, vrepo / "core" / file):
        p.parent.mkdir(parents=True, exist_ok=True)
    (vrepo / ".gitignore").write_text("node_modules\ndist\n")
    (vrepo / "core/package.json").write_text('{"name": "core", "type": "module", "exports": %s}' % exports)
    (vrepo / "node_modules/core").symlink_to("../core")
    src.write_text(fmt)
    own.write_text(test.format("./index", 1))
    app.write_text(test.format(f"../core/{file}" if "*" in exports else "core", 1))
    _commit(vrepo, "old")
    new = fmt.replace("String(x)", 'String(x) + "!"')
    (vrepo / "core" / file).write_text(new)
    src.write_text(new)
    app.write_text(app.read_text().replace('"1"', '"1!"'))
    vitest, unsure = ["node_modules/.bin/vitest", "run"], f"tests of other packages load the last build, {built}, "

    # Only the app's test runs: it passes with all of the change undone, which proves nothing.
    assert command.run(None, vitest, undo=True, tests=["app/page.test.ts"], fmt="json") == command.NA_EXIT
    res = json.loads(capsys.readouterr().out)
    assert "cannot tell" in res["na"] and unsure in res["na"] and "do not cover" not in res["na"], res

    # Beside an edit that the package's own test needs, the untested one is a survivor, marked in the text and the receipt.
    own.write_text(test.format("./index", "1!"))
    src.write_text("export const pad = (x) => x + 1;\n" + new)
    assert command.run(None, vitest, undo=True, tests=["core/src/index.test.ts"], budget=0, receipt=str(vrepo / "node_modules/r.json")) == 0
    text = capsys.readouterr().out
    assert f"? not certain: {unsure}" in text and "1 not needed by these tests (1 not certain)" in text, text
    res = json.loads((vrepo / "node_modules/r.json").read_text())
    assert [r["status"] for r in res["edits"]] == ["survived", "protected"] and unsure in res["edits"][0]["why"], res
    assert unsure in res["survivors"][0]["not_certain"]
    assert command.run(None, [], replay=res["survivors"][0]["id"], tests=["app/page.test.ts"], fmt="json") == 0
    assert unsure in json.loads(capsys.readouterr().out)["survivors"][0]["not_certain"]


@needs_vitest
def test_undo_counts_only_a_build_that_a_test_loads_and_a_failure_that_saw_the_whole_undo(vrepo, capsys):
    test = 'import {{ {0} }} from "{1}";\nimport {{ expect, test }} from "vitest";\ntest("t", () => expect({2}).toBe("{3}"));\n'
    files = {".gitignore": "node_modules\ndist\n", "core/src/index.ts": "export const fmt = (x) => String(x);\n",
             # core's entry is its source: the bundle in `files` is published, and no test loads it.
             "core/package.json": '{"name": "core", "type": "module", "exports": "./src/index.ts", "files": ["dist/*.js"]}',
             "core/dist/index.js": "export const fmt = (x) => String(x);\n",
             # ui's entry is its build, which holds a copy of core.
             "ui/package.json": '{"name": "ui", "type": "module", "exports": "./dist/index.js", "dependencies": {"core": "workspace:*"}}',
             "ui/src/index.ts": 'export { fmt as show } from "core";\n', "ui/dist/index.js": "export const show = (x) => String(x);\n",
             "app/page.ts": 'import { show } from "ui";\nexport const page = (x) => show(x);\n',
             "app/kind.test.ts": test.format("fmt", "core", "typeof fmt(1)", "string"), "app/page.test.ts": test.format("page", "./page", "page(1)", "1")}
    for name, text in files.items():
        (vrepo / name).parent.mkdir(parents=True, exist_ok=True)
        (vrepo / name).write_text(text)
    (vrepo / "node_modules/core").symlink_to("../core")
    _commit(vrepo, "old")
    vitest = ["node_modules/.bin/vitest", "run"]

    def undo(*tests) -> tuple[int, dict]:
        code = command.run(None, vitest, undo=True, tests=list(tests), fmt="json")
        return code, json.loads(capsys.readouterr().out)

    # The test loads core's source and passes without the edit: a certain answer, whatever `files` lists.
    (vrepo / "core/src/index.ts").write_text('export const fmt = (x) => String(x) + "!";\n')
    code, res = undo("app/kind.test.ts")
    assert code == command.NA_EXIT and "do not cover this change" in res["na"], res

    # With ui linked, the app's test loads ui's build, which still holds the edit of core: not certain, and the build is named.
    (vrepo / "node_modules/ui").symlink_to("../ui")
    (vrepo / "ui/dist/index.js").write_text('export const show = (x) => String(x) + "!";\n')
    (vrepo / "app/page.test.ts").write_text(test.format("page", "./page", "page(1)", "1!"))
    code, res = undo("app/page.test.ts")
    assert code == command.NA_EXIT and "cannot tell" in res["na"] and "the last build, ui/dist/index.js" in res["na"], res
    _commit(vrepo, "bang")

    # A rename across ui and the app changes no behavior. With it undone the app's old call meets ui's new build and
    # fails: that test saw half of the undo, so it protects nothing, and the run has no answer.
    (vrepo / "ui/src/index.ts").write_text('export { fmt as shown } from "core";\n')
    (vrepo / "ui/dist/index.js").write_text('export const shown = (x) => String(x) + "!";\n')
    (vrepo / "app/page.ts").write_text('import { shown } from "ui";\nexport const page = (x) => shown(x);\n')
    code, res = undo("app/page.test.ts")
    assert code == command.NA_EXIT and "cannot tell" in res["na"] and "ui/dist/index.js" in res["na"], res
    assert "protected" not in {r.get("status") for r in res["edits"]} and "control" not in res
