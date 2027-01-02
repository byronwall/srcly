"""srcly mutate over a whole file: where each mutant is, runs that stop and carry on, and budgets."""

import json
import os
import signal
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

from app.services.mutate import command, holdout, inputs, progress, resume, runners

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


# --- results are kept as they come -----------------------------------------------------------------------------------


@pytest.fixture
def parts(monkeypatch):
    """Parts of 2 mutants, and a call before each part: where a run is cut."""
    hooks: list = []

    def part(self, jobs):
        for hook in hooks:
            hook(self)
        self.size = 2
        return 2

    monkeypatch.setattr(progress.Progress, "_part", part)
    return hooks


def _kept() -> list[dict]:
    (folder,) = progress.runs_dir().iterdir()
    return [json.loads(line) for line in (folder / "rows.jsonl").read_text().splitlines()]


def test_every_finished_row_is_in_the_runs_record(shop, capsys):
    _, res = _run(capsys, ["shop.py:discount", "shop.py:shipping"], jobs=2)
    rows = [r for f in res["functions"] for r in f["rows"]]
    kept = _kept()
    assert {(r["id"], r["outcome"]) for r in kept} == {(r["id"], r["outcome"]) for r in rows}
    assert {(r["file"], r["symbol"]) for r in kept} == {("shop.py", "discount"), ("shop.py", "shipping")}
    assert res["run"]["rows"].endswith("rows.jsonl") and "unfinished" not in res
    assert res["end"]["reason"] == "finished"


@pytest.mark.parametrize("at", ["shop.py:shipping", ["shop.py:discount", "shop.py:shipping"]], ids=["one", "several"])
def test_an_interrupted_run_reports_what_finished_and_names_what_did_not(shop, capsys, parts, tmp_path, at):
    def cut(p):
        if p.done >= 4:
            raise KeyboardInterrupt

    parts.append(cut)
    with pytest.raises(KeyboardInterrupt):
        command.run(at, PYTEST, receipt="r.json", jobs=2)
    said = capsys.readouterr().out
    res = json.loads((shop / "r.json").read_text())
    fns = res.get("functions", [res])
    rows = [r for f in fns for r in f["rows"] if r["kind"] != "control"]
    ran, left = ([r["id"] for r in rows if (r["outcome"] == "not-run") is no] for no in (False, True))
    _, whole = _run(capsys, at, cmd=[], list_only=True)
    planned = [r["id"] for f in whole.get("functions", [whole]) for r in f["planned"] if r["kind"] != "control"]
    assert ran and left and sorted(ran + left) == sorted(planned)
    assert res["end"]["reason"] == "interrupted" and res["unfinished"]["mutants"] == len(left) == res["counts"]["not-run"]
    assert sum(res["counts"].values()) == len(planned)
    assert f"Not run: {len(left)} mutants, because the run was interrupted" in said
    assert f"{len(planned)} mutants:" in said and f"{len(left)} not run." in said and "rows.jsonl" in said
    assert {r["id"] for r in _kept() if r["kind"] != "control"} == set(ran)


def test_a_budget_ends_the_run_between_two_parts(shop, capsys, parts):
    def spend(p):
        if p.done >= 2:
            p.started -= 1000

    parts.append(spend)
    code = command.run(["shop.py:discount", "shop.py:shipping"], PYTEST, budget=900, receipt="r.json", jobs=2)
    said = capsys.readouterr().out
    res = json.loads((shop / "r.json").read_text())
    assert code == 0 and res["end"]["reason"] == "budget" and res["end"]["why"] == res["unfinished"]["why"]
    assert "because the time budget ended (--budget 900)" in said
    assert all(len(f["rows"]) - 1 == f["mutants"] == sum(f["counts"].values()) for f in res["functions"])


@pytest.mark.parametrize("at", ["shop.py:shipping", ["shop.py:discount", "shop.py:shipping"]], ids=["one", "several"])
@pytest.mark.parametrize("when", [0, 4])
def test_a_full_disk_ends_a_run_as_a_budget_does(shop, capsys, monkeypatch, parts, at, when):
    parts.append(lambda p: monkeypatch.setattr(runners, "floor", 1 << 62) if p.done >= when else None)
    if when == 0:  # before the first control, which a run of one function starts by itself
        real = runners.WarmSession.run
        monkeypatch.setattr(runners.WarmSession, "run", lambda *a: (real(*a), monkeypatch.setattr(runners, "floor", 1 << 62))[0])
    code = command.run(at, PYTEST, receipt="r.json", jobs=2)
    said = capsys.readouterr().out
    res = json.loads((shop / "r.json").read_text())
    fns = res.get("functions", [res])
    left = [r for f in fns for r in f["rows"] if r["outcome"] == "not-run" and r["kind"] != "control"]
    assert code == 0 and "na" not in res and not any("na" in f for f in fns)
    assert res["end"]["reason"] == res["unfinished"]["reason"] == "disk" and "MB free" in res["end"]["why"]
    assert len(left) == res["counts"]["not-run"] == res["unfinished"]["mutants"] > 0
    assert sum(res["counts"].values()) == sum(f["mutants"] for f in fns)
    assert f"Not run: {len(left)} mutants, because the disk had less than" in said and "SRCLY_MUTATE_MIN_FREE_MB" in said
    assert all(r["outcome"] != "not-run" for r in (_kept() if progress.runs_dir().exists() else []))
    if when == 0:
        assert all(r["outcome"] == "not-run" for f in fns for r in f["rows"])


