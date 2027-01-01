"""srcly mutate's run half: which verdicts count, on small pytest projects."""

import json
import os
import shutil
import subprocess
import sys
import types

import pytest

from app.services.mutate import command, lifecycle, runners

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]

SHOP = '''\
def discount(total):
    if total >= 100:
        return total * 0.9
    return total
'''

TEST_SHOP = '''\
import pytest
from shop import discount


def test_bulk_discount():
    assert discount(200) == 180
'''


@pytest.fixture(autouse=True)
def _mutant_records(tmp_path, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Writes the files of a Git repo, makes it the current folder and returns its root."""
    root = tmp_path / "shop"
    root.mkdir()
    monkeypatch.chdir(root)

    def make(**files: str):
        for name, text in files.items():
            (root / f"{name}.py").write_text(text)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        return root

    return make


@pytest.fixture
def mutate(capsys):
    def run(at: str, **kw) -> dict:
        command.run(at, PYTEST, fmt="json", **kw)
        return json.loads(capsys.readouterr().out)

    return run


# --- expected failures -----------------------------------------------------------------------------


@pytest.mark.parametrize("mark, body, summary", [
    ("strict=False", "assert discount(5) == 0", "1 xfailed"),
    ("strict=False", "assert discount(5) == 5", "1 xpassed"),
    ("strict=True", "assert discount(5) == 0", "1 xfailed"),
    ("run=False", "assert discount(5) == 0", "1 xfailed"),  # the setup reports it: the body never runs
], ids=["xfail", "xpass", "strict-xfail", "xfail-not-run"])
def test_expected_failures_keep_the_session_warm(project, mutate, mark, body, summary):
    project(shop=SHOP, test_shop=f"{TEST_SHOP}\n\n@pytest.mark.xfail({mark})\ndef test_small_order():\n    {body}\n")
    args = {"tests": ["test_shop.py"], "jobs": 1, "limit": 1}
    cold, warm = mutate("shop.py:discount", cold=True, **args), mutate("shop.py:discount", **args)
    assert f"1 passed, {summary}" in cold["baseline"]
    assert warm["runner"] == "warm pytest" and warm["baseline"] == "2 passed", warm["notes"]
    assert cold["counts"] == warm["counts"]


def test_an_expected_failure_in_a_fixture_keeps_the_session_warm(project, mutate):
    project(shop=SHOP, test_shop=TEST_SHOP + '''

@pytest.fixture
def coupon():
    raise LookupError("no coupons yet")


@pytest.mark.xfail
def test_coupon(coupon):
    assert discount(5) == 0
''')
    assert mutate("shop.py:discount", tests=["test_shop.py"], jobs=1, limit=1)["runner"] == "warm pytest"


def test_a_strict_unexpected_pass_fails_the_baseline_warm_and_cold(project, mutate):
    project(shop=SHOP, test_shop="import pytest\nfrom shop import discount\n\n\n@pytest.mark.xfail(strict=True)\ndef test_small_order():\n"
                                 "    assert discount(5) == 5\n")
    for cold in (True, False):
        res = mutate("shop.py:discount", tests=["test_shop.py"], jobs=1, cold=cold)
        assert "[XPASS(strict)]" in res["na"]


@pytest.mark.parametrize("out, passed", [
    ("3 passed in 0.01s\n", 3),
    ("===== 1 failed, 2 passed, 1 xfailed, 3 xpassed, 1 warning in 0.05s =====\n", 6),
    ("\x1b[32m\x1b[1m2 passed\x1b[0m, \x1b[33m1 xfailed\x1b[0m\x1b[32m in 0.02s\x1b[0m\n", 3),
    ("2 passed, 1 skipped in 61.20s (0:01:01)\nreport written to out.html\n", 2),  # a plugin prints after the summary
    ("shipped 9 passed along\n2 passed in 0.01s\n", 2),
    ("1 passed, 4 subtests passed in 0.01s\n", 1),
    ("Results (0.05s):\n       3 passed\n", 3),  # pytest-sugar
    ("", 0),
])
def test_the_cold_count_reads_pytests_summary(out, passed):
    assert runners.pytest_outcome(0, out)[2] == passed


# --- crashes ---------------------------------------------------------------------------------------

# `pick` guards `read`, which takes the process down on a negative index: drop-guard reaches it.
SHELF = '''\
import os

LOADED_IN = os.getpid()
FLAG = os.environ.get("SHELF_FLAG", "")


def read(shelf, n):
    if n < 0:
        {crash}
    return shelf[n]


def pick(shelf, n):
    if n < 0:
        return None
    return read(shelf, n)
'''
TEST_SHELF = '''\
from shelf import pick


def test_pick():
    assert pick(["a", "b"], 1) == "b"


def test_pick_nothing():
    assert pick(["a", "b"], -1) is None
'''


def _guard(res: dict) -> dict:
    return next(r for r in res["rows"] if r["kind"] == "drop-guard")


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_a_crash_only_the_mutant_causes_is_its_own_outcome(project, mutate, cold):
    project(shelf=SHELF.format(crash="os.abort()"), test_shelf=TEST_SHELF)
    res = mutate("shelf.py:pick", tests=["test_shelf.py"], cold=cold)
    r = _guard(res)
    assert r["outcome"] == "crashed" and "died from SIGABRT in test_shelf.py::test_pick_nothing" in r["why"]
    assert r["crash"]["cause"] == "mutant" and r["crash"]["signal"] == "SIGABRT" and "again" not in r["crash"]
    assert "Fatal Python error" in r["crash"]["output"][0] and any("shelf.py" in line for line in r["crash"]["output"])
    assert res["counts"]["crashed"] >= 1 and r.get("warm") == (None if cold else "crashed")
    assert cold or r["warm_crash"]["test"] == "test_shelf.py::test_pick_nothing"
    report = command._format(res)
    assert " crashed, " in report and "crashed (SIGABRT), each time with the mutant and never without it" in report
    assert "  | " in report


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_code_that_ends_the_process_with_exit_0_does_not_pass(project, mutate, cold):
    project(shelf=SHELF.format(crash="os._exit(0)"), test_shelf=TEST_SHELF)
    r = _guard(mutate("shelf.py:pick", tests=["test_shelf.py"], cold=cold))
    assert r["outcome"] == "crashed" and "ended with no result (exit 0)" in r["why"]
    assert r["crash"]["cause"] == "mutant" and r["crash"]["signal"] is None


def test_a_crash_only_the_forked_child_has_leaves_the_cold_verdict(project, mutate):
    project(shelf=SHELF.format(crash='return "?" if os.getpid() == LOADED_IN else os.abort()'), test_shelf=TEST_SHELF)
    res = mutate("shelf.py:pick", tests=["test_shelf.py"])
    r = _guard(res)
    assert r["warm"] == "crashed" and r["warm_crash"]["signal"] == "SIGABRT"
    assert r["outcome"] == "killed" and r["failed"] == ["test_shelf.py::test_pick_nothing"] and "crash" not in r
    assert res["counts"]["crashed"] == 0 and any("warm crashed, cold killed" in n for n in res["notes"])


@pytest.mark.parametrize("crash, test, cause", [
    # the first run with the mutant leaves the flag: the second finishes
    ("if os.path.exists(FLAG): return None\n        open(FLAG, 'w').close(); os.abort()", "", "unsteady"),
    # from that run on, the tests crash with nothing changed
    ("open(FLAG, 'w').close(); os.abort()",
     "\n\ndef test_flag():\n    import os, shelf\n    if os.path.exists(shelf.FLAG):\n        os.abort()\n", "unmutated"),
])
def test_a_crash_that_is_not_the_mutants_alone_says_so(project, mutate, monkeypatch, tmp_path, crash, test, cause):
    monkeypatch.setenv("SHELF_FLAG", str(tmp_path / "flag"))
    project(shelf=SHELF.format(crash=crash), test_shelf=TEST_SHELF + test)
    r = _guard(mutate("shelf.py:pick", tests=["test_shelf.py"], cold=True, limit=1))
    assert (r["outcome"], r["crash"]["cause"]) == ("crashed", cause)
    assert ("again" in r["crash"]) == (cause == "unsteady")


def test_a_test_that_failed_before_the_crash_still_kills(project, mutate):
    project(shelf=SHELF.format(crash="os.abort()"),
            test_shelf="import shelf\n\n\ndef test_guard():\n    shelf.read, real = (lambda s, n: '?'), shelf.read\n"
                       "    try:\n        assert shelf.pick([], -1) is None\n    finally:\n        shelf.read = real\n\n\n"
                       "def test_nothing():\n    assert shelf.pick(['a'], -1) is None\n")
    r = _guard(mutate("shelf.py:pick", tests=["test_shelf.py"], cold=True))
    assert r["outcome"] == "killed" and r["failed"] == ["test_shelf.py::test_guard"]


def test_a_signal_is_read_from_an_exit_code_and_through_a_wrapper():
    assert [runners.signal_of(c) for c in (-11, 139, 134, 0, 1, 5, 255)] == ["SIGSEGV", "SIGSEGV", "SIGABRT"] + [None] * 4


@pytest.mark.parametrize("report, out, outcome", [
    (None, "", "crashed"),
    ({"numTotalTests": 2, "numPassedTests": 2, "unhandledErrors": 1, "unhandledError": "Worker exited unexpectedly"}, "", "crashed"),
    ({"numTotalTests": 2, "numPassedTests": 2}, "Error: [vitest-pool]: Worker forks emitted error.\n", "crashed"),
    ({"numTotalTests": 2, "numPassedTests": 2, "unhandledErrors": 1, "unhandledError": "late"}, "", "killed"),
])
def test_a_vitest_worker_that_dies_is_a_crash(report, out, outcome):
    assert runners.vitest_outcome(report, 1, out)[0] == outcome


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_a_node_test_file_whose_process_aborts_is_a_crash(project, tmp_path):
    root = project()
    (root / "a.test.js").write_text("const t = require('node:test');\nt('boom', () => { process.abort(); });\n")
    c = runners.Cold(root, ["node", "--test"], ["a.test.js"], tmp_path, dict(os.environ))
    try:
        assert c.run(30)[0] == "crashed" and c.crash["output"]
    finally:
        c.close()


# --- a kill holds up alone ---------------------------------------------------------------------------

# With `if not (keep)`, test_add leaves an item behind that only test_count, after it, trips over.
CART = '''\
CART = []


def add(item, keep=False):
    if keep:
        CART.append(item)
    return item
'''
TEST_CART = '''\
from cart import CART, add


def test_add():
    assert add("tea") == "tea"


def test_count():
    add("milk")
    assert len(CART) <= 1
'''
TEST_KEEP = '''

def test_keep():
    add("jam", keep=True)
    assert "jam" in CART
'''


def _negate(res: dict) -> dict:
    return next(r for r in res["rows"] if r["kind"] == "negate")


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_a_test_that_fails_only_after_another_does_not_kill(project, mutate, cold):
    project(cart=CART, test_cart=TEST_CART)
    r = _negate(mutate("cart.py:add", tests=["test_cart.py"], cold=cold))
    assert r["outcome"] == "not-a-kill" and r["passed_over"] == ["test_cart.py::test_count"] and r["failed"] == []
    assert r["why"] == ("test_cart.py::test_count failed with the mutant, but only after other tests ran: alone with the "
                        "mutant it does not fail")
    assert "strength" not in r


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_the_next_failing_test_carries_the_kill(project, mutate, cold):
    project(cart=CART, test_cart=TEST_CART + TEST_KEEP)
    res = mutate("cart.py:add", tests=["test_cart.py"], cold=cold)
    r = _negate(res)
    assert (r["outcome"], r["failed"], r["alone"]) == ("killed", ["test_cart.py::test_keep"], "fails")
    assert r["passed_over"] == ["test_cart.py::test_count"] and "test_keep" in r["why"]
    assert r["strength"] == "strong" and r["evidence"][0]["test"] == "test_cart.py::test_keep"
    assert cold or (r["runner"] == "warm" and any("1 kill counted on a later failing test" in n for n in res["notes"]))
    assert res["control"]["alone"] == "fails"


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_a_test_that_needs_the_ones_before_it_still_kills(project, mutate, cold):
    project(cart=CART, test_cart='''\
from cart import CART, add


def test_fill():
    assert add("tea", keep=True) == "tea"


def test_filled():
    add("milk")
    assert CART == ["tea"]
''')
    r = _negate(mutate("cart.py:add", tests=["test_cart.py"], cold=cold))
    assert (r["outcome"], r["failed"], r["alone"]) == ("killed", ["test_cart.py::test_filled"], "needs others")


@pytest.mark.skipif(shutil.which("bun") is None, reason="needs bun")
def test_bun_reruns_the_failing_file_alone(project, capsys):
    root = project()
    (root / "cart.ts").write_text("export const CART: string[] = [];\nexport function add(item: string, keep = false) {\n"
                                  "  if (keep) CART.push(item);\n  return item;\n}\n")
    head = 'import { expect, test } from "bun:test";\nimport { CART, add } from "./cart";\n'
    (root / "a.test.ts").write_text(head + 'test("adds", () => { expect(add("tea")).toBe("tea"); });\n')
    (root / "b.test.ts").write_text(head + 'test("counts", () => { add("milk"); expect(CART.length).toBeLessThan(2); });\n')
    command.run("cart.ts:add", ["bun", "test"], fmt="json", tests=["a.test.ts", "b.test.ts"])
    r = _negate(json.loads(capsys.readouterr().out))
    assert r["outcome"] == "not-a-kill" and r["passed_over"] == ["b.test.ts > counts"]


# --- tests that fail, hang or crash with nothing changed -----------------------------------------------

TEST_SMALL = "\n\ndef test_small_order():\n    {body}\n"


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
@pytest.mark.parametrize("body, why", [
    ("assert discount(5) == 4", "fails (assert 5 == 4)"),
    ("discount(5); import time; time.sleep(60)", "runs past 2 s"),
    ("discount(5); import os; os.abort()", "crashes (SIGABRT)"),
], ids=["fails", "hangs", "crashes"])
def test_a_test_that_is_broken_with_nothing_changed_is_left_out_by_name(project, mutate, body, why, cold):
    project(shop=SHOP, test_shop=TEST_SHOP + TEST_SMALL.format(body=body))
    res = mutate("shop.py:discount", tests=["test_shop.py"], cold=cold, timeout=2)
    assert res["left_out"] == [{"test": "test_shop.py::test_small_order", "why": why, "runs": "none"}]
    assert any(n.startswith("left out 1 test, no use as a judge of mutants") and "test_small_order" in n for n in res["notes"])
    assert res["runner"] == ("cold" if cold else "warm pytest"), res["notes"]
    # Only test_bulk_discount is left: `return total` → `return None` survives, and the broken test catches nothing.
    last = [r for r in res["rows"] if r["kind"] == "return-value"][-1]
    assert last["outcome"] == "survived" and res["counts"]["timeout"] == 0 and res["counts"]["killed"] >= 2
    assert not any("test_small_order" in t for r in res["rows"] for t in r["failed"])


def test_a_test_that_hangs_only_when_forked_stays_in_the_cold_runs(project, mutate):
    project(shop=SHOP, test_shop=TEST_SHOP + "\n\nimport os, time\nHERE = os.getpid()\n" + TEST_SMALL.format(
        body="time.sleep(0 if os.getpid() == HERE else 60)\n    assert discount(5) == 5"))
    res = mutate("shop.py:discount", tests=["test_shop.py"], timeout=3)
    assert res["left_out"] == [{"test": "test_shop.py::test_small_order", "why": "runs past 3 s", "runs": "cold only"}]
    assert res["runner"] == "warm pytest" and any("only the cold runs have 1 test" in n for n in res["notes"])
    last = [r for r in res["rows"] if r["kind"] == "return-value"][-1]
    assert (last["outcome"], last["runner"], last["failed"]) == ("killed", "cold", ["test_shop.py::test_small_order"])


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_na_only_when_no_test_is_left(project, mutate, cold):
    project(shop=SHOP, test_shop="from shop import discount\n" + TEST_SMALL.format(body="assert discount(5) == 4"))
    res = mutate("shop.py:discount", tests=["test_shop.py"], cold=cold)
    assert "no test is left to judge a mutant" in res["na"] and "test_small_order fails (assert 5 == 4)" in res["na"]
    assert "rows" not in res


# --- the disk ------------------------------------------------------------------------------------------

# Each test run logs its temp folder, fills it, and binds a socket in it, as multiprocessing does.
TEST_TEMP = '''\
import json, os, socket, tempfile
from shelf import pick


def test_temp(tmp_path):
    (tmp_path / "file").write_text("x")
    locked = tempfile.mkdtemp()
    with socket.socket(socket.AF_UNIX) as s:
        s.bind(os.path.join(locked, "listener-abcdefgh"))
    os.chmod(locked, 0o500)
    here = tempfile.gettempdir()
    with open(os.environ["SHELF_FLAG"], "a") as f:
        f.write(json.dumps([here, str(tmp_path), sorted(os.listdir(os.path.dirname(here)))]) + "\\n")
    assert pick(["a", "b"], 1) == "b"
    assert pick(["a", "b"], -1) is None
'''


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_each_run_has_its_own_temp_folder_and_it_is_emptied(project, mutate, monkeypatch, tmp_path, cold):
    log = tmp_path / "log"
    monkeypatch.setenv("SHELF_FLAG", str(log))
    project(shelf=SHELF.format(crash="import time; time.sleep(60)"), test_shelf=TEST_TEMP)
    res = mutate("shelf.py:pick", tests=["test_shelf.py"], cold=cold, jobs=1, timeout=2)
    assert _guard(res)["outcome"] == "timeout", res  # killed: it cleans up nothing itself
    runs = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(runs) > 5 and len({here for here, _, _ in runs}) == len(runs)
    for here, tmp, beside in runs:
        assert f"/t/{os.path.basename(here)}/" in tmp and len(here) < 60
        assert len(beside) <= 4, beside  # this run's, the baseline beside it, and the warm session's own
    root = os.path.dirname(runs[0][0])
    assert not os.path.lexists(root)


@pytest.mark.parametrize("cold", [True, False], ids=["cold", "warm"])
def test_a_full_disk_stops_the_run_with_the_results_so_far(project, mutate, monkeypatch, cold):
    project(shop=SHOP, test_shop=TEST_SHOP)
    cls, name = (runners.Cold, "run") if cold else (runners.WarmSession, "mutants")
    real, calls = getattr(cls, name), []

    def run(self, *args, **kw):
        calls.append(1)
        if len(calls) == (4 if cold else 2):
            monkeypatch.setattr(runners, "floor", 1 << 62)
        return real(self, *args, **kw)

    monkeypatch.setattr(cls, name, run)
    res = mutate("shop.py:discount", tests=["test_shop.py"], cold=cold, jobs=1)
    rows = [r["outcome"] for r in res["rows"]]
    assert rows[0] == "killed" and rows[-1] == "not-run" and res["counts"]["not-run"] == rows.count("not-run") > 0
    assert res["end"]["reason"] == "stopped" and "MB free" in res["end"]["why"] and res["stopped"]["reason"] == "disk"
    report = command._format(res)
    assert f"{rows.count('not-run')} not run." in report and "Note: stopped early: the disk had less than" in report


def test_the_child_that_fills_the_disk_is_stopped_and_the_others_go_on(project, mutate):
    fill = "import time; open(os.path.join(os.environ['TMPDIR'], 'big'), 'wb').write(b'x' * 3_000_000); time.sleep(60)"
    # The session's view of the disk: full while a child's big file is there.
    project(shelf=SHELF.format(crash=fill), test_shelf=TEST_SHELF, conftest='''\
import glob, os, sys, types

main = sys.modules["__main__"]
if hasattr(main, "CONFIG"):
    os.statvfs = lambda path: types.SimpleNamespace(
        f_frsize=1, f_bavail=0 if glob.glob(main.CONFIG["temp"] + "/*/big") else 1 << 60)
''')
    res = mutate("shelf.py:pick", tests=["test_shelf.py"], jobs=3)
    r = _guard(res)
    assert r["outcome"] == "not-run" and "3 MB of its own temporary files" in r["why"]
    assert res["counts"]["not-run"] == 1 and res["counts"]["killed"] >= 2 and "stopped" not in res


def test_the_floor_is_set_by_the_environment_and_leaves_a_small_disk_usable(monkeypatch, tmp_path):
    monkeypatch.setattr(lifecycle.shutil, "disk_usage", lambda p: types.SimpleNamespace(free=800_000_000))
    assert lifecycle.disk_floor(tmp_path) == 400_000_000
    monkeypatch.setenv("SRCLY_MUTATE_MIN_FREE_MB", "50")
    assert lifecycle.disk_floor(tmp_path) == 50_000_000
    monkeypatch.setenv("SRCLY_MUTATE_MIN_FREE_MB", "lots")
    with pytest.raises(SystemExit, match="whole number of megabytes"):
        lifecycle.disk_floor(tmp_path)


# --- closures -------------------------------------------------------------------------------------------

BOXES = '''\
class Box:
    def __init__(self):
        self.size = 1


class Gift(Box):
    def __init__(self, ribbon):
        super().__init__()
        self.ribbon = ribbon


def counter(start):
    step = 2

    def count(x):
        if x:
            return step
        return start

    return count(True) + count(False)
'''
TEST_BOXES = '''\
from boxes import Gift, counter


def test_gift():
    gift = Gift("red")
    assert gift.ribbon == "red"
    assert gift.size == 1


def test_counter():
    assert counter(5) == 7
'''


@pytest.mark.parametrize("at, old", [
    ("boxes.py:Gift.__init__", "super().__init__()"),  # the method's only super() call: its __class__ cell goes
    ("boxes.py:count", "step"),  # the nested function's only use of an outer name
])
def test_a_change_that_drops_a_closure_name_still_runs_warm(project, mutate, at, old):
    project(boxes=BOXES, test_boxes=TEST_BOXES)
    args = {"tests": ["test_boxes.py"], "jobs": 1}
    warm, cold = mutate(at, **args), mutate(at, cold=True, **args)
    r = next(r for r in warm["rows"] if r["old"] == old)
    assert r["outcome"] == "killed" and r["runner"] == "warm" and "went_cold" not in r, r
    assert [(r["id"], r["outcome"]) for r in warm["rows"]] == [(r["id"], r["outcome"]) for r in cold["rows"]]
    assert not any("free variables" in n for n in warm["notes"])
