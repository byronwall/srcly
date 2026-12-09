"""srcly mutate: the operators on annotated fixtures, and whole runs on a small Python repo."""

import collections
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.services.mutate import command, mutants, runners

FIXTURES = Path(__file__).parent / "mutate_fixtures"  # outside fixtures/: the snapshot tests scan that


def _planned(file: str, symbol: str):
    plan = mutants.plan(FIXTURES / file, symbol)
    return plan, [(m.kind, m.line, m.old, m.new) for m in plan.mutants]


def test_typescript_operators_in_run_order():
    plan, got = _planned("ops.ts", "pick@2")
    assert got == [
        ("control", 3, "", 'throw new Error("srcly mutate control");\n  '),
        ("off-by-one", 3, "<", "<="),
        ("off-by-one", 4, ">=", ">"),
        ("off-by-one", 9, ">", ">="),
        ("drop-guard", 3, "a < 0", "false"),  # an if with no else whose body returns
        ("swap-logic", 4, "&&", "||"),
        ("swap-logic", 10, "||", "&&"),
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
        ("off-by-one", 4, "<", "<="),
        ("off-by-one", 6, ">=", ">"),
        ("off-by-one", 10, ">", ">="),
        ("drop-guard", 4, "a < 0", "False"),
        ("swap-logic", 6, "and", "or"),
        ("swap-logic", 20, "or", "and"),
        ("negate", 4, "a < 0", "not (a < 0)"),
        ("negate", 6, "a >= b and flag", "not (a >= b and flag)"),
        ("negate", 10, "b > a", "not (b > a)"),
    ]
    assert plan.skipped == {"for": 1}
    assert plan.nested_functions == 1


def test_expression_body_control_and_symbol_forms():
    _, got = _planned("ops.ts", "shout")
    assert got[0] == ("control", 17, "(s.length > 3 ? s.toUpperCase() : s)", '(() => { throw new Error("srcly mutate control"); })()')
    assert [g[0] for g in got[1:]] == ["off-by-one", "negate"]
    assert _planned("ops.ts", "Box.pick")[0].lines == (20, 22)
    with pytest.raises(mutants.SymbolError, match="2 functions match.*pick@2.*Box.pick@20"):
        mutants.plan(FIXTURES / "ops.ts", "pick")
    with pytest.raises(mutants.SymbolError, match="no function named missing"):
        mutants.plan(FIXTURES / "ops.ts", "missing")


def test_every_mutant_still_parses():
    from app.services.mutate.mutants import _parse

    for file, symbol in (("ops.ts", "pick@2"), ("ops.ts", "shout"), ("ops.py", "pick")):
        src = (FIXTURES / file).read_bytes()
        for m in mutants.plan(FIXTURES / file, symbol).mutants:
            assert not _parse(FIXTURES / file, m.apply(src), mutants.language(FIXTURES / file)).has_error, (file, m)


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
    assert res["counts"] == {"killed": 4, "survived": 2, "timeout": 0, "not-a-kill": 0}
    assert (repo / "mod.py").read_text() == MOD


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_endless_loop_times_out_and_the_run_goes_on(repo, capsys, cold):
    code, res = _run(capsys, "mod.py:count_down", cold=cold, timeout=1.0)
    assert code == 0, res
    rows = {(r["kind"], r["old"]): r["outcome"] for r in res["rows"]}
    assert rows[("negate", "x > 0")] == "timeout"  # count_down(0) never ends
    assert rows[("off-by-one", ">")] == "killed"  # the run after the timeout still works
    assert res["counts"]["timeout"] == 1


def test_na_when_the_tests_do_not_run_the_function(repo, capsys):
    code, res = _run(capsys, "mod.py:unused", cold=True)
    assert code == command.NA_EXIT
    assert "control mutant survived" in res["na"]
    assert res["counts"] == {"killed": 0, "survived": 0, "timeout": 0, "not-a-kill": 0}
    assert [r["kind"] for r in res["rows"]] == ["control"]


