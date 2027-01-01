"""srcly mutate over a whole file: where each mutant is, runs that stop and carry on, and budgets."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.services.mutate import command, progress, runners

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
