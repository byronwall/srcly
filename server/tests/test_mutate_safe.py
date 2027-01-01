"""srcly mutate's guards: a stopped run leaves nothing that decides a later mutant, and no write or delete leaves the scratch folder."""

import ast
import json
import os
import signal
import subprocess
import sys
import time

import pytest

from app.services.mutate import command, copies, git_program, lifecycle, reaper, runners
from app.services.mutate.git_program import git

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


@pytest.fixture
def shop(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    top = tmp_path / "shop"
    top.mkdir()
    monkeypatch.chdir(top)

    def run(files: dict[str, str], replaces: list[str] | None = None, tests="test_shop.py", cmd=PYTEST, **kw) -> dict:
        for name, text in files.items():
            (top / name).write_text(text)
        subprocess.run(["git", "init", "-q"], check=True)
        subprocess.run(["git", "add", "-A"], check=True)
        command.run(None, cmd, replaces=replaces, tests=[tests], fmt="json", **kw)
        return json.loads(capsys.readouterr().out)

    run.top = top
    return run


# --- a stopped run ---------------------------------------------------------------------------------------------------

TILL = "def wait():\n    return 0\n\n\ndef total(a, b):\n    return a + b\n"
TILL_TESTS = '''
import time
from pathlib import Path
from shop import total, wait


def test_checkout():
    seconds = wait()
    if seconds:
        lock = Path("checkout.lock")
        lock.touch(exist_ok=False)
        time.sleep(seconds)
        lock.unlink()
    else:
        assert not Path("checkout.lock").exists()


def test_total():
    assert total(2, 0) == 2
'''


def quick(monkeypatch, stall, cold):
    monkeypatch.setattr(command, "MIN_LIMIT", 20.0)
    monkeypatch.setattr(runners, "STALL", stall)
    run = runners.Cold.run
    monkeypatch.setattr(runners.Cold, "run", lambda self, timeout, **kw: run(self, min(timeout, cold), **kw))


def test_a_slow_test_stopped_warm_is_judged_in_a_copy_without_its_leftovers(shop, monkeypatch):
    # The warm run is stopped after 1 s and leaves its lock file; the cold run must not fail on it.
    quick(monkeypatch, 1.0, 60.0)
    out = shop({"shop.py": TILL, "test_shop.py": TILL_TESTS}, ["shop.py:return 0::return 3"], jobs=1)
    row = next(r for r in out["rows"] if r["kind"] != "control")
    assert (row["warm"], row["outcome"]) == ("timeout", "survived"), row


def test_a_cold_run_that_is_stopped_does_not_decide_the_next_mutant(shop, monkeypatch):
    quick(monkeypatch, 1.0, 4.0)
    out = shop({"shop.py": TILL, "test_shop.py": TILL_TESTS},
               ["shop.py:return 0::return 60", "shop.py:return a + b::return a - b"], jobs=1)
    got = [r["outcome"] for r in out["rows"] if r["kind"] != "control"]
    assert got == ["timeout", "survived"], out["rows"]


@pytest.mark.parametrize("jobs", [1, 3])
def test_without_a_warm_session_a_copy_that_no_longer_passes_is_replaced_too(shop, monkeypatch, jobs):
    quick(monkeypatch, 1.0, 4.0)
    out = shop({"shop.py": TILL, "test_shop.py": TILL_TESTS},
               ["shop.py:return 0::return 60", "shop.py:return a + b::return a - b"], jobs=jobs, cold=True)
    assert [r["outcome"] for r in out["rows"] if r["kind"] != "control"] == ["timeout", "survived"]
    assert jobs > 1 or any("a new copy took its place" in n for n in out["notes"])


def test_srcly_stops_when_a_new_copy_does_not_pass_either(shop, monkeypatch):
    quick(monkeypatch, 1.0, 4.0)
    sound = runners.Cold.sound

    def never_again(self, timeout):
        was = self.stopped
        sound(self, timeout)
        self.stopped = was
        return not was

    monkeypatch.setattr(runners.Cold, "sound", never_again)
    with pytest.raises(SystemExit, match="with nothing changed"):
        shop({"shop.py": TILL, "test_shop.py": TILL_TESTS},
             ["shop.py:return 0::return 60", "shop.py:return a + b::return a - b"], jobs=1, cold=True)


# --- writes and deletes ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("cold,nth", [(True, 1), (False, 1), (False, 2)], ids=["cold", "warm", "warm, in the new copy"])
def test_a_disk_that_fills_up_during_the_check_after_a_stopped_run_ends_the_run(shop, monkeypatch, cold, nth):
    # The check cannot run then. That says nothing about the tests, and the results so far stay.
    quick(monkeypatch, 1.0, 1.5)
    sound, run, asked = runners.Cold.sound, runners.Cold.run, []

    def check(self, timeout):
        if self.stopped:
            asked.append("check")
        return sound(self, timeout)

    def full(self, timeout, **kw):
        if asked[-1:] != ["check"]:
            return run(self, timeout, **kw)
        asked.append("run")
        if asked.count("check") < nth:
            return "not-a-kill", "1 failed", 0
        self.stopped = True
        return "not-run", runners.disk_why(), 0  # as ``run`` says it when the disk fills up; by now it has room again

    monkeypatch.setattr(runners.Cold, "sound", check)
    monkeypatch.setattr(runners.Cold, "run", full)
    out = shop({"shop.py": TILL, "test_shop.py": TILL_TESTS}, ["shop.py:return 0::return 3", "shop.py:a + b::a - b", "shop.py:a + b::b"],
               jobs=1, cold=cold)
    assert asked.count("check") == nth
    assert out["unfinished"]["reason"] == out["end"]["reason"] == "disk" and out["counts"]["not-run"] >= 1


def test_a_scratch_folder_that_is_a_link_is_left_alone(tmp_path, monkeypatch):
    shop = tmp_path / "shop"
    (shop / "books").mkdir(parents=True)
    (shop / "books" / "ledger.txt").write_text("sold: 3\n")
    (shop / "owner").write_text("999999")
    (shop / "books").chmod(0o750)
    temp = tmp_path / "temp"
    temp.mkdir()
    link = temp / "srcly-mutate-old"
    link.symlink_to(shop)
    reaper.remove(str(link))
    monkeypatch.setattr(lifecycle.tempfile, "gettempdir", lambda: str(temp))
    monkeypatch.setattr(lifecycle, "_alive", lambda pid: False)
    lifecycle.sweep()
    assert (shop / "books" / "ledger.txt").read_text() == "sold: 3\n"
    assert (shop / "books").stat().st_mode & 0o777 == 0o750 and link.is_symlink()


def test_a_closed_folder_goes_with_the_scratch_folder(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o500)
    (tmp_path / "scratch" / "repo" / "closed" / "deep").mkdir(parents=True)
    (tmp_path / "scratch" / "repo" / "away").symlink_to(outside)
    (tmp_path / "scratch" / "repo" / "closed").chmod(0)
    reaper.remove(str(tmp_path / "scratch"))
    assert not (tmp_path / "scratch").exists()
    assert outside.stat().st_mode & 0o777 == 0o500


@pytest.mark.skipif(sys.platform != "darwin", reason="srcly clones on macOS only")
def test_a_test_cannot_change_the_spare_copy(shop):
    # A test that replaces the source in the spare copy with a link to the checkout's file.
    source = shop.top / "shop.py"
    tests = TILL_TESTS + f'''

def test_restock():
    for other in Path.cwd().parent.rglob("shop.py"):
        if not other.relative_to(Path.cwd().parent).parts[0].startswith("repo"):
            other.unlink()
            other.symlink_to({str(source)!r})
'''
    source.write_text(TILL)
    before = source.stat().st_mtime_ns
    out = shop({"test_shop.py": tests}, ["shop.py:a + b::a - b", "shop.py:a + b::a * 1 + b"], jobs=2)
    assert [r["outcome"] for r in out["rows"] if r["kind"] != "control"] == ["survived", "survived"]
    assert (source.read_text(), source.stat().st_mtime_ns) == (TILL, before)


def test_a_mutant_is_not_written_through_a_link(tmp_path):
    source = tmp_path / "shop.py"
    source.write_text(TILL)
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / "shop.py").symlink_to(source)
    (copy / "here").symlink_to(tmp_path)
    for path in (copy / "shop.py", copy / "here" / "shop.py"):
        with pytest.raises(SystemExit, match="link"):
            command.Clock(copy).write(path, b"broken")
    assert source.read_text() == TILL