def test_a_crashed_mutant_is_counted_and_kept(shop, capsys, parts):
    (shop / "gate.py").write_text("import os\n\n\ndef gate(n):\n    if n < 1:\n        os.abort()\n    return n if n > 2 else 0\n")
    (shop / "test_gate.py").write_text("from gate import gate\n\n\ndef test_gate():\n    assert gate(3) == 3\n    assert gate(1) == 0\n")

    def spend(p):
        if any(r["outcome"] == "crashed" for r in (_kept() if p._file else [])):
            p.started -= 1000

    parts.append(spend)
    _, res = _run(capsys, ["gate.py:gate", "shop.py:discount"], budget=900, jobs=2)
    c = res["counts"]
    assert c["crashed"] >= 1 and c["not-run"] >= 1 and sum(c.values()) == sum(f["mutants"] for f in res["functions"])
    (r, *_) = [r for r in _kept() if r["outcome"] == "crashed"]
    assert r["crash"]["cause"] == "mutant" and r["crash"]["signal"] == "SIGABRT"


def test_functions_a_cut_run_never_reached_are_not_na(shop, capsys):
    code, res = _run(capsys, ["shop.py:discount", "shop.py:shipping"], budget=0)
    assert code == 0 and "na" not in res and res["unfinished"]["functions"] == 2
    assert all("na" not in f and {r["outcome"] for r in f["rows"]} == {"not-run"} for f in res["functions"])
    assert res["counts"]["not-run"] == sum(f["mutants"] for f in res["functions"])
    command.run(["shop.py:discount", "shop.py:shipping"], PYTEST, budget=0)
    assert "2 functions, 0 ran, 0 N/A, 2 not reached" in capsys.readouterr().out


def test_a_change_in_the_checkout_during_the_run_does_not_lose_the_report(shop, capsys, parts):
    parts.append(lambda p: (shop / "shop.py").write_text(SHOP + "\n") if p.done >= 4 else None)
    with pytest.raises(SystemExit, match="shop.py") as stop:
        command.run("shop.py:shipping", PYTEST, cold=False, jobs=2)
    assert stop.value.code != 0
    assert "Not run:" in capsys.readouterr().out


def test_one_line_counts_the_mutants_that_ran_cold_for_a_reason():
    notes = ["copied", "3 mutants ran cold: it moved"]
    progress.ran_cold(notes, "it moved", 2)
    progress.ran_cold(notes, "it slept", 1)
    assert notes == ["copied", "5 mutants ran cold: it moved", "1 mutant ran cold: it slept"]


