"""The restart command a tab shows when its server goes away: rebuilt from the launch, port pinned."""

import os
import shlex
import shutil
import stat
import sys

import pytest
from fastapi.testclient import TestClient

from app import run
from app.main import app
from app.services import server_info


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(server_info, "_launch", None)
    for name in list(os.environ):
        if name.startswith("SRCLY_"):
            monkeypatch.delenv(name, raising=False)


def _fake_srcly(tmp_path, folder="bin"):
    exe = tmp_path / folder / "srcly"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return exe


def test_cli_launch_keeps_the_executable_when_uv_only_adds_it_to_the_server_path(tmp_path, monkeypatch):
    exe = _fake_srcly(tmp_path, "user's project/.venv/bin")
    monkeypatch.setenv("PATH", f"{exe.parent}{os.pathsep}{os.environ['PATH']}")
    server_info.record_cli_launch(target="/repos/my app", host="127.0.0.1", port=8876, argv=[str(exe)])

    r = TestClient(app).get("/api/server-info").json()["restart"]

    # Outside uv run, the terminal has no srcly on PATH.
    monkeypatch.setenv("PATH", "/usr/bin")
    assert r["kind"] == "srcly"
    launcher, *args = shlex.split(r["command"])
    assert shutil.which(launcher) == str(exe.resolve())
    assert args == ["/repos/my app", "--port", "8876", "--no-open"]
    assert "8876" in r["basis"]


def test_relative_launcher_is_resolved_before_changing_to_the_repo(tmp_path, monkeypatch):
    exe = _fake_srcly(tmp_path, "checkout/.venv/bin")
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.setattr(sys, "argv", [str(exe.relative_to(tmp_path))])
    monkeypatch.setattr(run.uvicorn, "run", lambda *args, **kwargs: None)
    run.main([str(repo), "--host", "0.0.0.0", "--port", "9000", "--no-open"])

    words = shlex.split(server_info.restart_command(port=9000)["command"])

    assert words[0] == os.path.realpath(exe)
    assert words[-3:] == ["--host", "0.0.0.0", "--no-open"]


def test_uvx_pins_the_running_version(tmp_path, monkeypatch):
    exe = _fake_srcly(tmp_path, ".cache/uv/archive-v0/abc123/bin")
    monkeypatch.setattr(server_info, "_srcly_version", lambda: "1.24.0")
    server_info.record_cli_launch(target="/r", host="127.0.0.1", port=8876, argv=[str(exe)])

    assert server_info.restart_command(port=8876)["command"].startswith("uvx srcly@1.24.0 /r --port 8876")


def test_srcly_settings_carry_over_and_credentials_do_not(tmp_path, monkeypatch):
    exe = _fake_srcly(tmp_path)
    monkeypatch.setenv("SRCLY_CACHE_DIR", "/tmp/a cache")
    monkeypatch.setenv("SRCLY_API_TOKEN", "do-not-print")
    server_info.record_cli_launch(target="/r", host="127.0.0.1", port=1, argv=[str(exe)])

    command = server_info.restart_command(port=1)["command"]

    assert "SRCLY_CACHE_DIR='/tmp/a cache'" in command
    assert "do-not-print" not in command and "SRCLY_API_TOKEN" not in command


def test_dev_server_repeats_the_script_on_the_same_port(monkeypatch):
    monkeypatch.setenv("SRCLY_DEV_LAUNCHER", "scripts/dev-server.sh api")
    monkeypatch.setenv("SRCLY_DEV_ROOT", "/repos/srcly")
    monkeypatch.setenv("SRCLY_ENGINE_DEV", "1")

    r = server_info.restart_command(port=18741)

    assert r["kind"] == "dev-server"
    assert r["command"] == "cd /repos/srcly && SRCLY_API_PORT=18741 bash scripts/dev-server.sh api"


def test_route_reports_version_and_restart():
    body = TestClient(app).get("/api/server-info").json()

    assert body["version"] and body["pid"] == os.getpid()
    assert body["restart"]["command"]
    assert "client_build" in body