def test_na_when_no_test_is_listed_or_the_baseline_fails(repo, capsys):
    (repo / "other.py").write_text("def f(x):\n    if x:\n        return 1\n    return 0\n")
    code, res = _run(capsys, "other.py:f", cold=True)
    assert code == command.NA_EXIT and "no test file imports other.py" in res["na"]
    (repo / "test_mod.py").write_text(TEST + "\n\ndef test_broken():\n    assert False\n")
    code, res = _run(capsys, "mod.py:clamp", cold=True)
    assert code == command.NA_EXIT and "the tests fail before any mutant" in res["na"]
    assert "rows" not in res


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
PICKS, UNREAD = "the command picks tests itself", "srcly runs Vitest, pytest or node --test"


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
])
def test_runner_options_are_not_a_pick(cmd, kind):
    from app.services.mutate.runners import picks_tests, runner_of

    assert runner_of(cmd)[0] == kind
    assert picks_tests(cmd) == []


SLOW = '''\
import inspect, os, time
import mod


def test_slow():
    if "srcly mutate control" in inspect.getsource(mod):
        with open(os.environ["MARK"], "w") as f:
            f.write(str(os.getpid()))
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
    assert "changed the checkout's git status (1 files: stray.txt)" in msg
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

    # Without the setting, pnpm installs through the link, and the guard stops the run with the damage named.
    monkeypatch.setattr(runners, "NO_INSTALL", {})
    with pytest.raises(SystemExit, match=r"left 1 links in the checkout pointing into srcly's removed copy: pkgs/a/node_modules/b.*pnpm install --offline"):
        run()
    assert os.readlink(link) != state[0]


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
    assert collections.Counter(r["outcome"] for r in res["rows"] if r["kind"] != "control") == {"killed": 4, "survived": 2}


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
    # #733: the test command's leading `env` words follow the same rule; the words after them stay as they are.
    venv = str(top / "pkg" / ".venv")
    cmd = ["env", f"UV_PROJECT_ENVIRONMENT={venv}", "X=1", "uv", "run", f"--project={venv}", "pytest"]
    assert runners.copy_cmd(top, copy, cmd) == ["env", f"UV_PROJECT_ENVIRONMENT={copy / 'pkg' / '.venv'}", "X=1", *cmd[3:]]
    assert runners.copy_cmd(top, copy, cmd[3:]) == cmd[3:]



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
    # Project code that a package in the venv imports is still project code: the parent refuses it.
    (site / "srcly_dep.py").write_text("import mod  # noqa: F401\nHI = 10\n")
    code = command.run("mod.py:clamp", ["uv", "run", "pytest", "-q", "-p", "no:cacheprovider"],
                       tests=["test_mod.py", "test_dep.py"], fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["runner"] == "cold", res
    assert any("imported code from the project: mod" in n for n in res["notes"]), res["notes"]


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
    assert res["counts"] == {"killed": 4, "survived": 2, "timeout": 0, "not-a-kill": 0}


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
    assert res["counts"] == {"killed": 4, "survived": 2, "timeout": 0, "not-a-kill": 0}


HELPER = '''import inspect
import os
import subprocess
import sys
import time

import mod


def test_slow():
    if "srcly mutate control" in inspect.getsource(mod):
        helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
        with open(os.environ["MARK"], "w") as f:
            f.write(str(helper.pid))
        time.sleep(60)
    assert mod.clamp(5, 0, 10) == 5
'''


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_a_helper_that_leaves_the_process_group_dies_on_a_timeout(repo, tmp_path, capsys, monkeypatch, cold):
    # #719: a test's helper in its own session outlived the timeout that killed the test's process group.
    (repo / "test_mod.py").write_text(HELPER)
    mark = tmp_path / "pid"
    monkeypatch.setenv("MARK", str(mark))
    code, res = _run(capsys, "mod.py:clamp", cold=cold, timeout=3.0)
    assert code == command.NA_EXIT and res["rows"][0]["outcome"] == "timeout", res
    pid = int(mark.read_text())
    for _ in range(50):  # a killed orphan is reaped by init shortly after
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        os.kill(pid, signal.SIGKILL)
        pytest.fail("the test's helper outlived the timeout")