def test_sigint_from_the_command_line_prints_the_report_and_exits_130(shop, tmp_path):
    """The real thing: a process, Ctrl+C while the mutants run, the report on stdout and no copy left."""
    (shop / "slow.py").write_text("def wait(a, b):\n" + "".join(f"    if a == {i}:\n        return b + {i}\n" for i in range(2, 40))
                                  + "    return 0\n")
    (shop / "test_slow.py").write_text("import time\nfrom slow import wait\n\ndef test_wait():\n    time.sleep(0.4)\n"
                                       "    assert wait(2, 1) == 3\n    assert wait(0, 1) == 0\n")
    env = {**os.environ, "TMPDIR": str(tmp_path / "t")}
    (tmp_path / "t").mkdir()
    p = subprocess.Popen([sys.executable, "-m", "app.run", "mutate", "--at", "slow.py:wait", "--cold", "--", *PYTEST], cwd=shop,
                         env=env | {"PYTHONPATH": str(Path(command.__file__).parents[3])}, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    deadline = time.time() + 60
    while time.time() < deadline and not (progress.runs_dir().exists() and len(_kept()) > 3):
        time.sleep(0.1)
    p.send_signal(signal.SIGINT)
    out, err = p.communicate(timeout=60)
    assert p.returncode == 130, err
    assert "because the run was interrupted" in out and " killed, " in out
    assert not list((tmp_path / "t").glob("srcly-mutate-*"))


# --- --resume --------------------------------------------------------------------------------------------------------

BOTH = ["shop.py:discount", "shop.py:shipping"]


def _stop_after(parts, n):
    def cut(p):
        if p.done >= n:
            raise KeyboardInterrupt

    parts.append(cut)
    return cut


def _resume(capsys, parts=None, **kw) -> dict:
    if parts is not None:
        parts.clear()
    code = command.run(None, [], carry_on="last", fmt="json", **kw)
    assert code == 0
    return json.loads(capsys.readouterr().out)


def _verdicts(res) -> dict[str, str]:
    return {r["id"]: (r["outcome"], r.get("strength"), r.get("lead")) for f in res.get("functions", [res]) for r in f["rows"]}


@pytest.mark.parametrize("at", ["shop.py:shipping", BOTH], ids=["one", "several"])
def test_a_resumed_run_ends_as_one_that_never_stopped(shop, capsys, parts, at, monkeypatch):
    _, whole = _run(capsys, at, jobs=2)
    _stop_after(parts, 4)
    with pytest.raises(KeyboardInterrupt):
        command.run(at, PYTEST, jobs=2)
    said = capsys.readouterr().out
    first = [r["id"] for r in map(json.loads, (progress.newest()[0] / "rows.jsonl").read_text().splitlines()) if r["kind"] != "control"]
    assert f"--resume {progress.newest()[0].name}" in said
    monkeypatch.chdir(shop.parent)  # the run's own folder is the recorded one, wherever the call comes from
    parts.clear()
    command.run(None, [], carry_on=progress.newest()[0].name, fmt="json")
    res = json.loads(capsys.readouterr().out)
    assert _verdicts(res) == _verdicts(whole) and res["counts"] == whole["counts"]
    assert res["resumed"]["reused"] == len(first) and res["resumed"]["again"] == 0 and "unfinished" not in res
    assert res["resumed"]["new"] == sum(res["counts"].values()) - len(first)
    reused = [r["id"] for f in res.get("functions", [res]) for r in f["rows"] if r.get("reused")]
    assert sorted(reused) == sorted(first)
    # The same record, one line per row that ran: nothing ran twice but the controls.
    rows = [json.loads(x) for x in (progress.newest()[0] / "rows.jsonl").read_text().splitlines()]
    ids = [r["id"] for r in rows if r["kind"] != "control"]
    assert len(ids) == len(set(ids)) == sum(res["counts"].values())


def _whole_run(shop, capsys, **kw):
    """A finished run over two functions whose tests are in two files, with a helper, and a package outside the checkout."""
    (shop / "shop.py").write_text(SHOP.replace('"""A small shop."""\n', '"""A small shop."""\nfrom prices import off\n')
                                  .replace("total - 10", "total - off()"))
    (shop / "prices.py").write_text("def off():\n    return 10\n")
    (shop / "test_shop.py").write_text("from shop import discount\n\n\ndef test_discount():\n    assert discount(200, True) == 190\n"
                                       "    assert discount(200, False) == 200\n")
    (shop / "test_ship.py").write_text("from shop import shipping\n\n\ndef test_shipping():\n    assert shipping(0, False) == 2\n"
                                       "    assert shipping(3, True) == 9\n    assert shipping(3, False) == 5\n")
    (shop / "README.md").write_text("# shop\n")
    _, res = _run(capsys, BOTH, jobs=2, **kw)
    return res


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A package the tests can import that is not in the checkout."""
    lib = tmp_path / "lib"
    (lib / "taxes").mkdir(parents=True)
    (lib / "taxes" / "__init__.py").write_text("RATE = 1\n")
    monkeypatch.setenv("PYTHONPATH", str(lib))
    monkeypatch.setenv("SHOP_REGION", "north-7f3a")
    return lib


@pytest.mark.parametrize("cold", [False, True], ids=["warm", "cold"])
def test_with_the_same_inputs_every_finished_row_is_reused(shop, library, capsys, cold, monkeypatch):
    receipt = shop / "receipt.json"
    was = _whole_run(shop, capsys, cold=cold, receipt="receipt.json")
    assert receipt.exists()  # srcly's own file in the checkout is not a change
    monkeypatch.setenv("SHLVL", "9")  # nor is another shell
    n = sum(was["counts"].values())
    for _ in range(2):
        res = _resume(capsys)
        assert res["resumed"] == {"run": was["run"]["id"], "reused": n, "again": 0, "new": 0, "changed": []}
        assert _verdicts(res) == _verdicts(was)


def _write(name, text):
    def change(shop, library, monkeypatch):
        (shop / name).write_text(text if isinstance(text, str) else text((shop / name).read_text()))

    return change


def _package(shop, library, monkeypatch):
    (library / "taxes" / "__init__.py").write_text("RATE = 2\n")


def _package_back(shop, library, monkeypatch):
    """Other bytes of the same size, under the old modification time."""
    f = library / "taxes" / "__init__.py"
    was = f.stat()
    f.write_text("RATE = 3\n")
    os.utime(f, ns=(was.st_atime_ns, was.st_mtime_ns))


CHANGES = {
    "the file": (_write("shop.py", lambda t: t + "\n\ndef more():\n    return 1\n"), "shop.py changed"),
    "a helper": (_write("prices.py", "def off():\n    return 5 + 5\n"), "prices.py changed"),
    "a test": (_write("test_ship.py", lambda t: t + "    assert shipping(1, False) == 5\n"), "test_ship.py changed"),
    "a new test": (_write("test_more.py", "def test_more():\n    assert True\n"), "test_more.py is new"),
    "a conftest": (_write("conftest.py", "X = 1\n"), "conftest.py is new"),
    "the configuration": (_write("pytest.ini", "[pytest]\n"), "pytest.ini is new"),
    "a document": (_write("README.md", "# The shop\n"), "README.md changed"),
    "a mode": (lambda shop, *_: (shop / "prices.py").chmod(0o755), "prices.py changed"),
    "a file that went": (lambda shop, *_: (shop / "README.md").unlink(), "README.md is gone"),
    "a package": (_package, "lib/taxes changed"),
    "a package, its time put back": (_package_back, "lib/taxes changed"),
    "a variable": (lambda shop, lib, mp: mp.setenv("SHOP_REGION", "south"), "the variable SHOP_REGION changed"),
    "a new variable": (lambda shop, lib, mp: mp.setenv("SHOP_OPEN", "1"), "the variable SHOP_OPEN is new"),
    "srcly": (lambda shop, lib, mp: mp.setattr(inputs, "_srcly", lambda: "another build"), "srcly changed"),
    "the key": (lambda shop, lib, mp: inputs.key_file().unlink(), "srcly's key for its hashes is new"),
}


@pytest.mark.parametrize("what", CHANGES)
def test_any_changed_input_reruns_every_row_and_is_named(shop, library, capsys, what, monkeypatch):
    was = _whole_run(shop, capsys)
    change, why = CHANGES[what]
    change(shop, library, monkeypatch)
    res = _resume(capsys)
    n = sum(was["counts"].values())
    assert res["resumed"]["reused"] == 0 and res["resumed"]["again"] + res["resumed"]["new"] >= n
    named = res["resumed"]["changed"]
    assert any(why in c for c in named), named
    if what != "a new test":  # which also joins the list of tests
        assert len(named) == 1, named
    assert not any(r.get("reused") for f in res["functions"] for r in f["rows"])
    out = resume.line(res)[0]
    assert "no result reused" in out and named[0] in out


GATE = """import os


def gate(n):
    if n < 1:
        os.abort()
    return n if n > 2 else 0
"""
TEST_GATE = """from gate import gate


def test_gate():
    assert gate(3) == 3
    assert gate(1) == 0
"""


@pytest.mark.parametrize("what", [{"at": ["gate.py:gate", "shop.py:discount"]}, {"within": ["gate.py", "shop.py"]}], ids=["at", "in"])
@pytest.mark.parametrize("cold", [False, True], ids=["warm", "cold"])
def test_crashed_and_not_run_mutants_are_counted_and_resumed(shop, capsys, parts, cold, what, monkeypatch):
    (shop / "gate.py").write_text(GATE)
    (shop / "test_gate.py").write_text(TEST_GATE)
    _, whole = _run(capsys, **what, jobs=2, cold=cold)
    real = progress.Progress.keep

    def spend(self, target, row):
        real(self, target, row)
        if row["outcome"] == "crashed":
            self.started -= 1000

    with monkeypatch.context() as m:
        m.setattr(progress.Progress, "keep", spend)
        _, res = _run(capsys, **what, budget=900, jobs=2, cold=cold)
    n = sum(f["mutants"] for f in res["functions"] if "na" not in f)  # nothing of an N/A function runs
    c = res["counts"]
    assert c["crashed"] >= 1 and c["not-run"] >= 1 and sum(c.values()) == n
    assert {r["outcome"] for r in _rows(res)} >= {"crashed", "not-run"}
    said = command._format_many(res)
    assert f"{n} mutants:" in said and f"{c['crashed']} crashed," in said and f"{c['not-run']} not run." in said
    again = _resume(capsys, parts)
    assert again["resumed"]["reused"] == n - c["not-run"] and again["resumed"]["new"] == c["not-run"]
    assert again["counts"] == whole["counts"] and sum(again["counts"].values()) == n
    first = {r["id"]: r["crash"] for r in _rows(res) if r["outcome"] == "crashed"}
    assert first and all(r["crash"] == first[r["id"]] for r in _rows(again) if r["id"] in first and r["reused"])


def _rows(res) -> list[dict]:
    return [r for f in res["functions"] for r in f.get("rows", []) if r["kind"] != "control"]


def test_a_run_that_the_disk_ended_goes_on_with_another_floor(shop, capsys, parts, monkeypatch):
    with monkeypatch.context() as full:
        parts.append(lambda p: full.setattr(runners, "floor", 1 << 62) if p.done >= 4 else None)
        _, res = _run(capsys, BOTH, jobs=2)
    left = res["counts"]["not-run"]
    assert res["end"]["reason"] == "disk" and left
    monkeypatch.setenv("SRCLY_MUTATE_MIN_FREE_MB", "1")
    again = _resume(capsys, parts)
    assert again["resumed"]["changed"] == [] and again["resumed"]["new"] == left and again["counts"]["not-run"] == 0


@pytest.mark.parametrize("cold", [False, True], ids=["warm", "cold"])
def test_a_test_left_out_in_one_session_only_reruns_every_row(shop, capsys, tmp_path, cold):
    """Whether it fails depends on a file outside the checkout, which srcly cannot see."""
    till = tmp_path / "till"
    (shop / "test_till.py").write_text(f"import os\nfrom shop import discount\n\n\ndef test_till():\n    assert not os.path.exists({str(till)!r})\n"
                                       "    assert discount(200, True) == 190\n")
    till.write_text("open")
    _, was = _run(capsys, BOTH, jobs=2, cold=cold)
    assert [t["test"] for t in was["left_out"]] == ["test_till.py::test_till"]
    n = sum(was["counts"].values())
    same = _resume(capsys)
    assert same["resumed"]["reused"] == n and same["left_out"] == was["left_out"] and _verdicts(same) == _verdicts(was)
    till.unlink()
    res = _resume(capsys)
    assert res["resumed"]["reused"] == 0 and "the tests left out of the runs changed" in res["resumed"]["changed"]
    assert "left_out" not in res


def test_a_resumed_run_out_of_time_still_reports_the_recorded_results(shop, capsys, parts):
    _stop_after(parts, 4)
    with pytest.raises(KeyboardInterrupt):
        command.run(BOTH, PYTEST, jobs=2)
    capsys.readouterr()
    res = _resume(capsys, parts, budget=0)
    c = res["counts"]
    assert res["resumed"]["reused"] == sum(c.values()) - c["not-run"] > 0 and c["not-run"] == res["resumed"]["new"] > 0
    assert sum(c.values()) == sum(f["mutants"] for f in res["functions"])
    reached = sum(1 for f in res["functions"] if any(r.get("reused") for r in f["rows"]))
    assert f"{reached} ran, 0 N/A" in command._format_many(res)
    assert _resume(capsys)["resumed"]["reused"] == res["resumed"]["reused"]


def test_another_timeout_reruns_every_row(shop, capsys):
    _whole_run(shop, capsys)
    res = _resume(capsys, timeout=30)
    assert res["resumed"]["reused"] == 0 and res["resumed"]["changed"] == ["--timeout changed"]


def test_a_record_holds_no_value_of_a_variable_or_a_file(shop, library, capsys):
    (shop / ".env").write_text("TILL_CODE=quiet-otter\n")
    _whole_run(shop, capsys)
    folder = progress.newest()[0]
    kept = "".join(f.read_text() for f in folder.iterdir())
    assert '"SHOP_REGION"' in kept and '".env"' in kept
    assert "north-7f3a" not in kept and "quiet-otter" not in kept
    assert inputs.key_file().stat().st_mode & 0o77 == 0 and not inputs.key_file().is_relative_to(folder)


def test_a_change_while_the_run_starts_or_between_two_copies_is_never_trusted(tmp_path):
    def made(name, text):
        (tmp_path / name / "repo").mkdir(parents=True)
        (tmp_path / name / "repo" / "prices.py").write_text(text)
        return tmp_path / name / "repo"

    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "tax.py").write_text("RATE = 1\n")
    h = inputs.Hasher()
    said = [{"path": [str(lib)], "exe": sys.executable}]
    calm = inputs.outside(tmp_path, made("a", "1"), [], said, time.time() + 9, h)
    late = inputs.outside(tmp_path, tmp_path / "a" / "repo", [], said, (lib / "tax.py").stat().st_ctime - 1, h)
    assert calm.unsure == "" and late.unsure == "lib changed while that run started"

    p = progress.Progress({"cwd": str(tmp_path), "asked": {"cmd": PYTEST, "timeout": None}, "receipts": []})
    p.copied(tmp_path, tmp_path / "a" / "repo", {})
    p.copied_again(made("b", "1"))
    assert not p.unsure
    p.copied_again(made("c", "2"))
    assert p.unsure == "prices.py changed while that run ran"
    p.ready(["test_shop.py"], {}, "vitest", [])
    assert inputs.changed(p.state, p.state, set()) == [p.unsure]


def test_what_the_links_of_the_copy_lead_to_counts(tmp_path):
    """An installed package, a package it links to in a store, a workspace package with its build, and an editable install."""
    top, copy = tmp_path / "top", tmp_path / "scratch" / "repo"
    files = ["node_modules/.pnpm/till@1/node_modules/till/index.js", "packages/ui/dist/index.js", "packages/ui/node_modules/.cache/x",
             ".venv/lib/python3/site-packages/tax/__init__.py", ".venv/lib/python3/site-packages/tax/__pycache__/x.pyc", "gen/rates.py"]
    for f in files:
        (top / f).parent.mkdir(parents=True, exist_ok=True)
        (top / f).write_text("1")
    (top / "node_modules" / "till").symlink_to(".pnpm/till@1/node_modules/till")
    (top / "node_modules" / "ui").symlink_to("../packages/ui")
    info = top / ".venv/lib/python3/site-packages/shop-1.dist-info"
    info.mkdir()
    (info / "direct_url.json").write_text(json.dumps({"url": top.as_uri(), "dir_info": {"editable": True}}))
    (copy / "node_modules").mkdir(parents=True)
    (copy / "packages").mkdir()
    for name in ("till", "ui"):
        (copy / "node_modules" / name).symlink_to(top / "node_modules" / name)
    h = inputs.Hasher()
    said = [{"path": [str(top / ".venv/lib/python3/site-packages")], "exe": sys.executable}]

    def groups():
        return inputs.outside(top, copy, inputs.files(copy, h)[1], said, time.time() + 9, h).groups()

    was = groups()
    assert was == groups()
    seen = {"node_modules/.pnpm/till@1/node_modules/till", "packages/ui/dist", ".venv/lib/python3/site-packages/tax", "gen"}
    assert seen <= was.keys()
    for f in files:
        (top / f).write_text("2")
    now = groups()
    assert {k for k in was.keys() | now.keys() if was.get(k) != now.get(k)} == seen  # no cache counts


def test_resume_says_why_it_cannot(shop, capsys):
    with pytest.raises(SystemExit, match="no run of this checkout"):
        command.run(None, [], carry_on="last")
    with pytest.raises(SystemExit, match="no record of that run"):
        command.run(None, [], carry_on="r20300101-000000-abcd")
    with pytest.raises(SystemExit, match="give only --budget"):
        command.run("shop.py:discount", PYTEST, carry_on="last")


# --- --in: every function of a file or folder ------------------------------------------------------------------------


def _by_symbol(res) -> dict[str, dict]:
    return {f["symbol"].partition("@")[0]: f for f in res["functions"]}


@pytest.mark.parametrize("cold", [False, True], ids=["warm", "cold"])
def test_in_mutates_every_function_as_runs_of_their_own_would(shop, capsys, cold):
    (shop / "shop.py").write_text(SHOP.replace("def unused", "if len(__name__) > 99:\n    X = 1\nkey = lambda n: n if n else 1\n\n\ndef unused"))
    code, res = _run(capsys, within=["shop.py"], cold=cold)
    assert code == 0
    fns = _by_symbol(res)
    assert list(fns) == ["discount", "shipping", "Cart.__init__", "Cart.add", "Cart.size", "unused", "plain"]
    _, alone = _run(capsys, "shop.py:Cart.add", cold=cold)
    assert {r["id"]: r["outcome"] for r in fns["Cart.add"]["rows"]} == {r["id"]: r["outcome"] for r in alone["rows"]}
    # Each function has its own control; one no test runs is N/A, never "0 killed".
    assert fns["unused"]["na_reason"] == "control-survived" and "na" not in fns["discount"]
    assert fns["plain"]["na_reason"] == "no-mutation-sites"
    left = {(s["symbol"], s["reason"]) for s in res["within"]["skipped"]}
    assert {reason for _, reason in left} == {"module-level", "no-name"}
    if not cold:
        # Its own tests, from coverage: one of the three runs `add`.
        assert all(r["tests_run"] <= 1 for r in fns["Cart.add"]["rows"] if r.get("runner") == "warm")


def test_in_a_folder_names_what_it_left_out_and_gives_no_score(shop, capsys):
    (shop / "pkg").mkdir()
    (shop / "pkg/a.py").write_text("def up(n):\n    return n + 1 if n > 0 else 0\n")
    (shop / "pkg/main.go").write_text("package main\n")
    (shop / "pkg/notes.md").write_text("# notes\n")
    (shop / "pkg/names.py").write_text("X = 1\n")
    (shop / "pkg/test_a.py").write_text("from pkg.a import up\n\n\ndef test_up():\n    assert up(1) == 2\n    assert up(0) == 0\n")
    (shop / "junk.py").write_text("def junk(n):\n    return n > 1\n")
    command.run(None, PYTEST, within=["pkg"], receipt="r.json")
    said = capsys.readouterr().out
    res = json.loads((shop / "r.json").read_text())
    assert [(f["file"], f["symbol"]) for f in res["functions"]] == [("pkg/a.py", "up@1")]
    assert {s["file"]: s["reason"] for s in res["within"]["skipped"]} == {
        "pkg/main.go": "language", "pkg/names.py": "no-function", "pkg/notes.md": "not-code", "pkg/test_a.py": "not-code"}
    assert said.startswith("srcly mutate --in pkg: 1 function, 1 ran, 0 N/A")
    assert "Left out, no function: pkg/names.py" in said and "Left out, not code (tests, documents, configuration): pkg/notes.md, pkg/test_a.py" in said
    assert "%" not in said and "score" not in said


def test_in_lists_without_running_and_refuses_other_targets(shop, capsys):
    _, res = _run(capsys, within=["shop.py"], cmd=[], list_only=True)
    assert sum(len(f["planned"]) for f in res["functions"]) > 20
    with pytest.raises(SystemExit, match="give no --at or --changed"):
        command.run("shop.py:discount", PYTEST, within=["shop.py"])
    with pytest.raises(SystemExit, match="no such file or folder"):
        command.run(None, PYTEST, within=["gone.py"])
    code, res = _run(capsys, within=["test_shop.py"])
    assert code == command.NA_EXIT and "no function to mutate in test_shop.py" in res["na"]


def test_a_budget_is_shared_by_the_functions(shop, capsys, parts):
    def spend(p):
        if p.done >= 12:
            p.started -= 1000

    parts.append(spend)
    _, res = _run(capsys, within=["shop.py"], budget=900, jobs=2)
    fns = _by_symbol(res)
    ran = {n: sum(r["kind"] != "control" and r["outcome"] != "not-run" for r in fns[n]["rows"]) for n in ("discount", "shipping", "Cart.add", "Cart.size")}
    assert all(ran.values()), ran  # the first function has more mutants than the six that ran
    assert res["unfinished"]["reason"] == "budget" and res["counts"]["not-run"]
    # The rest comes with --resume, which takes the paths from the record.
    parts.clear()
    res = _resume(capsys)
    assert "unfinished" not in res and res["resumed"]["reused"] == sum(ran.values())


def test_a_slow_function_does_not_take_the_others_share():
    slow, fast = types.SimpleNamespace(), types.SimpleNamespace()
    todo = [(k, slow) for k in range(50)] + [(k, fast) for k in range(50)]
    share = progress.Share(list(range(100)), todo)
    order = []
    for _ in range(20):
        for k in share.next(4):
            order.append(todo[k][1])
            share.spent(todo[k][1], {"secs": 9.0 if todo[k][1] is slow else 1.0})
    quick = [t is fast for t in order]
    assert sum(quick) == 50 and quick.count(False) == 30  # nine fast ones for each slow one, until they run out
    assert sum(quick[:30]) > quick[:30].count(False) * 3


# --- no limit on tests is silent --------------------------------------------------------------------------------------


@pytest.mark.parametrize("cold", [False, True], ids=["warm", "cold"])
def test_a_mutant_runs_every_test_that_reaches_it_before_it_survives(shop, capsys, cold):
    (shop / "fee.py").write_text("def fee(n):\n    if n > 3:\n        return 7\n    return 0\n")
    weak = "".join(f"def test_{i:02}():\n    assert fee(9) == 7\n    assert fee(1) == 0\n\n\n" for i in range(24))
    (shop / "test_fee.py").write_text("from fee import fee\n\n\n" + weak + "def test_last():\n    assert fee(3) == 0\n")
    _, res = _run(capsys, "fee.py:fee", cold=cold)
    rows = {(r["kind"], r["new"]): r for r in res["rows"]}
    late = rows["off-by-one", ">="]
    assert late["outcome"] == "killed" and late["failed"] == ["test_fee.py::test_last"]  # the 25th test, and only it
    if not cold:
        assert late["tests_run"] == 25
    (shop / "test_fee.py").write_text("from fee import fee\n\n\n" + weak)
    _, res = _run(capsys, "fee.py:fee", cold=cold)
    kept = next(r for r in res["rows"] if r["kind"] == "off-by-one")
    assert kept["outcome"] == "survived" and (cold or (kept["tests_run"] == 24 and kept["cold"]["outcome"] == "survived"))


@pytest.mark.parametrize("cold", [False, True], ids=["warm", "cold"])
def test_a_survivor_that_never_met_a_broken_test_is_not_finished(shop, capsys, cold):
    (shop / "test_till.py").write_text("from shop import discount\n\n\ndef test_till():\n    assert discount(200, True) == 0\n")
    command.run(BOTH, PYTEST, receipt="r.json", jobs=2, cold=cold)
    said = capsys.readouterr().out
    res = json.loads((shop / "r.json").read_text())
    kept = [r for r in _rows(res) if r["outcome"] == "survived"]
    assert kept and all(r["finished"] is False for r in kept)
    assert not any("finished" in r for r in _rows(res) if r["outcome"] != "survived")
    assert f"{len(kept)} survived (not finished), " in said
    assert "Not finished: no survivor met test_till.py::test_till, left out because it fails with nothing changed." in said
    (shop / "test_till.py").unlink()
    command.run(BOTH, PYTEST, jobs=2, cold=cold)
    assert "ot finished" not in capsys.readouterr().out


def test_a_kill_check_that_tries_only_some_of_the_failing_tests_says_so(shop, capsys):
    (shop / "fee.py").write_text("seen = []\n\n\ndef fee(n):\n    if n > 3:\n        seen.append(n)\n    return 0\n")
    (shop / "test_fee.py").write_text("from fee import fee, seen\n\n\ndef test_first():\n    fee(3)\n\n\n" +
                                      "".join(f"def test_{i}():\n    assert seen == []\n\n\n" for i in range(7)))
    _, res = _run(capsys, "fee.py:fee", cold=True)
    r = next(r for r in res["rows"] if (r["kind"], r["new"]) == ("off-by-one", ">="))
    assert r["outcome"] == "not-a-kill" and len(r["passed_over"]) == 5
    assert r["why"].endswith("not finished: srcly did not try the other 2 that failed")


def test_a_kill_that_is_weak_when_the_search_stops_is_weak_so_far(shop, capsys):
    (shop / "fee.py").write_text("def fee(n):\n    if n > 3:\n        return 7\n    return 0\n\n\ndef show(x):\n    return 'a' + x\n")
    weak = "".join(f"def test_{i}():\n    show('b' if fee(9) else None)\n\n\n" for i in range(6))
    head = "from fee import fee, show\n\n\n"
    (shop / "test_fee.py").write_text(head + weak + "def test_last():\n    assert fee(9) == 7\n")
    command.run("fee.py:fee", PYTEST, receipt="r.json")
    said = capsys.readouterr().out
    guard = next(r for r in json.loads((shop / "r.json").read_text())["rows"] if r["kind"] == "drop-guard")
    assert guard["outcome"] == "killed" and guard["strength"] == "weak" and guard["evidence_left"] == 3
    assert "weak kills so far" in said and "no test that runs the line checked" not in said
    (shop / "test_fee.py").write_text(head + "".join(weak.partition("def test_2")[:1]))
    _, res = _run(capsys, "fee.py:fee")
    guard = next(r for r in res["rows"] if r["kind"] == "drop-guard")
    assert guard["strength"] == "weak" and "evidence_left" not in guard  # it looked at every test


# --- --hold-out and --held-out -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("at, within", [("shop.py:shipping", None), (None, ["shop.py"])], ids=["one", "in"])
def test_held_out_mutants_are_a_number_until_their_own_run(shop, capsys, at, within):
    _, whole = _run(capsys, at, within=within, cmd=[], list_only=True)
    every = {p["id"]: p for f in whole.get("functions", [whole]) for p in f["planned"] if p["kind"] != "control"}
    command.run(at, PYTEST, within=within, hold_out=40, receipt="r.json")
    said = capsys.readouterr().out
    text = (shop / "r.json").read_text()
    res = json.loads(text)
    shown = {r["id"] for f in res.get("functions", [res]) for r in f.get("rows", []) if r["kind"] != "control"}
    aside = {i for i in every if holdout.held(i, 40)}
    assert aside and res["held_out"] == {"percent": 40, "mutants": len(aside)}
    assert not any(i in said or i in text for i in aside)
    assert shown <= set(every) - aside
    assert f"Held out: {len(aside)} mutant" in said and f"--held-out {res['run']['id']}" in said
    # Its own run: those, and no other.
    code = command.run(None, [], held_out="last", fmt="json")
    only = json.loads(capsys.readouterr().out)
    ran = {r["id"] for f in only.get("functions", [only]) for r in f.get("rows", []) if r["kind"] != "control"}
    na = {i for i in aside if (every[i]["function"] or "").startswith("unused")}
    assert code == 0 and ran == aside - na and only["only_held_out"] == {"mutants": len(aside), "gone": 0}
    assert only["run"]["id"] != res["run"]["id"]


def test_the_sample_is_stable_and_grows_with_the_percent():
    ids = [f"m{i:011x}" for i in range(2000)]
    ten, forty = ({i for i in ids if holdout.held(i, p)} for p in (10, 40))
    assert ten < forty and 150 < len(ten) < 250 and 720 < len(forty) < 880
    assert ten == {i for i in ids if holdout.held(i, 10)} and holdout.held("m00000000005", 40) == ("m00000000005" in forty)
    with pytest.raises(SystemExit, match="above 0 and below 100"):
        holdout.Holdout(100)


def test_resume_keeps_the_held_out_mutants_aside_and_a_new_test_file_can_judge_them(shop, capsys):
    _, res = _run(capsys, "shop.py:discount", tests=["test_shop.py"], hold_out=50)
    again = _resume(capsys)
    assert again["held_out"] == res["held_out"] and _verdicts(again) == _verdicts(res)
    (shop / "test_edge.py").write_text("from shop import discount\n\n\ndef test_edge():\n    assert discount(100, True) == 100\n"
                                       "    assert discount(101, True) == 91\n")
    command.run(None, [], held_out=res["run"]["id"], tests=["test_shop.py", "test_edge.py"], fmt="json")
    only = json.loads(capsys.readouterr().out)
    assert only["tests"] == ["test_shop.py", "test_edge.py"] and only["counts"]["survived"] == 0


def test_held_out_says_what_it_cannot_do(shop, capsys):
    _run(capsys, "shop.py:discount")
    with pytest.raises(SystemExit, match="no run of this checkout with --hold-out"):
        command.run(None, [], held_out="last")
    with pytest.raises(SystemExit, match="set no mutant aside"):
        command.run(None, [], held_out=progress.newest()[0].name)
    with pytest.raises(SystemExit, match="give only --budget"):
        command.run("shop.py:discount", PYTEST, held_out="last")
