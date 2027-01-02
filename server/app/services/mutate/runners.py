"""
Runners: run the listed tests once against what is on disk in the copy, and name the outcome.

- ``Cold`` runs the user's command (tests appended) as a new process group, and is the only runner for
  ``node --test`` and ``bun test``; a timeout kills the group and
  every descendant that left it (``reaper.tree``), because a test pool's workers and a test's helpers outlive their
  parent and keep spinning.
- ``WarmVitest`` keeps one Vitest loaded (``warm_vitest.mjs``); 0.04–0.09 s per mutant against
  0.8–1.8 s cold on Visual Notes.
- ``WarmSession`` is one collected pytest session (``warm_pytest.py``) that forks a child per mutant and swaps
  the mutated functions' code objects in memory: only the tests that ran the mutated lines, up to ``jobs`` at once.

A run returns ``(outcome, why, passed)``: outcome is killed, survived, timeout, crashed (the test process died from a
signal, or ended with no result: the runner's ``crash`` says how), not-run (the disk filled up) or not-a-kill. Each runner's
``failed`` then names the tests that failed, for every runner: a kill names its tests.
A warm runner that times out is killed; it starts again on the next run, which comes after the
mutant is off the disk.
"""

from __future__ import annotations

import collections
import itertools
import json
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable

from app.services.mutate.reaper import clear, kill_strays, left_group, tree

HERE = Path(__file__).resolve().parent
PLUGIN = HERE / "pytest_plugin"  # srcly_ran: the test files pytest selected
FAIL_LINE = re.compile(r"^\s*(?:not ok\b.*|FAIL(?:ED)?\b.*|✖.*|×.*)$", re.M)


# The copy's node_modules and .venv are links to the checkout's, so an install in the copy writes the
# checkout. UV_NO_SYNC: `uv run` must not sync the project into the linked .venv. pnpm 11 checks the
# deps before `pnpm exec` and `pnpm <bin>` and installs when they look out of date; under CI=1 they always
# do (CI changes enableGlobalVirtualStore), and the install re-points every link into the copy (#692).
# npm exec, npx and node install nothing into node_modules.
NO_INSTALL = {"UV_NO_SYNC": "1", "pnpm_config_verify_deps_before_run": "false"}


class Checkout:
    """
    Where a path lands in the checkout ``top``, by any spelling: through a link (``/var`` for ``/private/var``, a
    link to a package folder), a ``..``, or the checkout's own folder spelled another way (case on macOS, a
    firmlink or bind mount), found by file identity. srcly's one test of "this path is in the checkout" (#738).
    """

    def __init__(self, top: Path):
        self.top = top.resolve()
        self.here = self.top.stat()
        self.seen: dict[Path, Path | None] = {}

    def _rel(self, folder: Path) -> Path | None:
        if folder not in self.seen:
            real = folder.resolve()
            self.seen[folder] = real.relative_to(self.top) if real.is_relative_to(self.top) else next(
                (real.relative_to(a) for a in (real, *real.parents) if self._same(a)), None)
        return self.seen[folder]

    def _same(self, folder: Path) -> bool:
        try:
            return os.path.samestat(folder.stat(), self.here)
        except OSError:
            return False

    def place(self, path: str) -> Path | None:
        """
        ``path`` relative to the checkout's root, or None when it is not in the checkout. The first folder of
        ``path`` that resolves into the checkout decides, and the names after it are kept, not resolved: a
        ``.venv/bin/python`` that links to ``/usr/bin/python3`` is still the venv's. A ``..`` is resolved first.
        """
        parts = Path(path).parts
        start = max((i for i, s in enumerate(parts) if s == ".."), default=0)
        for i in range(start, len(parts)):
            if (rel := self._rel(Path(*parts[: i + 1]))) is not None:
                return rel.joinpath(*parts[i + 1 :])
        return None


def to_copy(top: Path, copy: Path) -> Callable[[str], str]:
    """Maps one environment value as ``copy_env`` says: its paths into ``top`` name the same place in ``copy``."""
    where = Checkout(top)

    def moved(part: str) -> str:
        if not os.path.isabs(part) or (rel := where.place(part)) is None:
            return part
        new = copy / rel
        # The slashes it starts with stay: `sqlite:////<checkout>/test.db` is a URL with an absolute path (#828).
        lead = "/" * (len(part) - len(part.lstrip("/")) - 1)
        return lead + str(new) if os.path.lexists(new) or not os.path.lexists(part) else part

    return lambda value: os.pathsep.join(map(moved, value.split(os.pathsep)))


def copy_env(top: Path, copy: Path) -> dict[str, str]:
    """
    srcly's environment, with each path that names a place in the checkout ``top`` (a whole value, or one
    entry of a list such as ``PATH``) naming the same place in ``copy``. ``VIRTUAL_ENV``, ``CONDA_PREFIX`` or
    ``UV_PROJECT_ENVIRONMENT`` naming the checkout's venv let ``uv run --active`` recreate it there (#728).
    A path counts when ``Checkout.place`` puts it in the checkout. An ignored venv by any name (direnv's
    ``.direnv/python-3.x``, #732) and any venv a path names at any depth (#739) is in the copy as a folder of links
    (``command.copy_checkout``, ``command.link_named_venvs``). A place the checkout has and the copy does not
    (another ignored folder) keeps its checkout path: the tests may need it, and there is no copy of it to name.
    ``FLOOR_VAR`` is for srcly, not for the tests: another floor must not change what they can read (``--resume``).
    """
    moved = to_copy(top, copy)
    return {k: moved(v) for k, v in os.environ.items() if k != FLOOR_VAR}


FLOOR_VAR = "SRCLY_MUTATE_MIN_FREE_MB"  # how much disk must stay free (lifecycle.disk_floor)


def env_words(cmd: list[str]) -> int:
    """How many words of ``cmd`` are a leading ``env A=b C=d``: 0 when it does not start with ``env``."""
    if not cmd or Path(cmd[0]).name != "env":
        return 0
    i = 1
    while i < len(cmd) and "=" in cmd[i] and not cmd[i].startswith("-"):
        i += 1
    return i


def env_pairs(cmd: list[str]) -> list[tuple[str, str]]:
    """The ``(KEY, value)`` of each leading ``env KEY=value`` word of ``cmd``."""
    return [tuple(w.split("=", 1)) for w in cmd[1 : env_words(cmd)]]


def copy_cmd(top: Path, copy: Path, cmd: list[str]) -> list[str]:
    """
    The test command, with each path that names the checkout mapped as ``copy_env`` maps srcly's environment: the
    value of each leading ``env KEY=value`` word (``env UV_PROJECT_ENVIRONMENT=<checkout>/.venv uv run pytest`` let
    uv recreate the checkout's venv, #733), and each later word that is a path or ends in ``=<path>``
    (``uv run --project <checkout>`` recreated the checkout's venv, #765; ``vitest --config <checkout>/vitest.config.ts``
    tested the checkout, #798). A package script's leading ``A=b`` words become such words (``expand_script``).
    """
    moved = to_copy(top, copy)
    n = env_words(cmd)
    out = [f"{k}={moved(v)}" for k, v in env_pairs(cmd)]
    for w in cmd[n:]:
        k, eq, v = w.partition("=")
        out.append(f"{k}={moved(v)}" if eq and k.startswith("-") else moved(w))
    return cmd[:1] + out if n else out


def _env(cwd: Path, base: dict[str, str]) -> dict[str, str]:
    # CI: no watch mode. No bytecode: a cached .pyc could stand in for a same-size mutant.
    # PYTHONPATH: the copy's folder (and its src/) before an editable install that points at the checkout.
    paths = [str(p) for p in (cwd, cwd / "src") if p.is_dir()]
    if base.get("PYTHONPATH"):
        paths.append(base["PYTHONPATH"])
    paths.append(str(PLUGIN))
    # SRCLY_MAX_ANALYSIS_WORKERS: srcly's own scan pool is cpu-1 processes; with `--jobs` test runs at once that
    # was jobs x (cpu-1) Python processes and swapped an 18 GB Mac. One worker per job; an explicit value stays.
    # PYTEST_CURRENT_TEST: only the tests' own pytest may say that a test runs (``mutants.control_in_tests``).
    base = {k: v for k, v in base.items() if k != "PYTEST_CURRENT_TEST"}
    return {"SRCLY_MAX_ANALYSIS_WORKERS": "1", **base, "CI": "1", "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": os.pathsep.join(paths), **NO_INSTALL}


# Set by the run's lifecycle: told each test process group srcly starts (True) and kills (False), so the reaper can kill
# what is left when srcly itself is killed (#800).
on_group: Callable[[int, bool], None] | None = None
# The run's scratch folder, set by its lifecycle. Each copy of the checkout is a folder in it.
scratch: Path | None = None
# The folder for the test processes' temp folders, and the free bytes under which the run stops, set with it.
temp: Path | None = None
floor = 0
# While the tests run with nothing changed: when, on the monotonic clock, the run's time budget ends them.
until: float | None = None
_temps = itertools.count(1)


class OverBudget(Exception):
    """The time budget ended the tests that ran with nothing changed."""


def over() -> bool:
    return until is not None and time.monotonic() >= until


def low_disk() -> bool:
    return bool(scratch and floor) and shutil.disk_usage(scratch).free < floor


def disk_why() -> str:
    return f"the disk had less than {floor / 1e6:,.0f} MB free"


def _sweep(cwd: Path) -> None:
    """
    Kill what a test in ``cwd``'s copy left behind that its process group does not hold (``reaper.strays``). One copy,
    not the whole scratch folder: a test that runs beside this one, in another copy, keeps its own daemons.
    """
    if scratch is not None and cwd.is_relative_to(scratch) and cwd != scratch:
        kill_strays(str(scratch / cwd.relative_to(scratch).parts[0]), os.getpid())


def _started(p: subprocess.Popen, cwd: Path) -> subprocess.Popen:
    p.srcly_cwd = cwd
    if on_group is not None:
        on_group(p.pid, True)
    return p


