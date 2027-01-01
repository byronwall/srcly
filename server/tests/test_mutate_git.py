"""srcly mutate starts git itself, not macOS's launcher for it, when that is the git on PATH."""

import os
import shutil
import subprocess
import sys

import pytest

from app.services.mutate import git_program


@pytest.fixture(autouse=True)
def _forget():
    git_program.git.cache_clear()
    yield
    git_program.git.cache_clear()


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    """A launcher that says where the real git is, and counts how often it starts."""
    (tmp_path / "bin").mkdir()
    file = tmp_path / "bin" / "git"
    file.write_text(f"#!/bin/sh\necho started >> {tmp_path}/starts\necho {tmp_path}/core\n")
    file.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(git_program, "LAUNCHER", str(file))
    monkeypatch.setattr(git_program, "CHOSEN", str(tmp_path / "chosen"))
    monkeypatch.setattr(git_program, "XCODE", str(tmp_path / "Xcode.app"))
    monkeypatch.setattr(git_program, "TOOLS", str(tmp_path / "default"))
    monkeypatch.delenv("DEVELOPER_DIR", raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    return tmp_path


@pytest.mark.parametrize("by", ["link", "variable", "default"])
def test_git_in_the_chosen_tools_starts_no_launcher(launcher, monkeypatch, by):
    tools = launcher / ("default" if by == "default" else "tools") / "usr" / "bin"
    tools.mkdir(parents=True)
    (tools / "git").write_text("#!/bin/sh\n")
    (tools / "git").chmod(0o755)
    if by == "link":
        (launcher / "chosen").symlink_to(launcher / "tools")
    elif by == "variable":
        monkeypatch.setenv("DEVELOPER_DIR", str(launcher / "tools"))
    assert git_program.git() == str(tools / "git") and not (launcher / "starts").exists()


def test_the_launcher_is_asked_once(launcher):
    (launcher / "core").mkdir()
    (launcher / "core" / "git").write_text("#!/bin/sh\n")
    (launcher / "core" / "git").chmod(0o755)
    assert {git_program.git() for _ in range(5)} == {str(launcher / "core" / "git")}
    assert (launcher / "starts").read_text() == "started\n"


def test_a_launcher_with_no_git_behind_it_is_used_as_it_is(launcher):
    assert git_program.git() == "git"


def test_another_git_on_path_is_used_as_it_is(launcher, monkeypatch):
    monkeypatch.setattr(git_program, "LAUNCHER", "/usr/bin/git")
    assert git_program.git() == "git" and not (launcher / "starts").exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_it_is_the_same_git():
    def version(git):
        return subprocess.run([git, "--version"], capture_output=True, text=True, check=True).stdout.split(" (")[0].strip()

    assert version(git_program.git()) == version("git")
