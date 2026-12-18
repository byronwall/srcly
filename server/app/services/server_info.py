"""
What a browser tab needs to know about the server it talks to, fetched while the server is up so the tab can
still explain itself after the server goes away: its version, its client build, and the command that starts
it again the way it runs now.

The restart command is rebuilt from this process's own launch, never guessed. The port is always pinned:
an open tab can only reconnect to the origin it came from, and `srcly` alone picks a random free port.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.services.cache import _srcly_version

# Set by `srcly` (app/run.py) before it serves; absent when uvicorn runs the app directly.
_launch: Optional[Dict[str, Any]] = None
# The folder the process started in, before `srcly` changes into the analyzed repo.
_start_cwd = os.getcwd()
_started_at = time.time()

# Environment that changes how srcly runs. Values whose names look like credentials are never repeated.
_ENV_PREFIX = "SRCLY_"
_SECRET_NAME = re.compile(r"TOKEN|KEY|SECRET|PASSWORD|CREDENTIAL", re.IGNORECASE)
# Set by scripts/dev-server.sh; the restart command repeats the script, not the uvicorn line it execs.
_DEV_LAUNCHER = "SRCLY_DEV_LAUNCHER"
_DEV_ROOT = "SRCLY_DEV_ROOT"
_DEV_ONLY_ENV = {_DEV_LAUNCHER, _DEV_ROOT, "SRCLY_ENGINE_DEV"}
# Read by the Vite client, never by the server: repeating it would only lengthen the command.
_CLIENT_ENV = {"SRCLY_CLIENT_PORT"}


def record_cli_launch(*, target: str, host: str, port: int, argv: List[str]) -> None:
    """`srcly` calls this once it has resolved the repo, host and port it will serve."""
    global _launch
    _launch = {"target": target, "host": host, "port": port, "argv": list(argv)}


def _env_assignments(skip: set[str]) -> List[str]:
    out = []
    for name in sorted(os.environ):
        if not name.startswith(_ENV_PREFIX) or name in skip or _SECRET_NAME.search(name):
            continue
        out.append(f"{name}={shlex.quote(os.environ[name])}")
    return out


def _is_uvx(executable: str) -> bool:
    # uvx runs tools from a throwaway environment in uv's cache (…/uv/archive-v0/<hash>/bin/srcly).
    return "/archive-v" in executable or f"{os.sep}uv{os.sep}cache" in executable


def _srcly_executable(argv0: str) -> tuple[str, str]:
    """How to name the srcly that is running now, and why that name is right."""
    resolved = os.path.realpath(argv0) if argv0 else ""
    version = _srcly_version()
    if _is_uvx(resolved):
        return f"uvx srcly@{version}", f"uvx ran srcly {version}, so the command pins that version."
    on_path = shutil.which("srcly")
    if on_path and resolved and os.path.realpath(on_path) == resolved:
        return "srcly", f"The srcly on your PATH is the one that was running ({version})."
    if resolved:
        return shlex.quote(resolved), f"The srcly that was running ({version}) is not the one on your PATH, so the command names it."
    return "srcly", f"Srcly {version}."


def restart_command(port: Optional[int] = None) -> Dict[str, Any]:
    """The command that starts this server again on the same origin, with how it was worked out."""
    if os.environ.get(_DEV_LAUNCHER):
        root = os.environ.get(_DEV_ROOT) or str(Path(__file__).resolve().parents[3])
        env = _env_assignments(_DEV_ONLY_ENV | _CLIENT_ENV | {"SRCLY_API_PORT"})
        if port:
            env.append(f"SRCLY_API_PORT={port}")
        cmd = " ".join([f"cd {shlex.quote(root)} &&", *env, "bash", os.environ[_DEV_LAUNCHER]])
        return {"kind": "dev-server", "command": cmd, "basis": "scripts/dev-server.sh in this checkout started it, on this port."}

    if _launch is not None:
        exe, why = _srcly_executable(_launch["argv"][0] if _launch["argv"] else "")
        parts = [*_env_assignments(_CLIENT_ENV), exe, shlex.quote(_launch["target"]), "--port", str(_launch["port"])]
        if _launch["host"] != "127.0.0.1":
            parts += ["--host", shlex.quote(_launch["host"])]
        # The open tab reconnects by itself; a new tab would scan the repo again beside it.
        parts.append("--no-open")
        return {
            "kind": "srcly",
            "command": " ".join(parts),
            "basis": f"{why} Same repo, and port {_launch['port']} so this tab reconnects by itself.",
        }

    # Run some other way (uvicorn directly, a test harness): repeat its own command line where it started.
    argv0 = sys.argv[0] if sys.argv else ""
    if os.path.basename(argv0) == "uvicorn":
        argv = list(sys.argv)
    elif argv0.endswith(os.path.join("uvicorn", "__main__.py")):
        argv = [sys.executable, "-m", "uvicorn", *sys.argv[1:]]
    else:
        argv = [sys.executable, *sys.argv]
    cmd = " ".join([f"cd {shlex.quote(_start_cwd)} &&", *_env_assignments(_CLIENT_ENV), shlex.join(argv)])
    return {"kind": "process", "command": cmd, "basis": "The server's own command line, run in the folder it started in."}


def _client_build(static_dir: Optional[str]) -> Optional[str]:
    """The entry script the served index.html loads (`assets/index-<hash>.js`): changes on every client build."""
    if not static_dir:
        return None
    try:
        html = (Path(static_dir) / "index.html").read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r'src="/?(assets/index-[^"]+\.js)"', html)
    return m.group(1) if m else None


def server_info(static_dir: Optional[str], host: Optional[str], port: Optional[int]) -> Dict[str, Any]:
    return {
        "version": _srcly_version(),
        "listen": f"{host}:{port}" if host and port else None,
        "pid": os.getpid(),
        "started_at": _started_at,
        "client_build": _client_build(static_dir),
        "restart": restart_command(port),
    }