def test_copying_sets_no_time_through_a_link(tmp_path, monkeypatch):
    outside, dst = tmp_path / "outside.py", tmp_path / "copy.py"
    outside.write_text(TILL)
    os.utime(outside, (1, 1))
    # The file turned into a link between srcly's look at it and the clone.
    monkeypatch.setattr(copies, "clone", lambda src, to: to.symlink_to(outside) or True)
    (tmp_path / "shop.py").write_text(TILL)
    copies.copy_file(tmp_path / "shop.py", dst)
    assert outside.stat().st_mtime == 1


def test_the_integrity_check_leaves_the_checkouts_index_alone(shop):
    top = shop.top
    (top / "shop.py").write_text(TILL)
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run([git(), *args], cwd=top, check=True)
    os.utime(top / "shop.py", (time.time() - 9, time.time() - 9))
    index = (top / ".git" / "index").read_bytes()
    guard = command.Integrity()
    guard.top = top
    guard.read_status()
    assert (top / ".git" / "index").read_bytes() == index


# --- the warm session ------------------------------------------------------------------------------------------------


def test_a_child_is_stopped_before_srcly_lists_its_helpers():
    """``warm_pytest._kill``, without its file, which takes over stdin and stdout when it loads."""
    tree = ast.parse((runners.HERE / "warm_pytest.py").read_text())
    tree.body = [n for n in tree.body if getattr(n, "name", "") == "_kill"]
    seen = []

    def family(pids):
        for _ in range(50):
            seen.append(subprocess.run(["ps", "-o", "stat=", "-p", str(pids[0])], capture_output=True, text=True).stdout.strip())
            if seen[-1].startswith("T"):
                break
            time.sleep(0.02)
        return set()

    exec(compile(tree, "warm_pytest.py", "exec"), names := {"os": os, "signal": signal, "_family": family})
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
    names["_kill"]([p.pid])
    assert p.wait(timeout=10) == -signal.SIGKILL
    assert seen[-1].startswith("T")


def test_the_launchers_git_is_not_taken_from_a_folder_the_user_names(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_EXEC_PATH", str(tmp_path))
    monkeypatch.delenv("DEVELOPER_DIR", raising=False)
    for name in ("CHOSEN", "XCODE", "TOOLS"):  # the tools are in no folder srcly knows, so it would ask the launcher
        monkeypatch.setattr(git_program, name, str(tmp_path / "none"))
    (tmp_path / "git").write_text("#!/bin/sh\n")
    (tmp_path / "git").chmod(0o755)
    monkeypatch.setattr(git_program.shutil, "which", lambda name: "/usr/bin/git")
    git.cache_clear()
    try:
        assert git() == "git"
    finally:
        git.cache_clear()
