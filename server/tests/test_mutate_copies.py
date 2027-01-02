"""srcly mutate's scratch copies: a clone is the copy the bytes would give, and a run says the same with either."""

import json
import os
import stat
import subprocess
import sys
import time

import pytest

from app.services.mutate import command, copies, reaper

mac = pytest.mark.skipif(sys.platform != "darwin", reason="srcly clones on macOS only")
PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
WEEK_AGO = time.time() - 7 * 86400


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A Git checkout with one of each thing a copy holds."""
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("SRCLY_MUTATE_COPY", raising=False)
    top = tmp_path / "library"
    (top / "loans").mkdir(parents=True)
    (top / "loans" / "fees.py").write_text("def fee(days):\n    if days > 14:\n        return days * 2\n    return 0\n")
    (top / "loans" / "__init__.py").write_text("")
    (top / "test_fees.py").write_text(
        "from loans.fees import fee\n\n\ndef test_late():\n    assert fee(20) == 40\n\n\ndef test_early():\n    assert fee(3) == 0\n")
    (top / "run.sh").write_text("#!/bin/sh\n")
    (top / "run.sh").chmod(0o755)
    (top / "ledger.txt").write_text("read only\n")
    (top / "ledger.txt").chmod(0o444)
    (top / ".gitignore").write_text(".env.test\nnode_modules/\nvenv/\n.cache/\n")
    (top / ".env.test").write_text("SHELF=3\n")
    (top / "fees").symlink_to("loans/fees.py")
    (top / "shelf").symlink_to(top / "loans")  # names the checkout by its absolute path
    (top / "node_modules" / "@shelf" / "labels").mkdir(parents=True)
    (top / "node_modules" / "cards").mkdir()
    for venv in ("venv", ".cache/envs/py"):  # the second is found only when a path names it
        (top / venv / "bin").mkdir(parents=True)
        (top / venv / "pyvenv.cfg").write_text("home = /usr/bin\n")
    subprocess.run(["git", "init", "-q"], cwd=top, check=True)
    subprocess.run(["git", "add", "-A"], cwd=top, check=True)
    for p in top.rglob("*.py"):
        os.utime(p, (WEEK_AGO, WEEK_AGO))
    return top.resolve()


def tree(root):
    """Each path in a copy: its kind, mode and bytes or target, with the copy's own path taken out."""
    out = {}
    for at, folders, files in os.walk(root):
        for name in (*folders, *files):
            p = os.path.join(at, name)
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                what = os.readlink(p).replace(str(root), "<copy>")
            else:
                what = open(p, "rb").read() if stat.S_ISREG(st.st_mode) else None
            out[os.path.relpath(p, root)] = (stat.filemode(st.st_mode), what)
    return out


def by_bytes(library, dest, monkeypatch, named):
    with monkeypatch.context() as m:
        m.setenv("SRCLY_MUTATE_COPY", "bytes")
        command.copy_checkout(library, dest)
        command.link_named_venvs(library, dest, named)
    return tree(dest)


def test_every_way_to_copy_gives_the_same_tree(library, tmp_path, monkeypatch):
    named = {"VIRTUAL_ENV": str(library / ".cache/envs/py")}
    want = by_bytes(library, tmp_path / "bytes", monkeypatch, named)
    assert want["shelf"][1] == "<copy>/loans" and want["run.sh"][0] == "-rwxr-xr-x" and ".cache/envs/py/bin" in want
    first = tmp_path / "first"
    command.copy_checkout(library, first)
    command.link_named_venvs(library, first, named)
    assert tree(first) == want
    spare = copies.Spare(first, tmp_path / "spare")
    assert spare.ok == (sys.platform == "darwin")
    if spare.ok:
        assert 0 < spare.secs < 30
        (first / "loans" / "fees.py").write_text("broken")  # a mutant in the run's own copy reaches no later one
        for name in ("second", "third"):
            assert spare.another(tmp_path / name)
            assert tree(tmp_path / name) == want
        assert (tmp_path / "third" / "shelf").resolve() == (tmp_path / "third" / "loans").resolve()


@mac
def test_a_clone_is_new_and_a_write_to_it_stays_in_it(library, tmp_path):
    command.copy_checkout(library, tmp_path / "copy")
    source, copied = library / "loans" / "fees.py", tmp_path / "copy" / "loans" / "fees.py"
    assert copied.stat().st_mtime > time.time() - 3600  # macOS empties its temp folder of old files
    before = source.read_bytes()
    with open(copied, "r+b") as f:
        f.write(b"XXX")
    assert source.read_bytes() == before and source.stat().st_mtime == pytest.approx(WEEK_AGO, abs=1)


@mac
def test_a_locked_file_is_copied_without_its_lock(library, tmp_path):
    locked = library / "loans" / "fees.py"
    os.chflags(locked, stat.UF_IMMUTABLE)
    try:
        command.copy_checkout(library, tmp_path / "copy")
    finally:
        os.chflags(locked, 0)
    (tmp_path / "copy" / "loans" / "fees.py").write_text("a mutant")


def test_where_nothing_can_be_cloned_the_bytes_are_copied(library, tmp_path, monkeypatch):
    want = by_bytes(library, tmp_path / "bytes", monkeypatch, {})
    monkeypatch.setattr(copies, "_call", lambda *a: -1)  # another volume, or a file system with no clones
    command.copy_checkout(library, tmp_path / "copy")
    assert tree(tmp_path / "copy") == want
    spare = copies.Spare(tmp_path / "copy", tmp_path / "spare")
    assert not spare.another(tmp_path / "next") and not (tmp_path / "next").exists()


def test_a_run_gives_the_same_rows_with_clones_and_with_bytes(library, monkeypatch, capsys):
    monkeypatch.chdir(library)
    made = []
    another = copies.Spare.another
    monkeypatch.setattr(copies.Spare, "another", lambda self, dest: made.append(another(self, dest)) or made[-1])

    def rows(how):
        monkeypatch.setenv("SRCLY_MUTATE_COPY", how)
        command.run("loans/fees.py:fee", PYTEST, tests=["test_fees.py"], jobs=3, fmt="json")
        res = json.loads(capsys.readouterr().out)
        return [(r["kind"], r["id"], r["outcome"], r.get("failed"), r.get("tests_run")) for r in res["rows"]], res["counts"]

    cloned = rows("")
    assert cloned[1]["survived"] >= 2  # so more than one copy ran cold
    assert made and all(m == (sys.platform == "darwin") for m in made)
    made.clear()
    assert rows("bytes") == cloned and not any(made)


def test_a_run_leaves_no_copy(tmp_path):
    for name in ("repo", "repo-1", "spare"):
        (tmp_path / "run" / name / "deep" / "er").mkdir(parents=True)
        (tmp_path / "run" / name / "deep" / "er" / "f").write_text("x")
    (tmp_path / "run" / "repo-1" / "deep").chmod(0o500)  # a test made it read-only
    reaper.remove(str(tmp_path / "run"))
    assert not (tmp_path / "run").exists()