def _kill(p: subprocess.Popen | None) -> None:
    """
    SIGTERM the process group and every descendant that left it (``reaper.tree``), then SIGKILL them. The pytest fork
    server also kills its child's own group on SIGTERM. A test process that has ended can leave processes in its group
    (``reaper.left_group``) and, orphaned in other groups, in its copy (``reaper.strays``): they die too.
    """
    if p is None:
        return
    ended = p.poll() is not None
    extra = left_group(p.pid) if ended else tree(p.pid) - {p.pid}
    if extra is not None:
        for sig, wait in ((signal.SIGTERM, 2), (signal.SIGKILL, None)):
            try:
                os.killpg(p.pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
            for pid in extra:
                try:
                    os.kill(pid, sig)
                except (ProcessLookupError, PermissionError):
                    pass
            if wait:
                try:
                    p.wait(timeout=wait)
                except subprocess.TimeoutExpired:
                    pass
        p.wait()
    _sweep(p.srcly_cwd)
    if on_group is not None:
        on_group(p.pid, False)


def _short(text: str, n: int = 160) -> str:
    return " ".join(text.split())[:n]


def vitest_flags(cmd: list[str]) -> list[str]:
    """Words after `vitest` other than `run`: the warm worker reads none of them, so they need the cold runner."""
    names = [Path(c).name for c in cmd]
    return [w for w in cmd[names.index("vitest") + 1 :] if w != "run"] if "vitest" in names else []


def bun_runtime(cmd: list[str]) -> bool:
    """True when the command runs Vitest on Bun (``bunx --bun vitest``): the warm Vitest worker runs on Node."""
    found = runner_of(cmd)
    return bool(found) and found[0] == "vitest" and "--bun" in cmd[: found[1]]


def bun_paths(tests: list[str]) -> list[str]:
    """
    Test files as ``bun test`` reads them as files: a bare word is a substring filter on every test path
    (``a.test.ts`` also runs ``lib/a.test.ts``), so each relative path starts with ``./``.
    """
    return [t if t.startswith(("/", "./", "../")) else f"./{t}" for t in tests]


def expand_script(cmd: list[str], cwd: Path) -> list[str]:
    """
    A package script that is one plain command runs as that command, so srcly can read what it runs:
    ``pnpm test``, ``pnpm run <name>`` or ``pnpm <name>`` becomes ``pnpm exec <script>``, and ``npm test`` or
    ``npm run <name>`` becomes ``npm exec -- <script>``, and ``bun run <name>`` becomes ``bunx <script>`` (a script
    that starts with ``bun`` or ``bunx`` runs as it is). Leading ``A=b`` words become ``env A=b``. A script with
    shell syntax stays as it is; srcly then refuses it as a command it does not parse.
    """
    pre = cmd[:1] if cmd and Path(cmd[0]).name == "corepack" else []
    whole, cmd = cmd, cmd[len(pre) :]
    if len(cmd) < 2:
        return whole
    pm = Path(cmd[0]).name
    if pm == "pnpm":
        rest, run = (cmd[2:] if cmd[1] == "run" else cmd[1:]), [cmd[0], "exec"]
    elif pm == "npm" and cmd[1] in ("test", "run"):
        rest, run = (cmd[2:] if cmd[1] == "run" else cmd[1:]), [cmd[0], "exec", "--"]
        if rest[1:2] == ["--"]:  # npm's own separator before the script's arguments
            rest = rest[:1] + rest[2:]
    elif pm == "bun" and cmd[1] == "run":  # `bun test` is Bun's test runner, never the package's test script
        rest, run = cmd[2:], ["bunx"]
    else:
        return whole
    if not rest:
        return whole
    try:
        script = json.loads((cwd / "package.json").read_text()).get("scripts", {}).get(rest[0])
    except (OSError, ValueError, AttributeError):
        return whole
    if not isinstance(script, str) or any(c in script for c in "&|;$<>`(){}"):
        return whole
    words = shlex.split(script)
    n = next((i for i, w in enumerate(words) if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", w)), len(words))
    if n == len(words):
        return whole
    if Path(words[n]).name in ("bun", "bunx") and run == ["bunx"]:
        run = []  # a Bun script that runs `bun test` or `bunx vitest` runs as it is
    return [*(["env", *words[:n]] if n else []), *pre, *run, *words[n:], *rest[1:]]


# Flags whose next word is a value, not a test path (Vitest, pytest and node).
VALUE_FLAGS = {
    "-c", "--config", "-r", "--root", "--reporter", "--outputFile", "--environment", "--pool", "--mode",
    "--maxWorkers", "--minWorkers", "--testTimeout", "--hookTimeout", "--retry", "--bail",
    "-p", "-o", "-W", "-n", "--rootdir", "--confcutdir", "--basetemp", "--tb", "--maxfail", "--durations",
    "--timeout", "--import-mode", "--log-level",
    "--import", "--require", "--loader", "--experimental-loader", "--conditions", "-C", "--env-file", "--input-type",
    "--test-reporter", "--test-reporter-destination", "--test-concurrency", "--test-timeout",
    "--preload", "--reporter-outfile", "--rerun-each", "--coverage-dir", "--coverage-reporter", "--max-concurrency",
    "--seed", "--tsconfig-override",
}
# Flags that pick tests. srcly owns the test list, so a command that picks its own is refused.
PICK_FLAGS = {
    "vitest": {"-t", "--testNamePattern", "--test-name-pattern", "--exclude", "--dir", "--project", "--shard", "--changed",
               "--related"},
    "pytest": {"-k", "-m", "--deselect", "--ignore", "--ignore-glob", "--lf", "--last-failed", "--sw", "--stepwise", "--pyargs"},
    "node": {"--test-name-pattern", "--test-skip-pattern", "--test-only", "--test-shard"},
    "bun": {"-t", "--test-name-pattern", "--only", "--todo", "--path-ignore-patterns"},
}
PACKAGE_MANAGERS = {"pnpm", "npm", "yarn", "bun"}
# `uv run` flags whose next word is a value. `--directory` is not read: uv would run the tests in another
# folder from the one srcly's paths are relative to.
UV_VALUE_FLAGS = {"--python", "-p", "--with", "--with-editable", "--with-requirements", "--group", "--extra", "--package",
                  "--project", "--env-file", "--index", "--default-index"}


def _runner_start(cmd: list[str]) -> int:
    """The index of the runner's own program, after ``env``, a package manager or ``uv run``; past the end when srcly reads none."""
    i = env_words(cmd)
    if i < len(cmd) and Path(cmd[i]).name == "corepack":
        i += 1
    tool = Path(cmd[i]).name if i < len(cmd) else ""
    if tool == "pnpm":
        i += 1 + (cmd[i + 1 : i + 2] == ["exec"])
    elif tool == "npm" and cmd[i + 1 : i + 2] == ["exec"]:
        i += 2 + (cmd[i + 2 : i + 3] == ["--"])
    elif tool in ("npx", "bunx") or (tool == "uv" and cmd[i + 1 : i + 2] == ["run"]):
        i += 1 + (tool == "uv")
        while i < len(cmd) and cmd[i].startswith("-"):
            if cmd[i].split("=", 1)[0] == "--directory":
                return len(cmd)
            i += 1 + (tool == "uv" and cmd[i] in UV_VALUE_FLAGS)
    return i


def _python_pytest(cmd: list[str], i: int) -> tuple[int, str] | None:
    """The index of pytest and the first Python option srcly cannot run, if any."""
    if i >= len(cmd) or not Path(cmd[i]).name.startswith("python"):
        return None
    i += 1
    refused = ""
    while i < len(cmd) and cmd[i].startswith("-"):
        word = cmd[i]
        if word == "-m":
            return (i + 1, refused) if cmd[i + 1 : i + 2] == ["pytest"] else None
        if word in ("-", "--") or word.startswith(("-c", "-m")):
            return None  # Python runs something other than pytest
        if word.startswith(("-W", "-X")):
            if word in ("-W", "-X"):
                i += 1
            value = word[2:] or (cmd[i] if i < len(cmd) else "")
            if word.startswith("-X") and value.startswith("pycache_prefix"):
                refused = refused or "-X pycache_prefix"
        elif word not in ("-B", "-b", "-bb", "-u", "-q", "-s"):
            refused = refused or word
            i += word == "--check-hash-based-pycs"
        i += 1
    return None


def pytest_python_option(cmd: list[str]) -> str:
    """The option of Python that keeps srcly from running this pytest command, or ''. ``-O``, say, removes the asserts."""
    found = _python_pytest(cmd, _runner_start(cmd))
    return found[1] if found else ""


def runner_of(cmd: list[str]) -> tuple[str, int] | None:
    """
    The runner srcly can read and the index of its word: ``vitest``, ``pytest`` (or ``python [options] -m pytest``),
    ``node --test`` or ``bun test`` (the index of ``test``), alone or after ``env A=b``, ``corepack``, ``pnpm [exec]``,
    ``npm exec [--]``, ``npx``, ``bunx`` or ``uv run``. None for any other command: srcly cannot tell which tests it
    runs. ``bun --cwd`` is not read, as ``uv run --directory`` is not: the tests would run in another folder.
    """
    i = _runner_start(cmd)
    if i >= len(cmd):
        return None
    name = Path(cmd[i]).name
    if name == "vitest":
        return "vitest", i
    if name in ("pytest", "py.test"):
        return "pytest", i
    if (python := _python_pytest(cmd, i)) and not python[1]:
        return "pytest", python[0]
    if name == "bun":
        j = i + 1
        while j < len(cmd) and cmd[j].startswith("-"):  # Bun's own flags (--smol, --bun) come before `test`
            if cmd[j].split("=", 1)[0] == "--cwd":
                return None
            j += 1
        return ("bun", j) if cmd[j : j + 1] == ["test"] else None
    if name == "node":
        j = i + 1
        while j < len(cmd) and cmd[j].startswith("-"):
            if cmd[j] == "--test":
                return "node", i
            j += 1 + (cmd[j] in VALUE_FLAGS)
    return None


def kind_of(cmd: list[str]) -> str:
    """vitest, pytest, node (``node --test``), bun (``bun test``) or other."""
    found = runner_of(cmd)
    return found[0] if found else "other"


def picks_tests(cmd: list[str]) -> list[str]:
    """
    The words with which a command srcly reads picks tests itself: a path, glob or name filter after the
    runner, a Vitest mode other than ``run`` (``vitest related``), ``--``, or a flag in ``PICK_FLAGS``.
    srcly appends its own list, so two lists would both pick.
    """
    kind, at = runner_of(cmd)
    picked, positional = [], 0
    for i in range(at + 1, len(cmd)):
        word = cmd[i]
        flag = word.split("=", 1)[0] if word.startswith("--") else word[:2]
        if word == "--" or flag in PICK_FLAGS[kind]:
            picked.append(word)
        elif not word.startswith("-") and cmd[i - 1] not in VALUE_FLAGS and cmd[i - 1] not in PICK_FLAGS[kind]:
            positional += 1
            # Vitest's mode comes first: `run` is the one that runs once; `related`, `watch` and filters pick.
            if not (kind == "vitest" and positional == 1 and word == "run"):
                picked.append(word)
    return picked


def script_folder(cmd: list[str], cwd: Path) -> bool:
    """
    True when a package script (``pnpm test``, ``npm run x``) would run from another folder: no
    package.json here, so the package manager runs it where one is, and srcly's paths point elsewhere.
    """
    if len(cmd) < 2 or Path(cmd[0]).name not in PACKAGE_MANAGERS or (cwd / "package.json").exists():
        return False
    if Path(cmd[0]).name == "bun" and cmd[1] != "run":
        return False  # `bun test` is Bun's test runner, not a script
    name = cmd[2] if cmd[1] == "run" and len(cmd) > 2 else cmd[1]
    for folder in cwd.parents:
        try:
            scripts = json.loads((folder / "package.json").read_text()).get("scripts", {})
        except (OSError, ValueError, AttributeError):
            continue
        return cmd[1] in ("run", "test") or name in scripts
    return False


def ran_plugin(cmd: list[str]) -> list[str]:
    """
    ``-p srcly_ran`` for a pytest command when the plugin will load from ``PYTHONPATH``: not when an ``env
    PYTHONPATH=`` word replaces srcly's, or ``python -I`` or ``-E`` ignores it. Then nothing checks the tests that ran.
    """
    found = runner_of(cmd)
    if found is None or found[0] != "pytest" or any(k == "PYTHONPATH" for k, _ in env_pairs(cmd)):
        return []
    if any(re.fullmatch(r"-[A-Za-z]*[IE][A-Za-z]*", w) for w in cmd[env_words(cmd) : _runner_start(cmd)]):
        return []
    return ["-p", "srcly_ran"]


def pytest_ran(file: Path) -> list[Path] | None:
    """The test files the plugin says had a test that ran, or None when it did not load (it writes no file)."""
    try:
        return sorted({Path(line) for line in file.read_text().splitlines() if line})
    except OSError:
        return None


def vitest_ran(report: dict | None) -> list[Path] | None:
    """
    The test files in a Vitest report with a test that passed or failed: Vitest's config include and exclude leave
    files out, and a file whose tests all skipped (``describe.skipIf``, ``it.todo``) ran none.
    """
    if report is None:
        return None
    return [Path(r["name"]) for r in report.get("testResults", []) if r.get("name")
            and any(a.get("status") in ("passed", "failed") for a in r.get("assertionResults", []))]


# --- outcomes ---------------------------------------------------------------------------------


def signal_of(code: int) -> str | None:
    """The signal an exit code names: ``-N`` for the process itself, ``128 + N`` through a wrapper (``uv run``, a shell)."""
    try:
        return signal.Signals(-code if code < 0 else code - 128).name if code < 0 or code > 128 else None
    except ValueError:
        return None


def crash_of(code: int, test: str, out: str) -> dict:
    """
    How a test process ended with no result: its exit code, the signal that names, the test it was in, and its last
    lines. Python's fault handler prints the deepest frame first, so its report is read from the top.
    """
    lines = [ln.rstrip()[:300] for ln in ANSI.sub("", out).splitlines() if ln.strip()]
    fatal = max((i for i, ln in enumerate(lines) if "Fatal Python error: " in ln), default=None)
    return {"signal": signal_of(code), "exit": code, "test": test or None,
            "output": lines[-8:] if fatal is None else lines[fatal : fatal + 8]}


def crash_text(crash: dict) -> str:
    how = f"died from {crash['signal']}" if crash["signal"] else f"ended with no result (exit {crash['exit']})"
    return f"the test process {how}" + (f" in {crash['test']}" if crash["test"] else "")


# Vitest's words for a worker process that died under it: it goes on, and fails the run with no failing test.
VITEST_DIED = re.compile(r"Worker exited unexpectedly|Worker (?:forks|threads) emitted error|Worker terminated due to")


def vitest_outcome(report: dict | None, code: int, out: str = "") -> tuple[str, str, int]:
    if report is None:
        return "crashed", f"no Vitest report (exit {code})", 0
    passed = report.get("numPassedTests", 0)
    if report.get("numFailedTests", 0):
        first = next(
            (a for r in report.get("testResults", []) for a in r.get("assertionResults", []) if a.get("status") == "failed"),
            {},
        )
        msg = (first.get("failureMessages") or [""])[0].strip().splitlines()
        name = first.get("fullName") or first.get("title", "")
        return "killed", f"{name}: {_short(msg[0]) if msg else ''}".strip(": "), passed
    if m := VITEST_DIED.search(f"{report.get('unhandledError') or ''}\n{out if code else ''}"):
        return "crashed", f"a Vitest worker died: {m.group(0)}", passed
    broken = [r for r in report.get("testResults", []) if r.get("status") == "failed"]
    if broken:
        return "not-a-kill", "a test file failed to load: " + _short(broken[0].get("message") or ""), passed
    if not report.get("numTotalTests"):
        return "not-a-kill", "no test ran", 0
    if report.get("unhandledErrors") or code:
        # Vitest fails the run on an error outside any test (an unhandled rejection): the suite catches it.
        why = _short(report.get("unhandledError") or f"exit {code}")
        return "killed", f"Vitest failed the run with every test passing: {why}", passed
    return "survived", f"{passed} tests passed", passed


# pytest's last line, such as ``1 failed, 2 passed, 1 xfailed in 0.05s``: a plugin can print after it.
PYTEST_SUMMARY = re.compile(r"^[= ]*(?=\d).*\b\d+ (?:passed|failed|xfailed|xpassed|skipped|errors?)\b.* in [\d.]+s\b")
ANSI = re.compile(r"\x1b\[[0-9;]*m")


ONLY_ONE = re.compile(r"=*\s*1 failed(, \d+ deselected)?(, \d+ warnings?)? in \d\S*s\b.*")


def only_one_ran(out: str) -> bool:
    """Whether pytest's last line counts one failed test and no other that started: a skipped one may have left something."""
    return bool(ONLY_ONE.fullmatch((out.strip().splitlines() or [""])[-1]))


def pytest_outcome(code: int, out: str) -> tuple[str, str, int]:
    """
    ``(outcome, why, passed)``. ``passed`` counts what the warm session counts as passed: also the expected failures
    (``xfail``) and the unexpected passes a non-strict ``xfail`` allows, which pytest's summary lists apart (#1331).
    """
    lines = [ln for ln in out.strip().splitlines() if ln.strip()]
    tail = lines[-1] if lines else ""
    summary = next((ln for ln in map(lambda ln: ANSI.sub("", ln), reversed(lines)) if PYTEST_SUMMARY.match(ln)), None)
    if summary is None:  # a reporter plugin with its own ending (pytest-sugar): its first "N passed"
        m = re.search(r"\d+ passed", out)
        summary = m.group(0) if m else ""
    passed = sum(int(n) for n in re.findall(r"(\d+) (?:passed|xfailed|xpassed)\b", summary))
    if code == 0:
        return "survived", _short(tail.strip("= ")), passed
    if code == 1:
        m = re.search(r"^(FAILED .*)$", out, re.M)
        return "killed", _short(m.group(1) if m else tail, 200), passed
    # 2 interrupted (often a collection error), 3 internal error, 4 usage error, 5 no tests collected.
    return "not-a-kill", f"pytest exit {code}: {_short(tail)}", passed


def other_outcome(code: int, out: str) -> tuple[str, str, int]:
    if code == 0:
        return "survived", "the command passed", 0
    m = FAIL_LINE.search(out)
    tail = next((ln for ln in reversed(out.strip().splitlines()) if ln.strip()), "")
    return "killed", f"exit {code}: {_short(m.group(0) if m else tail)}", 0


# node --test's spec reporter (the default since Node 23 off a TTY, and on one before) and its TAP reporter (the
# default off a TTY before Node 23): a test row, and the summary's counts.
NODE_SPEC_ROW = re.compile(r"^(\s*)(✔|✖|﹣)\s+(.*?)(?:\s+\([\d.]+m?s\))?(\s+#.*)?\s*$")
NODE_TAP_ROW = re.compile(r"^(\s*)(ok|not ok)\s+\d+\s+-\s+(.*?)(\s+#\s.*)?\s*$")
# Every summary line: tests, suites, pass, fail, cancelled, skipped, todo, duration_ms.
NODE_SUMMARY = re.compile(r"^(?:ℹ|#) ([a-z_]+) ([\d.]+)\s*$")


# A test file's process died: node's own report of an abort, or the signal its TAP reporter gives. The spec reporter
# names no signal, so a segmentation fault there reads as a file that did not load.
NODE_DIED = re.compile(r"^(?:# )?-+ Native stack trace -+$|^(?:# )?FATAL ERROR: |^\s+signal: 'SIG[A-Z]+'$", re.M)


def node_rows(out: str) -> tuple[list[tuple[int, str, str]], dict[str, int]]:
    """
    ``(depth, state, name)`` for each test row before the summary (state passed, failed or skipped: a ``# SKIP`` or
    ``# TODO`` row did not run), and the summary's counts.
    """
    rows: list[tuple[int, str, str]] = []
    counts: dict[str, int] = {}
    for line in out.splitlines():
        if m := NODE_SUMMARY.match(line):
            counts[m.group(1)] = int(float(m.group(2)))
            continue
        if counts:
            if line.strip():
                break  # the spec reporter lists the failing tests again after the summary
            continue
        if m := NODE_SPEC_ROW.match(line) or NODE_TAP_ROW.match(line):
            note = (m.group(4) or "").upper()
            state = ("skipped" if m.group(2) == "﹣" or "# SKIP" in note or "# TODO" in note
                     else "failed" if m.group(2) in ("✖", "not ok") else "passed")
            rows.append((len(m.group(1)), state, m.group(3)))
    return rows, counts


def node_outcome(code: int, out: str, tests: list[str], cwd: Path) -> tuple[str, str, int, list[str]]:
    """
    node --test lists a test file with no test in it as one passing row named after the file, and a file that does not
    load (a syntax error, a missing import, a throw at the top) as one failing row named after it. So the exit code
    alone counts a file that did not load as a kill and a file with no test as a pass: srcly reads the rows. A reporter
    srcly cannot read (``--test-reporter=dot``) leaves only the exit code, as before.
    """
    rows, counts = node_rows(out)
    if "tests" not in counts:
        outcome, why, passed = other_outcome(code, out)
        return outcome, why, passed, []
    listed = set(tests)

    def is_file(depth: int, name: str) -> bool:
        return depth == 0 and (name in listed or (cwd / name).is_file())

    failed = list(dict.fromkeys(n for d, st, n in rows if st == "failed" and not is_file(d, n)))
    # A file with no test in it counts as one passing test: not a test that ran.
    passed = counts.get("pass", 0) - sum(1 for d, st, n in rows if st == "passed" and is_file(d, n))
    if failed:
        return "killed", failed[0], max(passed, 0), failed
    loads = [n for d, st, n in rows if st == "failed" and is_file(d, n)]
    if loads:
        return "not-a-kill", "a test file failed to load: " + ", ".join(loads), max(passed, 0), []
    if passed <= 0 and not counts.get("fail"):
        return "not-a-kill", "no test ran", 0, []
    if counts.get("fail") or code:
        outcome, why, _ = other_outcome(code or 1, out)
        return outcome, why, passed, []
    return "survived", f"{passed} tests passed", passed, []


# bun test's summary (on stderr): `` 3 pass``, `` 1 fail``, `` 1 error``, `` 1 skip``, `` 1 todo``.
BUN_SUMMARY = re.compile(r"^\s*(\d+) (pass|fail|error|skip|todo)\s*$", re.M)
BUN_NO_MATCH = re.compile(r"^Test filter .* had no matches.*$", re.M)


def bun_report(file: Path, cwd: Path) -> dict | None:
    """
    ``bun test --reporter=junit``'s file read as ``{"cases": [(file, name, state)], "files": {file: states}}``, each
    file as a real path, each name ``<describe> > <test>``, each state passed, failed or skipped (a todo is
    skipped). None when Bun wrote no file: it writes none when no test file loaded, or when no test ran.
    """
    try:
        root = ET.parse(file).getroot()
    except (OSError, ET.ParseError):
        return None
    cases: list[tuple[Path, str, str]] = []
    for case in root.iter("testcase"):
        where = Path(os.path.realpath(cwd / (case.get("file") or "")))
        name = " > ".join(p for p in (case.get("classname") or "", case.get("name") or "") if p)
        state = ("failed" if case.find("failure") is not None or case.find("error") is not None
                 else "skipped" if case.find("skipped") is not None else "passed")
        cases.append((where, name, state))
    files: dict[Path, set[str]] = {}
    for suite in root.iter("testsuite"):
        if suite.get("file"):
            files.setdefault(Path(os.path.realpath(cwd / suite.get("file"))), set())
    for where, _, state in cases:
        files.setdefault(where, set()).add(state)
    return {"cases": cases, "files": files}


def bun_outcome(code: int, out: str, report: dict | None, tests: list[str],
                cwd: Path) -> tuple[str, str, int, list[str], list[Path] | None]:
    """
    ``(outcome, why, passed, failed, ran)`` for one ``bun test`` run, from its JUnit report and its summary. Bun
    counts a test file that does not load as one failed test and one error, writes it into no report, and writes
    no report at all when it is the only file: srcly reads such a run as not a kill, as for the other runners.
    A failing test is a kill; an error with every test file loaded and every test passing (an error between
    tests) fails the run, so the suite caught it, as with Vitest. A run with no report and no summary (the process
    exited while loading) crashed, as a Vitest run with no report did.
    """
    counts = {k: int(n) for n, k in BUN_SUMMARY.findall(out)}
    if m := BUN_NO_MATCH.search(out):
        return "not-a-kill", _short(m.group(0)), 0, [], []
    if report is None and not counts:
        # Bun stopped before its summary: the process died, or the code called process.exit. Nothing shows that a
        # test failed.
        tail = next((ln.strip() for ln in reversed(out.strip().splitlines()) if ln.strip()), "")
        return "crashed", f"bun stopped before its summary (exit {code}): {_short(tail)}".rstrip(": "), 0, [], None
    cases = report["cases"] if report else []
    files = report["files"] if report else {}
    ran = [f for f, states in files.items() if states & {"passed", "failed"}]
    passed = sum(1 for _, _, st in cases if st == "passed")
    failed = list(dict.fromkeys(f"{os.path.relpath(f, cwd)} > {n}" for f, n, st in cases if st == "failed"))
    if failed:
        return "killed", failed[0], passed, failed, ran
    if counts.get("error"):
        listed = [Path(os.path.realpath(cwd / t)) for t in tests]
        loads = [os.path.relpath(f, cwd) for f in listed if f not in files]
        if loads:
            return "not-a-kill", "a test file failed to load: " + ", ".join(loads), passed, [], ran
    if not passed and not counts.get("fail") and not counts.get("error"):
        return "not-a-kill", "no test ran", 0, [], ran
    if code or counts.get("fail") or counts.get("error"):
        line = next((ln.strip() for ln in out.splitlines() if ln.startswith("error:")), f"exit {code}")
        return "killed", f"bun failed the run with every test passing: {_short(line)}", passed, [], ran
    return "survived", f"{passed} tests passed", passed, [], ran


def vitest_failed(report: dict | None, cwd: Path) -> list[str]:
    """``<test file> > <describe> > <test>`` for each failed test in a Vitest report."""
    out: list[str] = []
    for r in (report or {}).get("testResults", []):
        name = r.get("name") or ""
        rel = os.path.relpath(name, cwd) if os.path.isabs(name) else name
        out += [f"{rel} > {a.get('fullName') or a.get('title', '')}" for a in r.get("assertionResults", [])
                if a.get("status") == "failed"]
    return out


STALL = 5.0  # the least time, in seconds, that a mutant may spend in one test of the warm session
SLOW = 3.0  # how many times a cold run's seconds the warm baseline may take before srcly measures again
SLOW_BY = 10.0  # and by how many seconds more
LATE = 10.0  # how many times a cold run's seconds the warm baseline may take before srcly gives up on it
LATE_BY = 30.0  # and the least seconds it always gets
ROUNDS = 10  # unmutated runs srcly makes to find the tests to leave out
PYTEST_WHY = re.compile(r"^(?:FAILED|ERROR) (.+?) - (.*)$", re.M)
PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR) (.+?)(?: - .*)?$", re.M)


def pytest_failed(file: Path | None, out: str) -> list[str]:
    """
    The node ids that failed or errored: the plugin's file (``SRCLY_FAILED``), else pytest's short summary in the
    output (``FAILED <id> - <message>``), which ``-rN`` or a long run's cut output can leave out.
    """
    if file is not None:
        try:
            return list(dict.fromkeys(line for line in file.read_text().splitlines() if line))
        except OSError:
            pass
    return list(dict.fromkeys(PYTEST_FAILED.findall(out)))


def read_evidence(file: Path) -> list[dict]:
    """The plugin's evidence lines, one per failing test, in the order the tests failed."""
    try:
        text = file.read_text()
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


# --- cold -------------------------------------------------------------------------------------


class Cold:
    name = "cold"

    def __init__(self, cwd: Path, cmd: list[str], tests: list[str], scratch: Path, env: dict[str, str]):
        self.cwd, self.cmd, self.tests, self.env = cwd, cmd, tests, env
        self.kind = kind_of(cmd)
        self.report = scratch / "vitest-report.json"
        self.junit = scratch / "bun-junit.xml"
        self.ran_file = scratch / "pytest-ran.txt"
        self.failed_file = scratch / "pytest-failed.txt"
        self.evidence_file = scratch / "pytest-evidence.jsonl"
        # The mutated function for the next run's kill evidence: (target file, (first, last line) in the mutated
        # file), and the JSON file of the lines the change touched; None leaves the evidence off.
        self.focus: tuple[Path, tuple[int, int]] | None = None
        self.touched_file: Path | None = None
        self.evidence: list[dict] = []  # each failing test's evidence from the last run (pytest with the plugin)
        self.plugin = ran_plugin(cmd)
        self.proc: subprocess.Popen | None = None
        self.now_file = scratch / "pytest-now.txt"
        self.done_file = scratch / "pytest-done.txt"
        self.crash: dict | None = None  # how the last run's process ended, when it ended with no result
        # The test files the last run ran, or None when srcly cannot tell (node --test, or no report).
        self.ran: list[Path] | None = None
        self.failed: list[str] = []  # the tests the last run failed
        self.passed = 0
        self.last_report: dict | None = None  # the last Vitest report
        self.stuck = ""  # the test that ran past the stall limit in the last run
        self.took = 0.0  # the last run's seconds
        self.closed = False  # srcly is stopping: no run starts any more
        self.left_out: dict[str, str] = {}  # tests ``steady`` leaves out of this and every later run -> why
        self.stopped = False  # a run here was killed or died, so it cleaned up nothing: see ``sound``
        self.lost = ""  # why the check of ``sound`` gave no answer
        self.cut = ""  # why the last run was stopped, when a test had failed by then

    @property
    def runs_alone(self) -> bool:
        """
        Whether ``run`` can run one failing test by itself: a pytest test, and with Bun, which runs every test file in
        one process, the test's file. Vitest and ``node --test`` already give each file a process of its own.
        """
        return bool(self.plugin) or (self.kind == "bun" and len(self.tests) > 1)

    def steady(self, timeout: float, stall: float) -> tuple[str, str, int]:
        """
        The tests with nothing changed, until they pass: each pytest test that fails, crashes the process or runs past
        ``stall`` seconds is left out by name, here and, through the environment that the run's cold runners share, in
        every cold run after it. Without srcly's plugin nothing can be left out, so the first answer stands.
        """
        file = Path(self.env.get("SRCLY_LEAVE_OUT") or self.ran_file.with_name("left-out.json"))
        self.left_out = json.loads(file.read_text()) if "SRCLY_LEAVE_OUT" in self.env else {}
        for _ in range(ROUNDS):
            got = self.run(timeout, stall=stall)
            if got[0] == "survived":
                self.stopped = False  # what a run before it left behind fails nothing
            if got[0] == "survived" or self.kind != "pytest" or not self.plugin:
                break
            whys = {k: m for k, m in PYTEST_WHY.findall(ANSI.sub("", self.last_output or ""))}
            bad = {t: f"fails ({_short(whys[t], 120)})" if whys.get(t) else "fails" for t in self.failed}
            if self.stuck:
                bad = {self.stuck: f"runs past {stall:.0f} s"}
            elif self.crash and self.crash["test"]:
                bad = {self.crash["test"]: f"crashes ({self.crash['signal'] or 'exit ' + str(self.crash['exit'])})"}
            if not bad.keys() - self.left_out.keys():
                break
            self.left_out.update(bad)
            file.write_text(json.dumps(self.left_out))
            self.env["SRCLY_LEAVE_OUT"] = str(file)
        return got

    def sound(self, timeout: float) -> bool:
        """
        Whether the tests still pass here with nothing changed, asked only after a run that was killed or died: it may
        have left a lock file or half a database, which would fail the next mutant's tests, or hide what they see.
        """
        self.lost = ""
        if self.stopped:
            self.focus, self.stopped = None, False
            outcome, why, _ = self.run(timeout)
            if (outcome == "timeout" or self.cut) and not self.closed:
                outcome, why, _ = self.run(2 * timeout)  # the machine may have stalled: that is not something left behind
            self.stopped = outcome != "survived" or self.ran == []
            self.lost = why if outcome == "not-run" else ""  # the disk filled up: that says nothing about the tests
        return not self.stopped

    def _wait(self, timeout: float, stall: float | None) -> str:
        """Wait for the process: '' when it ended, else why it must be killed."""
        end, seen, since = time.monotonic() + timeout, None, time.monotonic()
        while True:
            left = end - time.monotonic()
            try:
                self.proc.wait(timeout=max(0.0, min(left, 0.25) if stall or floor or until else left))
                return ""
            except subprocess.TimeoutExpired:
                pass
            if time.monotonic() >= end:
                return f"ran past {timeout:.0f} s"
            if low_disk():
                return disk_why()
            if over():
                return "the time budget ended"
            try:
                st = self.now_file.stat()
            except OSError:
                continue
            if st.st_mtime_ns != seen:
                seen, since = st.st_mtime_ns, time.monotonic()
            elif stall and st.st_size and time.monotonic() - since > stall:
                self.stuck = self.now_file.read_text()
                return f"{self.stuck} ran past {stall:.0f} s"

    def run(self, timeout: float, only: str | None = None, stall: float | None = None) -> tuple[str, str, int]:
        """
        Run the tests, or only the failing test ``only`` (as ``failed`` names it), when the runner ``runs_alone``. With
        ``stall``, one pytest test that runs longer than that many seconds ends the run as a timeout (``stuck``).
        """
        t0 = time.perf_counter()
        try:
            return self._run(timeout, only, stall)
        finally:
            self.took = time.perf_counter() - t0

    def _run(self, timeout: float, only: str | None, stall: float | None) -> tuple[str, str, int]:
        if self.closed:
            return "not-run", "srcly stopped", 0
        tests = [only.split(" > ")[0]] if only and self.kind == "bun" else self.tests
        full = self.cmd + (bun_paths(tests) if self.kind == "bun" else tests) + self.plugin
        self.ran, self.failed, self.evidence, self.crash, self.stuck, self.last_output, self.cut = None, [], [], None, "", "", ""
        for file in (self.ran_file, self.failed_file, self.evidence_file, self.now_file, self.done_file):
            file.unlink(missing_ok=True)
        extra = {"SRCLY_RAN": str(self.ran_file), "SRCLY_FAILED": str(self.failed_file),
                 "SRCLY_NOW": str(self.now_file), "SRCLY_DONE": str(self.done_file)}
        if only and self.kind == "pytest":
            extra["SRCLY_ONLY"] = only
        if self.plugin and self.focus is not None:
            extra.update(SRCLY_EVIDENCE=str(self.evidence_file), SRCLY_TARGET=str(self.focus[0]),
                         SRCLY_SPAN=f"{self.focus[1][0]}-{self.focus[1][1]}")
            if self.touched_file is not None:
                extra["SRCLY_TOUCHED"] = str(self.touched_file)
        if self.kind == "vitest":
            self.report.unlink(missing_ok=True)
            # No results cache: it lives in node_modules, which is the checkout's own (linked).
            full += ["--no-cache", "--reporter=json", f"--outputFile={self.report}"]
        if self.kind == "bun":
            self.junit.unlink(missing_ok=True)
            full += ["--reporter=junit", f"--reporter-outfile={self.junit}"]
        if self.kind == "pytest" and not self.plugin:
            self._clear_cache()
        # A temp folder of its own, emptied after the run: a killed test cleans up nothing.
        own = temp / f"c{next(_temps)}" if temp is not None else None
        if own is not None:
            own.mkdir()
            extra["TMPDIR"] = str(own)
            if self.plugin:
                extra["SRCLY_PYTEST_CACHE"] = str(own / "pytest-cache")
            if self.env.get("PYTEST_DEBUG_TEMPROOT") == str(scratch / "pt"):  # srcly's own, not the caller's
                extra["PYTEST_DEBUG_TEMPROOT"] = str(own)
        try:
            return self._start(full, extra, timeout, stall)
        finally:
            if own is not None:
                clear(str(own))

    def _clear_cache(self) -> None:
        """Pytest's cache in the copy, when srcly's plugin cannot give the run one of its own: ``--lf`` reads it."""
        root = Path(self.env.get("SRCLY_ROOT") or self.cwd)
        for folder in (self.cwd, *self.cwd.parents):
            if not folder.is_relative_to(root):
                return
            clear(str(folder / ".pytest_cache"))

    def _start(self, full: list[str], extra: dict[str, str], timeout: float, stall: float | None) -> tuple[str, str, int]:
        # The output goes to a file, not a pipe: a child that keeps the pipe open would hold the run until its timeout,
        # though the test process had ended.
        with tempfile.TemporaryFile("w+", errors="replace") as log:
            try:
                self.proc = _started(subprocess.Popen(
                    full, cwd=self.cwd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    env=_env(self.cwd, {**self.env, **extra}),
                    start_new_session=True,
                ), self.cwd)
            except OSError as e:
                return "not-a-kill", f"the command did not start: {e}", 0
            try:
                if self.closed:  # since this run began
                    return "not-run", "srcly stopped", 0
                why = self._wait(timeout, stall)
            finally:
                _kill(self.proc)
            if why:
                self.stopped = True
                if why in (disk_why(), "the time budget ended"):
                    return "not-run", why, 0
                return ("timeout", why, 0) if stall else self._stopped(why)
            log.seek(0)
            out = log.read()
        self.last_output = out
        outcome, why, passed = self._outcome(self.proc.returncode, out)
        self.passed = passed
        if outcome == "crashed":
            self.stopped = True
            test = self.now_file.read_text() if self.now_file.exists() else ""
            self.crash = crash_of(self.proc.returncode, test, out)
            if self.kind == "pytest" or self.crash["signal"]:
                why = crash_text(self.crash)
        return outcome, why, passed

    def _stopped(self, why: str) -> tuple[str, str, int]:
        """A run past its limit: a test that had failed by then, which only srcly's pytest plugin tells, is still a result."""
        failed = pytest_failed(self.failed_file, "") if self.plugin else []
        if not failed:
            return "timeout", why, 0
        self.cut, self.failed, self.ran = why, failed, pytest_ran(self.ran_file)
        self.evidence = read_evidence(self.evidence_file) if self.focus is not None else []
        return "killed", f"FAILED {failed[0]} (the tests then {why})", 0

    def _outcome(self, code: int, out: str) -> tuple[str, str, int]:
        if self.kind == "vitest":
            report = json.loads(self.report.read_text()) if self.report.exists() else None
            self.last_report = report
            self.ran, self.failed = vitest_ran(report), vitest_failed(report, self.cwd)
            return vitest_outcome(report, code, out)
        if self.kind == "pytest":
            self.ran = pytest_ran(self.ran_file) if self.plugin else None
            outcome = pytest_outcome(code, out)
            if signal_of(code) or self.now_file.exists() and not self.done_file.exists():
                # The process ended without pytest's own end: `os._exit(0)` in the code is no pass. A test that had
                # failed by then is still a result.
                failed = pytest_failed(self.failed_file if self.plugin else None, out)
                outcome = (("killed", f"FAILED {failed[0]} (the test process then ended early, exit {code})", 0) if failed
                           else ("crashed", "", 0))
            if outcome[0] == "killed":
                self.failed = pytest_failed(self.failed_file if self.plugin else None, out)
                self.evidence = read_evidence(self.evidence_file) if self.plugin and self.focus is not None else []
            return outcome
        if self.kind == "bun":
            outcome, why, passed, self.failed, self.ran = bun_outcome(
                code, out, bun_report(self.junit, self.cwd), self.tests, self.cwd)
            return outcome, why, passed
        outcome, why, passed, self.failed = node_outcome(code, out, self.tests, self.cwd)
        # node --test runs each file in its own process, and a file whose process died is one failing row.
        if not self.failed and outcome != "survived" and (signal_of(code) or NODE_DIED.search(out)):
            return "crashed", "a test file's process died", passed
        return outcome, why, passed

    def restored(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True
        _kill(self.proc)


# --- warm -------------------------------------------------------------------------------------


class WarmError(RuntimeError):
    pass


class _Worker:
    """A warm worker process that answers ``@@<json>`` lines; killed and restarted on a timeout."""

    def __init__(self, argv: list[str], cwd: Path, start_timeout: float, env: dict[str, str]):
        self.argv, self.cwd, self.start_timeout, self.env = argv, cwd, start_timeout, env
        self.proc: subprocess.Popen | None = None
        self.restarts = 0

    def start(self) -> dict:
        own = {}
        if temp is not None:
            own["TMPDIR"] = str(temp / f"s{next(_temps)}")  # the worker's own; it goes with the scratch folder
            os.mkdir(own["TMPDIR"])
        self.proc = _started(subprocess.Popen(
            self.argv, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, errors="replace", env=_env(self.cwd, {**self.env, **own}), start_new_session=True,
        ), self.cwd)
        self.q: queue.Queue = queue.Queue()
        self.err: collections.deque[str] = collections.deque(maxlen=40)
        threading.Thread(target=self._pump, args=(self.proc, self.q), daemon=True).start()
        threading.Thread(target=self.err.extend, args=(self.proc.stderr,), daemon=True).start()
        try:
            first = self._next(self.start_timeout)
        except BaseException:
            self.close()
            raise
        if first is None:
            self.close()
            raise WarmError(f"the warm worker did not start within {self.start_timeout:.0f} s{self.stderr()}")
        if "error" in first:
            self.close()
            raise WarmError(first["error"] + self.stderr())
        return first

    def stderr(self) -> str:
        """The worker's last stderr lines, the whole cause when it dies: `; stderr: ...`, or nothing."""
        text = "".join(self.err).strip()
        return f"; stderr: {text}" if text else ""

    @staticmethod
    def _pump(proc, q) -> None:
        for line in proc.stdout:
            if line.startswith("@@"):
                q.put(line[2:])
        q.put("")

    def _next(self, timeout: float) -> dict | None:
        try:
            line = self.q.get(timeout=timeout if until is None else max(0.0, min(timeout, until - time.monotonic())))
        except queue.Empty:
            if over():
                raise OverBudget() from None
            return None
        if not line:
            if self.proc is not None:
                try:
                    self.proc.wait(timeout=2)  # let the stderr reader finish
                except subprocess.TimeoutExpired:
                    pass
            raise WarmError(f"the warm worker exited{self.stderr()}")
        return json.loads(line)

    def restart(self) -> None:
        """Start again after a timeout. Call it only once the mutant is off the disk: the start runs the tests."""
        if self.proc is None:
            self.start()
            self.restarts += 1

    def send(self, job: dict) -> None:
        if self.proc is None:
            raise WarmError("the warm worker was not restarted")
        self.proc.stdin.write(json.dumps(job) + "\n")
        self.proc.stdin.flush()

    def next_answer(self, timeout: float) -> dict | None:
        """The next ``@@`` answer, or None when none comes within ``timeout``."""
        return self._next(timeout)

    def ask(self, job: dict, timeout: float) -> dict | None:
        """The answer, or None on a timeout (the worker is then killed)."""
        self.send(job)
        answer = self._next(timeout)
        if answer is None:
            self.close()
        return answer

    def close(self) -> None:
        if self.proc is not None:
            _kill(self.proc)
            self.proc = None


def vitest_passed(report: dict | None) -> set[tuple[str, str]]:
    """Every (test file, full test name) that passed in a Vitest report: two baselines agree test by test."""
    return {(os.path.realpath(r.get("name", "")), " > ".join([*(a.get("ancestorTitles") or []), a.get("title", "")]))
            for r in (report or {}).get("testResults", [])
            for a in r.get("assertionResults", []) if a.get("status") == "passed"}


VM_POOLS = ("vmThreads", "vmForks")
# Vite's and Vitest's own plugins whose once-per-server hooks read no source file (Vite 6–7, Vitest 2–4): any other
# plugin with such a hook may build something from a file srcly mutates and keep it.
VITE_OWN = frozenset({"alias", "vite:watch-package-data", "vite:css", "vite:esbuild", "vite:worker", "vite:asset",
                      "vite:import-glob", "vite:client-inject", "vite:optimized-deps", "vite:css-post",
                      "vite:pre-alias", "vite:json", "vite:define"})


class WarmVitest:
    """
    One Vitest instance (``warm_vitest.mjs``) that runs the listed test files again after srcly writes each mutant
    into the copy. Its verdicts count as the cold runs' would only where the two cannot differ, so srcly refuses it
    (and runs cold) when a project keeps modules between test files (``isolate: false``, a vm pool), runs a global
    setup once, runs in a browser, or when a file srcly mutates is one the config itself imports (it loads once, with
    the config). A cold baseline runs beside the warm one and must pass the same tests. srcly also refuses a
    project that runs every test file in one process, a custom pool, and a plugin (not Vite's or Vitest's own) with a
    hook that runs once per server: what it builds from a source file would stay as the worker first built it. Each
    job invalidates every module, so per-module plugin hooks run again. The run loop confirms every warm verdict but a
    kill with a cold run, and backs the warm kills with an unmutated warm run that must still pass the baseline's tests
    (``sentinel``) in the same worker process (``epoch``).
    """

    name = "warm vitest"
    serial = ""  # cold confirmations run side by side, each in its own copy

    def __init__(self, cwd: Path, cmd: list[str], tests: list[str], target: Path | list[Path], env: dict[str, str],
                 cold: "Cold | None" = None):
        # The command's `env PATH=...` word picks the Node, as it does for the cold command (#744); a relative entry
        # is relative to the folder the tests run in.
        path = dict(env_pairs(cmd)).get("PATH", env.get("PATH", ""))
        node = shutil.which("node", path=os.pathsep.join(str(cwd / p) for p in path.split(os.pathsep)))
        if node is None:
            raise WarmError("node is not on PATH")
        self.targets = [Path(t) for t in target] if isinstance(target, list) else [Path(target)]
        self.target = self.targets[0]
        self.cold, self.cold_baseline, self.cold_secs, self.cold_report = cold, None, None, None
        self._cold_thread = None
        if cold is not None:
            def baseline() -> None:
                t = time.perf_counter()
                try:
                    self.cold_baseline = cold.run(600.0)
                except Exception as e:  # noqa: BLE001 - the warm baseline reports it
                    self.cold_baseline = ("not-a-kill", f"it did not run: {' '.join(str(e).split())}", 0)
                self.cold_secs = time.perf_counter() - t
                self.cold_report = cold.last_report

            self._cold_thread = threading.Thread(target=baseline, daemon=True)
            self._cold_thread.start()
        # The command's leading `env A=b` words run the worker as they run the cold command (#744).
        argv = [*cmd[: env_words(cmd)], node, str(HERE / "warm_vitest.mjs"), *tests]
        self.worker = _Worker(argv, cwd, start_timeout=600, env=env)
        self.stopped = False  # the worker was killed or died, so it cleaned up nothing in the copy: see ``Cold.sound``
        try:
            self.first = self.worker.start()
            self._refuse(self.first.get("setup") or {})
        except BaseException:
            self.close()
            raise
        self.cwd = cwd
        self.ran: list[Path] | None = None
        self.failed: list[str] = []
        self.base: set[tuple[str, str]] | None = None  # the tests the warm baseline passed

    def _refuse(self, setup: dict) -> None:
        for p in setup.get("projects", []):
            name = f"project {p['name']}: " if p.get("name") else ""
            if p.get("isolate") is False or p.get("poolIsolate") is False:
                raise WarmError(f"{name}isolate is false, so modules stay loaded between test files")
            if p.get("pool") in VM_POOLS:
                raise WarmError(f"{name}the {p['pool']} pool keeps modules between test files")
            if p.get("pool") not in (None, "forks", "threads"):
                raise WarmError(f"{name}the pool is {p['pool']}, not forks or threads")
            if p.get("single"):
                raise WarmError(f"{name}one process runs every test file (singleFork or singleThread)")
            once = [n for n in p.get("once", []) if n not in VITE_OWN and not n.startswith("vitest")]
            if once:
                raise WarmError(f"{name}the plugin {once[0]} has a hook that runs once per server, so what it builds "
                                f"from a source file would not follow a mutant")
            if p.get("globalSetup"):
                raise WarmError(f"{name}a globalSetup runs once for the warm worker and once per cold run")
            if p.get("browser"):
                raise WarmError(f"{name}browser mode")
        WarmVitest._no_styles(setup.get("styles"))
        deps = {os.path.realpath(d) for d in setup.get("configDeps", [])}
        for t in self.targets:
            if os.path.realpath(t) in deps:
                raise WarmError(f"the Vitest config imports {t.name}, which loads once with the config")

    @staticmethod
    def _no_styles(file: str | None) -> None:
        if file:
            raise WarmError(f"a test loads {Path(file.split('?')[0]).name}, which Tailwind builds from the class names in "
                            "every source file and keeps between runs")

    def _ask(self, timeout: float) -> dict | None:
        answer = self.worker.ask({"files": [str(t) for t in self.targets]}, timeout)
        _sweep(self.worker.cwd)
        if answer is not None and (answer.get("report") or {}).get("missing"):
            missing = answer["report"]["missing"]
            raise WarmError(f"the warm run did not report {len(missing)} test file(s) the baseline ran, such as "
                            f"{Path(missing[0]).name}")
        if answer is not None:
            WarmVitest._no_styles((answer.get("report") or {}).get("styles"))
        return answer

    @property
    def epoch(self) -> int:
        """Which worker process ran the last job: a sentinel backs only kills from its own process."""
        return self.worker.restarts

    def run(self, timeout: float, file: Path | None = None) -> tuple[str, str, int]:
        """
        Run the test files again after srcly wrote a mutant into ``file``, or put the original back. Every module is
        invalidated each time. The first call is the baseline: the cold baseline beside it must pass the same tests.
        """
        self.ran, self.failed = None, []
        answer = self._ask(timeout)
        if answer is None:
            self.stopped = True
            return "timeout", f"ran past {timeout:.0f} s", 0
        report = answer.get("report")
        self.ran, self.failed = vitest_ran(report), vitest_failed(report, self.cwd)
        outcome = vitest_outcome(report, 0)
        if self.base is None and outcome[0] == "survived":
            self.base = vitest_passed(report)
            if self._cold_thread is not None:
                self._cold_thread.join()
                if self.cold_baseline is not None and self.cold_baseline[0] != "survived":
                    return "not-a-kill", f"the cold baseline beside it did not pass ({self.cold_baseline[0]}: " \
                                         f"{_short(self.cold_baseline[1])})", outcome[2]
                if self.cold_baseline is None or self.cold_report is None:
                    return "not-a-kill", "the cold baseline beside it left no report to compare", outcome[2]
                cold = vitest_passed(self.cold_report)
                if cold != self.base:
                    diff = sorted(self.base ^ cold)
                    first = diff[0]
                    side = "warm" if first in self.base else "cold"
                    return "not-a-kill", (f"the warm and cold baselines passed different tests ({len(self.base)} and "
                                          f"{len(cold)}; only the {side} one passed {Path(first[0]).name} > "
                                          f"{first[1]}; {first[0]})"), outcome[2]
        return outcome

    def sentinel(self, timeout: float) -> str:
        """An unmutated warm run (every file back) must pass the baseline's tests: '' when it does, else why not."""
        try:
            answer = self._ask(timeout)
        except WarmError as e:
            return " ".join(str(e).split())
        if answer is None:
            return f"it ran past {timeout:.0f} s"
        got = vitest_passed(answer.get("report"))
        if got != self.base:
            return f"it passed {len(got)} tests where the baseline passed {len(self.base or ())}"
        if vitest_outcome(answer.get("report"), 0)[0] != "survived":
            return vitest_outcome(answer.get("report"), 0)[1]
        return ""

    def restored(self) -> None:
        self.worker.restart()

    def close(self) -> None:
        self.worker.close()
        if self.cold is not None:
            self.cold.close()


def pytest_parts(cmd: list[str], cwd: Path) -> tuple[list[str], list[str]] | None:
    """The interpreter command and pytest's own arguments: ``uv run pytest -q`` → (uv run python, -q)."""
    found = runner_of(cmd)
    if found is None or found[0] != "pytest":
        return None
    _, i = found
    if i > _runner_start(cmd):
        return cmd[: i - 1], cmd[i + 1 :]
    if i:
        return cmd[:i] + ["python"], cmd[i + 1 :]
    exe = shutil.which(cmd[0], path=f"{cwd}{os.pathsep}{os.environ.get('PATH', '')}")
    if exe is None:
        return None
    with open(exe, "rb") as f:
        head = f.readline().decode(errors="replace")
    return (head[2:].split(), cmd[1:]) if head.startswith("#!") else None


def pytest_temp(env: dict[str, str], scratch: Path) -> dict[str, str]:
    """
    pytest's ``tmp_path`` folders under srcly's scratch folder, removed with it: a forked child exits without pytest's
    clean-up, and every run would leave a ``pytest-of-<user>`` folder behind. A value the caller set stays.
    """
    if env.get("PYTEST_DEBUG_TEMPROOT"):
        return env
    root = scratch / "pt"
    root.mkdir(exist_ok=True)
    return {**env, "PYTEST_DEBUG_TEMPROOT": str(root)}


def _coverage_lib(scratch: Path) -> str | None:
    """A folder that holds only a link to srcly's own coverage.py, for a test environment that has none."""
    import importlib.util

    spec = importlib.util.find_spec("coverage")
    if spec is None or not spec.submodule_search_locations:
        return None
    lib = scratch / "coverage-lib"
    lib.mkdir(exist_ok=True)
    link = lib / "coverage"
    if not link.exists():
        link.symlink_to(spec.submodule_search_locations[0], target_is_directory=True)
    return str(lib)


class WarmSession:
    """
    One collected pytest session (``warm_pytest.py``) that forks a child per mutant and swaps the mutated functions'
    code objects in memory: nothing is written to disk, and conftest may import the project. The baseline records
    which tests run each line of the target file, so a mutant runs only the tests that reach it, fastest first, and
    stops at its first failure. Up to ``jobs`` children run at once. A cold baseline runs beside the warm one, in the
    same copy, and the two must agree before a warm verdict counts.
    """

    name = "warm pytest"
    kind = "pytest"

    def __init__(self, cwd: Path, cmd: list[str], tests: list[str], target: Path | list[Path], scratch: Path,
                 env: dict[str, str], jobs: int, cold: Cold | None = None,
                 touched: dict[str, list[int]] | None = None, stall: float | None = None):
        # One file, or every file a whole-diff run mutates: one session collects once and measures them all.
        self.targets = [Path(t) for t in target] if isinstance(target, list) else [Path(target)]
        parts = pytest_parts(cmd, cwd)
        if parts is None:
            raise WarmError("could not find the Python interpreter in the pytest command")
        interp, args = parts
        self.jobs = jobs
        self.dir = scratch / "session"
        self.dir.mkdir(exist_ok=True)
        self.log = scratch / "session.log"
        config = scratch / "session.json"
        config.write_text(json.dumps({"args": [*args, *tests], "targets": [str(t) for t in self.targets], "jobs": jobs,
                                      "dir": str(self.dir), "temp": str(temp or ""), "log": str(self.log), "coverage_lib": _coverage_lib(scratch),
                                      "touched": touched or {}}))
        self.ran: list[Path] | None = None
        self.failed: list[str] = []
        self.covmaps: dict[str, dict[int, set[str]]] | None = None  # per target file (real path)
        self.coverage_why = "no baseline yet"
        self.secs: dict[str, float] = {}
        self.longest_setup = 0.0  # in the baseline, of any test: a fixture that several tests share is in the first one's
        self.all: list[str] = []
        self.order: dict[str, int] = {}
        self.cold, self.cold_baseline, self.cold_secs = cold, None, None
        self._cold_thread = None
        if cold is not None:
            def baseline() -> None:
                t = time.perf_counter()
                self.cold_baseline = cold.run(600.0, stall=stall)
                self.cold_secs = time.perf_counter() - t

            self._cold_thread = threading.Thread(target=baseline, daemon=True)
            self._cold_thread.start()
        self.serial = ""  # why the tests must run one at a time, when they must
        self.stopped = False  # a child was killed or died, so it cleaned up nothing in the copy: see ``Cold.sound``
        self.left_out: dict[str, str] = {}  # tests that fail, hang or crash with nothing changed -> why
        self.cold_only: set[str] = set()  # those of them that pass cold
        self.took = 0.0  # the seconds of the baseline that passed
        self.again = ""  # what srcly found when it measured a slow baseline once more
        self.ids = itertools.count(1)
        self.worker = _Worker([*interp, str(HERE / "warm_pytest.py"), str(config)], cwd, start_timeout=600,
                              env=pytest_temp(env, scratch))
        try:
            self.info = self.worker.start()
        except BaseException:
            self.close()
            raise
        self.touched: set[str] = set(self.info.get("touched") or [])  # node ids of the tests the change touched

    def _late(self, secs: float, stall: float | None) -> None:
        """Give up on a warm baseline that runs on long after the cold one beside it passed: a test may hang here only."""
        if self.cold_secs and self.cold_baseline and self.cold_baseline[0] == "survived" \
                and secs > max(LATE_BY, LATE * self.cold_secs, 1.5 * (stall or 0.0)):
            raise WarmError(f"the tests with nothing changed had not finished after {secs:.0f} s in it, and took {self.cold_secs:.1f} s cold")

    def _ask_all(self, jobs: list[dict], wait: float, late: bool = False) -> list[dict]:
        """Send every job, then read their answers in any order; a worker that dies or hangs answers the rest with an error."""
        for job in jobs:
            job["id"] = next(self.ids)
        got: dict[int, dict] = {}
        t = time.monotonic()
        try:
            if self.worker.proc is None:
                raise WarmError("the warm session was not running")
            for job in jobs:
                self.worker.send(job)
            while len(got) < len(jobs):
                since, answer = time.monotonic(), None
                while answer is None and (gone := time.monotonic() - since) < wait:
                    answer = self.worker.next_answer(min(wait - gone, 1.0) if late else wait - gone)
                    if answer is None and late:
                        self._late(time.monotonic() - t, jobs[0].get("stall"))
                if answer is None:
                    self.worker.close()
                    raise WarmError(f"the warm session gave no answer in {wait:.0f} s")
                got[answer.get("id")] = answer
        except (WarmError, OSError, ValueError) as e:
            self.worker.close()
            self.stopped = True
            why = " ".join(str(e).split())
            return [got.get(j["id"]) or {"error": why} for j in jobs]
        if any(a.get("timeout") or "error" in a or "crash" in a for a in (got[j["id"]] for j in jobs)):
            self.stopped = True
        # No sweep here: the unmutated checks of these kills must see what the mutants' jobs saw (a helper one left
        # running fails both, and the mutant then runs cold). Cold runs and the run's end stop such a helper.
        return [got[j["id"]] for j in jobs]

    def _fork(self, timeout: float, stall: float | None) -> dict:
        """
        The warm baseline, from forked children with nothing changed, as the mutants run. The tests that fail, hang or
        crash there by themselves go to ``left_out``, and it runs again without them until it passes.
        """
        bad = lambda a: bool(a.get("failed") or a.get("timeout") or "error" in a)  # noqa: E731
        for turn in range(ROUNDS):
            job = {"timeout": timeout, "leave": list(self.left_out), "stall": stall}
            probes = [{"op": "mutant", "src": None, "tests": None, "stop": True, **job} for _ in range(self.jobs - 1)]
            t = time.perf_counter()
            answer, *others = self._ask_all([{"op": "baseline", **job}, *probes], timeout + 60, late=True)
            self.took = time.perf_counter() - t
            clash = next((a for a in [*others, answer] if bad(a)), None)
            if clash is None or "error" in answer and "crash" not in answer:
                return answer
            if others or turn == 0:
                # Another child, or the cold baseline beside it, may be the cause: once more with nothing beside it.
                if self._cold_thread is not None:
                    self._cold_thread.join()
                if stall and self.cold_secs and self.cold_baseline and self.cold_baseline[0] == "survived":
                    job["stall"] = min(stall, max(20.0, 5 * self.cold_secs))  # every test together took cold_secs
                t = time.perf_counter()
                answer = self._ask_all([{"op": "baseline", **job}], timeout + 60, late=True)[0]
                self.took = time.perf_counter() - t
                if not bad(answer):
                    if others:
                        what = clash.get("why") or ("a timeout" if clash.get("timeout") else clash.get("error", ""))
                        self.serial = f"the tests fail when {self.jobs} copies run at once ({_short(what, 160)})"
                        self._ask_all([{"op": "jobs", "n": 1}], 60)
                        self.jobs = 1
                    return answer
            new = {t: f"fails ({_short(why.split(' - ', 1)[-1].split(chr(10))[0], 120)})" for t, why in (answer.get("whys") or {}).items()}
            if answer.get("stalled"):
                new = {answer["test"]: f"runs past {job['stall']:.0f} s"}
            elif (answer.get("crash") or {}).get("test"):
                new = {answer["crash"]["test"]: f"crashes ({signal_of(answer['crash']['exit']) or 'the process ended'})"}
            if not new.keys() - self.left_out.keys():
                return answer
            self.left_out.update(new)
            if sum(w.startswith("runs past") for w in self.left_out.values()) > 3:
                raise WarmError(f"{len(self.left_out)} tests hang or fail when forked, such as {next(iter(new))}")
        return answer

    def run(self, timeout: float, stall: float | None = None) -> tuple[str, str, int]:
        """
        The baseline: every test, with per-test coverage of the target file; then the cold baseline must agree. Beside
        it, ``jobs - 1`` children run every test unmutated at the same time: when one fails and the baseline passes,
        the tests collide when they run side by side (a fixed port, a file, a database), so the session runs one
        child at a time and the cold runs go one at a time too (``serial``). ``left_out`` names the tests that fail,
        hang or crash with nothing changed. One that passes cold stays in the cold runs (``cold_only``).
        """
        self.ran, self.failed = None, []
        answer = self._fork(timeout, stall)
        if self._cold_thread is not None:
            self._cold_thread.join()
        if answer.get("timeout"):
            return "timeout", f"ran past {timeout:.0f} s", 0
        if "error" in answer:
            raise WarmError(answer["error"])
        passed = answer.get("passed", 0)
        if self.cold_baseline is not None and self.cold_baseline[0] != "survived":
            # It ran beside the warm start: run it once more alone, and leave out what still fails.
            self.cold_baseline = self.cold.steady(timeout, stall or timeout)
            self.cold_secs = self.cold.took
            # A test that fails only cold cannot judge a warm survivor: it leaves the warm runs too.
            for test, why in self.cold.left_out.items():
                if test not in self.left_out:
                    self.left_out[test] = why
                    passed -= answer.get("ok_by_test", {}).get(test, 0)
        if self.cold is not None:
            self.cold_only = self.left_out.keys() - self.cold.left_out.keys()
        if answer.get("failed"):
            self.failed = answer["failed"]
            return "killed", _short(answer.get("why") or answer["failed"][0], 200), passed
        if not answer.get("ran"):
            return "not-a-kill", "no test ran", 0
        self.ran = [Path(f) for f in answer.get("files", [])]
        self.secs = {t: s for t, s in answer.get("secs_by_test", {}).items() if t not in self.left_out}
        self.longest_setup = answer.get("longest_setup", 0.0)
        if len(self.cold_only) > len(self.secs):
            return "not-a-kill", (f"{len(self.cold_only)} tests fail or hang when forked and pass cold, such as "
                                  f"{min(self.cold_only)}"), passed
        self.all = list(self.secs)  # every test, in the order the baseline ran them: collection order
        cov = answer.get("coverage") or {}
        if "files" in cov or "lines" in cov:
            tests = cov["tests"]
            self.order = {t: i for i, t in enumerate(tests)}
            files = cov.get("files") or {os.path.realpath(self.targets[0]): cov["lines"]}
            self.covmaps = {f: {int(line): {tests[i] for i in idx} - self.left_out.keys() for line, idx in lines.items()}
                            for f, lines in files.items()}
            self.coverage_why = ""
        else:
            self.coverage_why = cov.get("none", "no coverage map")
        if self.cold_baseline is not None:
            outcome, why, cold_passed = self.cold_baseline
            if outcome != "survived":
                return "not-a-kill", f"the cold baseline beside it did not pass ({outcome}: {_short(why)})", passed
            if cold_passed and cold_passed != passed + len(self.cold_only):
                return "not-a-kill", f"the warm baseline passed {passed} tests and the cold one {cold_passed}", passed
            if why := self._slow(stall):
                return "not-a-kill", why, passed
        return "survived", f"{passed} passed", passed

    @property
    def covmap(self) -> dict[int, set[str]] | None:
        """The first target's map (one-file runs), or None with no coverage."""
        return None if self.covmaps is None else self.covmaps.get(os.path.realpath(self.targets[0]), {})

    def _slow(self, stall: float | None) -> str:
        """
        A mutant's limit comes from the baseline's seconds, so they must be the tests' own. When the warm baseline took
        far longer than the cold one, the tests run once more as a mutant's do: nothing beside them, no line tracing.
        Those seconds count instead (``again``). Still that slow: why the session is no use.
        """
        most = max(SLOW * self.cold_secs, self.cold_secs + SLOW_BY)
        if self.took <= most:
            return ""
        t = time.perf_counter()
        a = self._ask_all([{"op": "mutant", "src": None, "tests": self._listed(None), "stop": True, "times": True,
                            "timeout": most, "stall": stall}], most + 60)[0]
        secs = time.perf_counter() - t
        said = f"with nothing changed the tests took {self.took:.0f} s in the warm session and {self.cold_secs:.1f} s cold"
        if a.get("timeout"):
            return f"{said}, and ran past {most:.0f} s with nothing beside them"
        if "error" in a or a.get("failed"):
            return f"{said}, and did not pass with nothing beside them ({_short(a.get('why') or a.get('error') or '', 120)})"
        self.again = f"{said}; alone and without line tracing they took {secs:.1f} s, which sets the limit per mutant"
        self.took, self.secs, self.longest_setup = secs, a["secs_by_test"], a["longest_setup"]
        return ""

    def select(self, span: tuple[int, int] | None, control: bool = False, file: Path | None = None) -> list[str] | None:
        """
        The tests that ran any line of ``span`` of ``file`` (the first target when None) in the baseline, in collection
        order (a test may lean on one before it); None runs every test (no coverage map, or a mutant srcly cannot
        place). A control with no covering test runs every test, so it survives as cold does.
        """
        if self.covmaps is None or span is None:
            return None
        lines = self.covmaps.get(os.path.realpath(file or self.targets[0]), {})
        hit: set[str] = set()
        for line in range(span[0], span[1] + 1):
            hit |= lines.get(line, set())
        if not hit and control:
            return None
        return sorted(hit, key=lambda t: self.order.get(t, 0))

    def stall(self, tests: list[str] | None) -> float:
        """
        How long a mutant may stay in one of ``tests`` (every test when None) before srcly takes it for a hang and lets
        a cold run decide: ten times the slowest of them in the baseline, with the longest setup of any test, since a
        mutant's first test can have to build a fixture that another one built in the baseline.
        """
        slowest = max((self.secs.get(t, 0.0) for t in (self.all if tests is None else tests)), default=0.0)
        return max(STALL, 10 * (slowest + self.longest_setup))

    def mutants(self, jobs: list[tuple], timeout: float, stop: bool = True, stall: bool = False) -> list[dict]:
        """
        One answer per (mutated source, tests) or (mutated source, tests, file): failed/why/passed/ran/tests_run and the
        first failure's evidence, or refused, timeout or error. ``file`` is the target the source replaces (the first when left out).
        Each child stops at its first failing test unless ``stop`` is false, and with ``stall`` when one test hangs.
        """
        return self._ask_all([{"op": "mutant", "src": j[0], "tests": self._listed(j[1]), "stop": stop, "timeout": timeout, "floor": floor,
                               **({"stall": self.stall(j[1])} if stall else {}),
                               **({"file": str(j[2])} if len(j) > 2 and j[2] is not None else {})}
                              for j in jobs], timeout + 60)

    def _listed(self, tests: list[str] | None) -> list[str] | None:
        return self.all if tests is None and self.left_out else tests

    def all_tests(self) -> list[str]:
        return self.all

    def checks(self, tests: list[list[str]], timeout: float) -> list[dict]:
        """The same tests, unmutated and in the same order: a kill whose failing test fails here too is not the mutant's."""
        return self._ask_all([{"op": "mutant", "src": None, "tests": self._listed(t), "stop": True, "timeout": timeout} for t in tests],
                             timeout + 60)

    def restored(self) -> None:
        pass

    def close(self) -> None:
        self.worker.close()
        if self.cold is not None:
            self.cold.close()
