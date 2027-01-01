"""
``srcly mutate``: the copy, the run loop and the report.

The checkout is never written. One scratch copy per run holds the Git files (tracked and untracked, not
ignored), with each ``node_modules`` the copy's own folder of links to the checkout's packages (#797). Each ``.venv`` and ``venv``, and each ignored
venv by another name (``pyvenv.cfg`` at the top of an ignored folder or one level down, such as direnv's
``.direnv/python-3.x``, #732), is the copy's own folder of links to the checkout venv's entries, so a tool that
removes and recreates the venv (``uv run`` when its interpreter is gone, #712) removes the copy's links, never
the checkout's files. The test command must not install through those links (``runners.NO_INSTALL``), and every
path in its environment that names the checkout names the copy (``runners.copy_env``, #728), as does each
leading ``env A=b`` word of the test command (``runners.copy_cmd``, #733); ``Integrity`` stops the run loudly if
the linked folders' links, their top files or ``git status`` change anyway. Each mutant is written into the
copy's file, run, and the file is restored. Before each mutant the copy's file must equal the checkout's, or the
run stops. Every end (SIGINT and SIGTERM too) passes through ``lifecycle.Lifecycle``, which kills the test processes,
removes the copy and writes the receipt.

The run is N/A, with the reason, never "0 survivors", when no test is listed, when the tests fail
before any mutant, or when the control survives (no test fails when the function throws).
"""

from __future__ import annotations

import ast
import collections
import contextlib
import functools
import hashlib
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterator

from app.services.mutate import against, caller, callers, confirm, copies, holdout, judgments, lifecycle, probe, progress, reaper, resume
from app.services.mutate import mutants as gen
from app.services.mutate import runners, weakest
from app.services.mutate import whole as whole_files
from app.services.mutate.git_program import git

LINKED = {"node_modules", ".venv", "venv"}
STALL = 120.0  # seconds one test may run with nothing changed, without --timeout
BASELINE_LIMIT = 600.0  # seconds for the unmutated run
MIN_LIMIT = 5.0
NA_EXIT = 3
SCHEMA = 2  # the receipt's version: a new field keeps it, a changed or removed one raises it


@dataclass
class Row:
    kind: str
    line: int
    old: str
    new: str
    outcome: str
    why: str
    secs: float
    id: str = ""
    failed: list[str] | None = None  # the tests that failed: every kill names them
    source: str = "srcly"  # srcly (its own operators), patch or replace
    name: str = ""  # the patch file, or the --replace text cut short
    function: str | None = None  # the function whose control covers it; None outside any function
    statement: int = 0  # the first line of its statement: the report groups survivors by it


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run([git(), *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def git_top(cwd: Path) -> Path:
    try:
        return Path(_git(cwd, "rev-parse", "--show-toplevel").strip()).resolve()
    except (subprocess.CalledProcessError, FileNotFoundError):
        raise SystemExit("srcly mutate: run it inside a Git checkout (it copies the files Git lists)")


def parse_at(at: str, cwd: Path, top: Path | None = None) -> tuple[Path, str]:
    """
    ``file::symbol``, ``file:symbol`` or ``file@line`` (the innermost function around that line; the symbol is then
    ``@<line>``). The file is relative to the current folder, else to the Git root ``top``, as ``srcly changes`` and
    ``git diff`` print it.
    """
    file, sep, symbol = at.partition("::")
    if not sep:
        file, sep, symbol = at.rpartition(":")
    if not sep and (m := re.fullmatch(r"(.+)@(\d+)", at)):
        file, sep, symbol = m.group(1), "@", "@" + m.group(2)
    if not sep or not file or not symbol:
        raise SystemExit(f"srcly mutate: --at {at}: give <file>:<symbol> or <file>@<line>, such as "
                         "src/query.ts:compareKeys")
    for base in (cwd, top) if top is not None else (cwd,):
        path = (base / file).resolve()
        if path.is_file():
            return path, symbol
    raise SystemExit(f"srcly mutate: --at {at}: {file} is not a file")


def _venvs(src: Path) -> list[Path]:
    """
    ``src`` if it is a venv (``pyvenv.cfg`` at its top), else the venvs one level down (direnv's ``.direnv/python-3.x``).
    A folder srcly cannot search (a database volume) holds none: ``os.path.isfile`` never raises, where
    ``Path.is_file`` does on Python 3.13.
    """
    if os.path.isfile(src / "pyvenv.cfg"):
        return [src]
    try:
        entries = list(os.scandir(src))
    except OSError:
        return []
    return sorted(Path(e.path) for e in entries if os.path.isfile(os.path.join(e.path, "pyvenv.cfg")))


def copy_checkout(top: Path, dest: Path, workspace_in_copy: bool = False) -> list[Path]:
    """
    Copy the Git files of ``top`` into ``dest``; return the checkout's dependency folders it linked. A folder that
    another tool removes or rebuilds while srcly reads it (a venv, an install) stops the run with that reason (#824).
    ``workspace_in_copy`` links each workspace package in a ``node_modules`` to the copy's folder (``srcly fix
    --verify``, which also copies their ignored build folders); else to the checkout's, whose ``dist`` is built.
    """
    try:
        return _copy_checkout(top, dest, workspace_in_copy)
    except OSError as e:
        where = os.path.relpath(e.filename, top) if isinstance(e.filename, str) and e.filename.startswith(str(top)) else e.filename
        raise SystemExit(f"srcly: {where} changed while srcly copied the checkout ({e.strerror or e}); another tool "
                         "(an install, a venv rebuild) may be writing it. Run it again once that is done.") from None


def _copy_checkout(top: Path, dest: Path, workspace_in_copy: bool) -> list[Path]:
    def lines(*args: str) -> list[str]:
        return [x for x in _git(top, *args).split("\0") if x]

    made: dict[Path, bool] = {}
    linked: list[Path] = []
    dest.mkdir(parents=True, exist_ok=True)
    own = Path(os.path.realpath(dest))
    links: list[tuple[Path, Path]] = []

    def parent(p: Path) -> bool:
        """
        Make ``p``'s folder; False when ``p`` is there already or its folder is a link out of the copy (a linked venv
        or submodule, #820): srcly never writes through a link into the checkout.
        """
        if p.parent not in made:
            near = next(a for a in (p.parent, *p.parent.parents) if os.path.lexists(a))
            made[p.parent] = Path(os.path.realpath(near)).is_relative_to(own)
            if made[p.parent]:
                p.parent.mkdir(parents=True, exist_ok=True)
        return made[p.parent] and not os.path.lexists(p)

    for rel in lines("ls-files", "-z", "-co", "--exclude-standard"):
        src, out = top / rel, dest / rel
        if src.is_symlink():
            links.append((src, out))  # last, once the copy holds the venvs a link may name
        elif src.is_file():
            if parent(out):
                copies.copy_file(src, out)
        elif src.is_dir():  # a submodule
            if parent(out):
                os.symlink(src, out)
    for rel in lines("ls-files", "-z", "-oi", "--exclude-standard", "--directory"):
        src, out = top / rel.rstrip("/"), dest / rel.rstrip("/")
        if src.name == "node_modules" and src.is_dir():
            # A dependency folder (or a link to one): the copy's own folder of links, never a copy (#797).
            if parent(out):
                _link_node_modules(src, out, dest if workspace_in_copy else None, top)
                linked.append(src)
        elif src.is_dir() and (venvs := [src] if src.name in LINKED else _venvs(src)):
            # A venv, or a folder of them: the copy's own folder, linking each entry, so removing it leaves the
            # checkout's. `uv run --active` recreates the venv VIRTUAL_ENV names, wherever it is (#732).
            for venv in venvs:
                out = dest / venv.relative_to(top)
                if parent(out):
                    _link_venv(venv, out)
                    linked.append(venv)
        elif rel.endswith("/"):
            continue
        elif src.is_file() and not src.is_symlink() and src.stat().st_size < 1_000_000:
            # Small ignored files a test may read, such as `.env.test`.
            if parent(out):
                copies.copy_file(src, out)
    # A link that names the checkout by its absolute path names the copy, as an environment path does (#771).
    to_copy = runners.to_copy(top, dest)
    for src, out in links:
        if parent(out):
            os.symlink(to_copy(os.readlink(src)), out)
    return linked


# Dot entries of a ``node_modules`` that the copy links; the others (``.vite``, ``.vite-temp``, ``.cache``) are tool
# caches, the copy's own, so a tool that writes them writes the copy, never the checkout (#797).
NODE_KEEP = {".bin", ".pnpm", ".modules.yaml"}


def _link_node_modules(src: Path, out: Path, copy: Path | None, top: Path, scoped: bool = False) -> None:
    """
    The copy's own ``node_modules`` folder ``out`` for the checkout's ``src``: a link to each package, a scoped
    folder (``@types``) as a folder of links, and no tool cache. With ``copy``, a workspace package (a link that
    resolves into the checkout, outside any ``node_modules``) links to the copy's folder instead.
    """
    out.mkdir()
    for e in os.scandir(src):
        if not scoped and e.name.startswith(".") and e.name not in NODE_KEEP:
            continue
        if not scoped and e.name.startswith("@") and e.is_dir(follow_symlinks=False):
            _link_node_modules(Path(e.path), out / e.name, copy, top, scoped=True)
            continue
        target = Path(e.path)
        if copy is not None and e.is_symlink():
            real = target.resolve()
            if real.is_relative_to(top) and "node_modules" not in real.relative_to(top).parts:
                target = copy / real.relative_to(top)
        os.symlink(target, out / e.name)


def _link_venv(venv: Path, out: Path) -> None:
    """The copy's own folder ``out`` for ``venv``: a link to each entry, so removing it leaves the checkout's."""
    out.mkdir(parents=True)
    for e in os.scandir(venv):
        os.symlink(e.path, out / e.name)


def link_named_venvs(top: Path, copy: Path, named: dict[str, str]) -> list[Path]:
    """
    Each venv in the checkout that a path in ``named`` names (``VIRTUAL_ENV``, a ``PATH`` entry, an ``env
    UV_PROJECT_ENVIRONMENT=`` word: a label → its value), at any depth and in any spelling (``runners.Checkout``),
    gets the copy's own folder of links, as ``copy_checkout`` gives one to an ignored venv near the top. Without it
    the path keeps naming the checkout's venv, which ``uv run`` recreates there (#739). Returns the venvs it linked,
    for ``Integrity``. Stops the run when the copy can reach the venv's folder only through a link into the
    checkout (a submodule): it cannot have its own there.
    """
    where = runners.Checkout(top)
    own = copy.resolve()
    linked: list[Path] = []
    for label, value in named.items():
        for part in value.split(os.pathsep):
            if not os.path.isabs(part) or (rel := where.place(part)) is None:
                continue
            # The venv's real place, so a link inside the checkout (`env -> .cache/envs/py`) counts as its target.
            rel = where.place(str((top / rel).resolve()))
            venv = next((f for f in ([rel, *rel.parents] if rel else []) if f.parts and os.path.isfile(top / f / "pyvenv.cfg")), None)
            if venv is None:
                continue
            out = copy / venv
            if os.path.isdir(out) and Path(os.path.realpath(out)).is_relative_to(own):
                continue  # the copy's own already
            near = next(a for a in (out, *out.parents) if os.path.lexists(a))
            if near == out or not Path(os.path.realpath(near)).is_relative_to(own):
                raise SystemExit(
                    f"srcly mutate: {label} names the venv {venv.as_posix()}, which the copy reaches only through a link into "
                    f"the checkout ({os.path.relpath(near, copy)}), so srcly cannot give the copy its own, and a tool that "
                    "recreates the venv (uv run) would write the checkout's. srcly stopped before it ran anything.")
            _link_venv(top / venv, out)
            linked.append(top / venv)
    return linked


TEMP_LINK = re.compile(r"(^|/)srcly-mutate-[^/]+(/|$)")
# Run where the lockfile is; pnpm needs confirmModulesPurge off to reinstall with no TTY.
REPAIR = (
    ("pnpm-lock.yaml", "pnpm install --offline --config.confirmModulesPurge=false"),
    ("package-lock.json", "npm install --prefer-offline"),
    ("yarn.lock", "yarn install --offline"),
    ("bun.lock", "bun install"),
    ("bun.lockb", "bun install"),
    ("uv.lock", "uv sync"),
)


class Integrity:
    """
    The checkout before and after the test command runs. srcly reads, cheaply:

    - the checkout's dependency folders that the copy links to: every link two levels down (a package, a
      scoped package, a .bin entry), the links in pnpm's ``.pnpm/<id>/node_modules``, and the bytes of each
      top file (pnpm's ``.modules.yaml``, ``pyvenv.cfg``);
    - ``git status``, with the size and mtime of each file it lists.

    A link into a ``srcly-mutate-*`` folder stops the run before it starts (an earlier run left it) and
    after it ends. A change means the test command wrote the checkout, most likely by installing through
    the copy's link (#692): srcly stops, names what changed and prints the repair command.
    """

    def __init__(self) -> None:
        self.top: Path | None = None
        self.dirs: list[Path] = []
        self.before: dict[str, str] = {}
        self.status: dict[str, str] = {}

    def watch(self, top: Path, dirs: list[Path]) -> None:
        self.top, self.dirs = top, dirs
        self.before, self.status = self.read_links(), self.read_status()
        bad = self.into_temp(self.before)
        if bad:
            msg = (f"srcly mutate: {len(bad)} links in the checkout point into a srcly temp copy that an earlier run "
                   f"removed: {_some(bad)}. srcly stopped before it ran anything. {self.repair(bad)}")
            self.top = None  # nothing ran: no check at the end
            raise SystemExit(msg)

    def read_links(self) -> dict[str, str]:
        state: dict[str, str] = {}

        def scan(folder: Path, depth: int) -> None:
            try:
                entries = list(os.scandir(folder))
            except OSError as e:
                state[os.path.relpath(folder, self.top)] = f"unreadable: {e.strerror}"
                return
            for e in entries:
                key = os.path.relpath(e.path, self.top)
                if e.is_symlink():
                    state[key] = "-> " + os.readlink(e.path)
                elif e.is_dir():
                    if depth == 1 and e.name == ".pnpm":
                        # pnpm's store: each package's own node_modules, and the hoisted .pnpm/node_modules.
                        for pkg in os.scandir(e.path):
                            nm = Path(pkg.path) if pkg.name == "node_modules" else Path(pkg.path, "node_modules")
                            if pkg.is_dir(follow_symlinks=False) and nm.is_dir():
                                scan(nm, 1)
                    elif depth == 1:
                        scan(Path(e.path), 2)
                elif depth == 1 and e.is_file() and folder in self.dirs:
                    try:
                        state[key] = hashlib.sha256(Path(e.path).read_bytes()).hexdigest()
                    except OSError as err:
                        state[key] = f"unreadable: {err.strerror}"

        for d in self.dirs:
            scan(d, 1)
            # A linked venv's installed packages, by name (a dist-info name carries the version): an install or a sync
            # through the copy's ``lib`` link adds, removes or renames one (#823).
            for site in sorted(d.glob("lib/python*/site-packages")):
                try:
                    for e in os.scandir(site):
                        if e.name == "__pycache__":
                            continue  # bytecode a stray import writes, not an install
                        state[os.path.relpath(e.path, self.top)] = "-> " + os.readlink(e.path) if e.is_symlink() else "entry"
                except OSError as err:
                    state[os.path.relpath(site, self.top)] = f"unreadable: {err.strerror}"
        return state

    def read_status(self) -> dict[str, str]:
        try:
            out = subprocess.run([git(), "--no-optional-locks", "status", "--porcelain", "-z"], cwd=self.top, capture_output=True, text=True,
                                 check=True).stdout
        except (subprocess.CalledProcessError, OSError):
            return {}
        status: dict[str, str] = {}
        for entry in out.split("\0"):
            if len(entry) < 4:
                continue  # empty, or the source path of a rename
            rel = entry[3:]
            if judgments.is_ours(rel):
                continue
            try:
                st = os.lstat(self.top / rel)
                status[rel] = f"{entry[:2]} {st.st_size} {st.st_mtime_ns}"
            except OSError:
                status[rel] = f"{entry[:2]} gone"
        return status

    @staticmethod
    def into_temp(links: dict[str, str]) -> list[str]:
        return sorted(k for k, v in links.items() if v.startswith("-> ") and TEMP_LINK.search(v[3:]))

    def repair(self, changed: list[str]) -> str:
        """The install command for each dependency folder that changed, run where its lockfile is."""
        cmds: list[str] = []
        for d in self.dirs:
            rel = os.path.relpath(d, self.top)
            if not any(k.startswith(rel + "/") for k in changed):
                continue
            python = d.name != "node_modules"
            locks = [(f, c) for f, c in REPAIR if (f == "uv.lock") == python]
            folder, hit = d.parent, None
            while hit is None:
                hit = next((c for f, c in locks if (folder / f).exists()), None)
                if folder == self.top or folder == folder.parent:
                    break
                folder = folder.parent
            cmd = hit or (f"recreate {rel}" if python else "your package manager's install")
            where = os.path.relpath(folder, self.top) if hit else "."
            line = cmd if where == "." else f"(cd {where} && {cmd})"
            if line not in cmds:
                cmds.append(line)
        return f"Repair, from {self.top}: " + "; ".join(cmds) + "." if cmds else ""

    def check(self) -> None:
        if self.top is None:
            return
        links, status = self.read_links(), self.read_status()
        changed = sorted(k for k in self.before.keys() | links.keys() if self.before.get(k) != links.get(k))
        temp = self.into_temp(links)
        edited = sorted(k for k in self.status.keys() | status.keys() if self.status.get(k) != status.get(k))
        if not (changed or temp or edited):
            return
        # Only the test command, running in the copy, can point a checkout link into the copy. Any other change may be
        # the test command writing through a link or another tool, such as an install in another terminal (#814).
        parts = []
        if temp:
            parts.append(f"the test command left {len(temp)} links in the checkout pointing into srcly's removed copy: "
                         f"{_some(temp)}")
        other = [k for k in changed if k not in temp]
        if other:
            parts.append(f"{len(other)} {'other ' if temp else ''}links or files in the checkout's dependency folders, "
                         f"which the copy links to, changed during the run: {_some(other)} (the test command installing "
                         "through the copy, or another tool such as an install in another terminal)")
        if edited:
            parts.append(f"the checkout's git status changed ({len(edited)} files: {_some(edited)}); if you or another "
                         "tool edited them during the run, ignore this part, else check them with git diff")
        repair = self.repair(sorted(set(changed) | set(temp)))
        self.top = None  # say it once
        raise SystemExit(
            "srcly mutate: " + "; ".join(parts) + ". srcly stopped: the tests ran against changing dependencies. "
            + (f"The checkout's installs may now be broken. {repair} " if repair else "")
            + ("Report the command at https://github.com/byronwall/srcly/issues." if temp else ""))


def _some(items: list[str], n: int = 5) -> str:
    return ", ".join(items[:n]) + (f" and {len(items) - n} more" if len(items) > n else "")


def plain_copy(copy: Path, rel: str, src: bytes) -> None:
    """Stop unless ``rel`` in ``copy`` is a file of its own, inside it, with the checkout's bytes: srcly writes mutants there."""
    target = copy / rel
    if target.is_symlink() or not target.resolve().is_relative_to(copy.resolve()) or target.read_bytes() != src:
        raise SystemExit(f"srcly mutate: the copy of {rel} is not a plain copy of the checkout's file")


class Clock:
    """
    Writes files of the copy ``root``. Each write gets a later mtime, so no cache keyed on (mtime, size) can mistake a
    mutant for another. A test may have put a link to the checkout's file in its place: srcly never writes through one.
    """

    def __init__(self, root: Path) -> None:
        self.last, self.root = 0, Path(os.path.realpath(root))

    def write(self, path: Path, data: bytes) -> None:
        if path.is_symlink() or not Path(os.path.realpath(path)).is_relative_to(self.root):
            raise SystemExit(f"srcly mutate: the tests replaced {path.name} in srcly's copy with a link, which srcly does not write through; stopped")
        path.write_bytes(data)
        self.last = max(time.time_ns(), self.last + 1_000_000_000)
        os.utime(path, ns=(self.last, self.last))


def _one_line(text: str, n: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


# A folder holds the runner's config when it holds one of these (a name ending in "." is a prefix).
RUNNER_CONFIG = {
    "vitest": ("vitest.config.", "vite.config.", "vitest.workspace."),
    "pytest": ("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini", "conftest.py"),
    "node": ("package.json",),
    "bun": ("bunfig.toml", "package.json"),
}


def run_folder(kind: str, cwd: Path, path: Path) -> Path:
    """
    The folder the tests run from: the current folder, unless it holds no config for the runner and a
    folder between it and the file does (a monorepo root with no Vitest config): then the nearest one.
    """
    def has(folder: Path) -> bool:
        try:
            names = os.listdir(folder)
        except OSError:
            return False
        return any(n.startswith(c) if c.endswith(".") else n == c for c in RUNNER_CONFIG[kind] for n in names)

    if has(cwd):
        return cwd
    for folder in path.parents:
        if folder == cwd or not folder.is_relative_to(cwd):
            break
        if has(folder):
            return folder
    return cwd


@dataclass
class Candidate:
    source: str  # refs, --tests, or callers (n hops)
    tests: list[str]  # Git-root-relative
    callers: list[str]


def run(at: str | list[str] | None, cmd: list[str], *, tests: list[str] | None = None, cold: bool = False,
        timeout: float | None = None, limit: int | None = None, fmt: str = "md", list_only: bool = False,
        patches: list[str] | None = None, replaces: list[str] | None = None, replay: str | None = None,
        receipt: str | None = None, jobs: int | None = None, changed: bool = False, base: str | None = None,
        max_functions: int | None = None, undo: str | bool | None = None, budget: float | None = None,
        whole_function: bool = False, carry_on: str | None = None, within: list[str] | None = None,
        hold_out: float | None = None, held_out: str | None = None, no_confirm: bool = False,
        confirm_run: str | None = None, top: int | None = None, ids: list[str] | None = None, needs_cold: bool = False,
        probing: probe.Probe | None = None, compare: str | None = None) -> int:
    """
    One run: ``--at``'s own mutants, the caller-written ``--patch`` and ``--replace`` mutants, or both, on one file;
    or ``--replay`` one recorded mutant; or one session for several functions: every function a diff changed
    (``changed``), every function of some files (``within``), or several ``--at``. Every run prints its report (or JSON receipt), writes the receipt to
    ``receipt`` when given, and records each mutant it planned for ``--replay``. With a
    base, only srcly's own mutants of statements the change touches run, unless ``whole_function``. ``undo``
    puts the edits of a change back instead (``undo.py``): True for the uncommitted change or ``base``'s, else a commit.
    ``carry_on`` is a recorded run to go on with (``--resume``): what to mutate, the command and the tests are its own.
    ``hold_out`` sets a percent of the mutants aside, and ``held_out`` runs the ones a recorded run set aside (``holdout.py``).
    ``no_confirm`` leaves the cold runs of the mutants out, and ``confirm_run`` gives a recorded run's its
    cold runs: all of them, the first ``top``, those in ``ids`` or only the ``needs_cold`` ones (``confirm.py``).
    ``probing`` runs a command of the caller's on each survivor (``probe.py``). ``compare`` is a recorded run whose
    mutants run again in a run of their own, to say what the tests catch now (``against.py``).
    """
    here = Path.cwd().resolve()
    asked = {"at": at, "cmd": cmd, "tests": tests, "cold": cold, "timeout": timeout, "limit": limit, "patches": patches,
             "replaces": replaces, "changed": changed, "base": base, "max_functions": max_functions, "whole": whole_function,
             "within": within, "hold_out": hold_out, "held": None, "against": None}
    # Paths the caller gave are the caller's, also when --replay runs from the recorded folder.
    if receipt:
        receipt = str(here / receipt)
    result: dict = {"schema": SCHEMA}
    # Every exit, a stop or a crash too, leaves through the lifecycle: it closes what the run made and writes the
    # receipt and the --replay records (lifecycle.py).
    done = None
    ended: BaseException | None = None  # raised again once the report of what finished is out
    try:
        with lifecycle.Lifecycle(result, receipt) as life:
            old = None
            life.probe = probing
            if probing and (undo or list_only):
                raise SystemExit("srcly mutate: --probe runs on survivors; give no --undo or --list with it")
            chosen = None
            if (top or ids or needs_cold) and not confirm_run:
                raise SystemExit("srcly mutate: --top, --id and --needs-cold choose the mutants of --confirm")
            if confirm_run:
                if list_only or replay or undo or carry_on or held_out or compare or no_confirm or any(v for k, v in asked.items() if k != "timeout"):
                    raise SystemExit("srcly mutate: --confirm runs a recorded run's mutants as it was asked; give only --top, --id, "
                                     "--needs-cold, --budget, --jobs, --timeout, --probe, --format or --receipt with it")
                if ids and (top or needs_cold):
                    raise SystemExit("srcly mutate: --id names the mutants; give no --top or --needs-cold with it")
                old = resume.load(confirm_run, here, no_verdict=True)
                life.own("record", old.close)
                chosen = confirm.Chosen(old, top, ids, needs_cold)
                asked = {**asked, **old.asked["asked"], **({"timeout": timeout} if timeout is not None else {})}
                here = Path(old.asked["cwd"])
                os.chdir(here)
            was = None
            if compare:
                may = ("timeout", "tests")
                if list_only or replay or undo or carry_on or held_out or any(v for k, v in asked.items() if k not in may):
                    raise SystemExit("srcly mutate: --against runs a recorded run's mutants as it was asked; give only --tests, --budget, "
                                     "--jobs, --timeout, --no-confirm, --probe, --format or --receipt with it")
                was = against.Against(compare, here)
                again, folder = was.asked(here)
                given = {"timeout": timeout} if timeout is not None else {}
                if tests:
                    given["tests"] = [str(here / t) for t in tests]
                asked = {**asked, **again, **given, "against": was.id}
                here = folder
                os.chdir(here)
            if carry_on or held_out:
                may = ("timeout", "tests") if held_out else ("timeout",)
                if list_only or replay or undo or (carry_on and held_out) or any(v for k, v in asked.items() if k not in may):
                    raise SystemExit(f"srcly mutate: {'--held-out' if held_out else '--resume'} goes on with a recorded run as it was "
                                     f"asked; give only --budget, --jobs, --timeout, {'--tests, ' if held_out else ''}--format or "
                                     "--receipt with it")
                old = resume.load(carry_on or held_out, here, held=bool(held_out))
                life.own("record", old.close)
                if carry_on:
                    jobs = jobs or old.asked.get("jobs")
                given = {"timeout": timeout} if timeout is not None else {}
                if tests:
                    given["tests"] = [str(here / t) for t in tests]
                asked = {**asked, **old.asked["asked"], **given}
                here = Path(old.asked["cwd"])
                os.chdir(here)
                if held_out:
                    asked, old = {**asked, "hold_out": None, "held": old.asked["held"], "against": None}, None  # a run of its own
                elif asked["against"]:
                    was = against.Against(asked["against"], here)
            if no_confirm and (undo or replay or asked["cold"]):
                raise SystemExit("srcly mutate: --no-confirm leaves out the cold runs after a run in memory; give no --cold, --undo or "
                                 "--replay with it")
            hold = chosen or holdout.Holdout(None if was else asked["hold_out"], asked["held"])
            if hold.percent is not None and (undo or replay):
                raise SystemExit("srcly mutate: --hold-out sets srcly's own mutants aside; give no --undo or --replay with it")
            wrote = [*(old.asked.get("receipts", []) if old else []), *([receipt] if receipt else [])]
            if old and probing:
                wrote += probing.new_since(old)
            done = life.progress = progress.Progress(None if replay else {"cwd": str(here), "asked": asked, "receipts": wrote, "jobs": jobs}
                                                     | ({k: old.asked.get(k) for k in ("order", "finished")} if chosen else {}),
                                                     None if undo else budget, life.started, old, hold, no_confirm, was)
            try:
                code = _start(life, result, here, fmt=fmt, list_only=list_only, replay=replay, jobs=jobs, undo=undo,
                              budget=budget, **{k: v for k, v in asked.items() if k not in ("hold_out", "held", "against")} | ({"cold": True} if chosen else {}))
            finally:
                done.end(result)
                confirm.end(result)
            life.to("report")
            if done.stopped is not None:
                raise done.stopped
    except (KeyboardInterrupt, SystemExit) as e:
        if done is None or not done.done:
            raise
        # Rows finished: the report comes first, then the interrupt, the stop or the checkout check's complaint.
        ended, code = e, 1
    planned = result.pop("_list", False)
    try:
        if fmt == "json":
            report = lifecycle.receipt_json(result)
        elif "undo" in result:
            from app.services.mutate.undo import report as undo_report

            report = undo_report(result)
        elif "functions" in result:
            report = _format_many(result, planned)
        else:
            report = _format_plan(result) if planned else _format(result)
    except Exception as e:  # noqa: BLE001 - whatever the formatter hit, the finished run is kept and named
        kept = receipt or str(lifecycle.write_atomically(
            Path(tempfile.gettempdir()) / f"srcly-mutate-{os.getpid()}.json", lifecycle.receipt_json(result)))
        print(f"srcly mutate: the run finished but its report failed ({type(e).__name__}: {e}); the receipt is {kept}",
              file=sys.stderr)
        if ended is not None:
            raise ended
        return code or 1
    print(report, flush=True)
    if ended is not None:
        raise ended
    return code


def _start(life, result, here, *, at, cmd, tests, cold, timeout, limit, fmt, list_only, patches, replaces, replay, jobs,
           changed, base, max_functions, undo=None, budget=None, whole=False, within=None) -> int:
    """The run from its arguments to its last mutant; ``run`` owns its end."""
    ats = [a for a in (at if isinstance(at, list) else [at]) if a]
    if undo and (ats or changed or within or patches or replaces or replay or limit):
        raise SystemExit("srcly mutate: --undo puts back the edits of a change; give no --at, --in, --changed, --patch, --replace, "
                         "--replay or --limit with it")
    if within and (ats or changed):
        raise SystemExit("srcly mutate: --in mutates every function of a file or folder; give no --at or --changed with it")
    many = changed or bool(within) or len(ats) > 1
    if many and (patches or replaces or replay):
        raise SystemExit("srcly mutate: --in, --changed and several --at run srcly's own mutants; run --patch, --replace and "
                         "--replay once per function")
    if changed and ats:
        raise SystemExit("srcly mutate: --changed mutates the diff's functions; give --at in a run of its own")
    if max_functions and not changed:
        raise SystemExit("srcly mutate: --max-functions goes with --changed")
    at = ats[0] if ats else None
    if tests:
        tests = [str(here / t) for t in tests]
    record = None
    if replay:
        if at or patches or replaces:
            raise SystemExit("srcly mutate: --replay runs one recorded mutant; give no --at, --patch or --replace with it")
        record = caller.load(replay, here)
        folder = Path(record["cwd"])
        if not folder.is_dir():
            raise SystemExit(f"srcly mutate: --replay {replay}: the folder it ran from is gone: {folder}")
        os.chdir(folder)
        cmd = cmd or record.get("command") or []
        tests = tests or record.get("tests") or None
        if record["source"] == "undo":
            from app.services.mutate import undo as undo_run

            return undo_run.replay(result, record, cmd, tests, timeout, life)
        if record["source"] == "srcly":
            at = f"{record['file_shown']}:{record['symbol']}"
    if undo:
        from app.services.mutate import undo as undo_run

        return undo_run.run(result, None if undo is True else undo, base, cmd, tests, timeout, budget, list_only, life)
    jobs = jobs or default_jobs()
    if many:
        return _run_many(result, ats, changed, base, max_functions, cmd, tests, cold, timeout, limit, fmt, list_only,
                         jobs, life, whole, within or [])
    return _run(result, at, cmd, tests, cold, timeout, limit, fmt, list_only, patches or [], replaces or [], record,
                jobs, life, base, whole)


def _checkout(top: Path) -> dict:
    """The checkout the run read: its HEAD (None before the first commit) and whether it had uncommitted changes."""
    try:
        head = _git(top, "rev-parse", "HEAD").strip()
    except subprocess.CalledProcessError:
        head = None
    try:
        # No optional locks: a plain `git status` may write a refreshed .git/index into the user's checkout.
        dirty = bool(_git(top, "--no-optional-locks", "status", "--porcelain").strip())
    except subprocess.CalledProcessError:
        dirty = None
    return {"top": str(top), "head": head, "dirty": dirty}


def _version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("srcly")
    except PackageNotFoundError:
        return "dev"


@functools.lru_cache(maxsize=1)
def _srcly_commit() -> tuple[str | None, bool | None]:
    """
    The srcly commit this process runs: HEAD of the checkout it was imported from (and whether that checkout has
    uncommitted changes), else the commit a VCS install recorded. The version string only changes at a release, so a
    receipt needs this to say which build ran. ``(None, None)`` for a wheel from an index.
    """
    here = Path(__file__).resolve().parent
    try:
        top = Path(_git(here, "rev-parse", "--show-toplevel").strip())
        # Only when this file is srcly's own checkout, not some project that happens to hold a copy of it.
        if (top / "server" / "app" / "services" / "mutate").resolve() == here:
            head = _git(top, "rev-parse", "HEAD").strip()
            return head, bool(_git(top, "--no-optional-locks", "status", "--porcelain", "--untracked-files=no").strip())
    except (subprocess.CalledProcessError, OSError):
        pass
    try:
        from importlib.metadata import distribution

        direct = distribution("srcly").read_text("direct_url.json")
        commit = (json.loads(direct).get("vcs_info") or {}).get("commit_id") if direct else None
        return commit, None
    except Exception:  # noqa: BLE001 - no metadata, or a malformed file: the commit is unknown, not an error
        return None, None


def _srcly_fields() -> dict:
    """The receipt's build fields: the version, the commit, and whether the checkout had uncommitted changes."""
    commit, dirty = _srcly_commit()
    return {"srcly": _version(), "srcly_commit": commit, "srcly_dirty": dirty}


def default_jobs() -> int:
    """Half the cores, at most 8: the warm session's children and the cold runs share the machine with the parent."""
    return max(1, min(8, (os.cpu_count() or 2) // 2))


def _statements(path: Path, src: bytes) -> list[tuple[int, int]]:
    """Every Python statement's (first, last) line, for widening a mutant's lines to whole statements."""
    if path.suffix != ".py":
        return []
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return []
    return [(n.lineno, n.end_lineno or n.lineno) for n in ast.walk(tree) if isinstance(n, ast.stmt)]


def _innermost(stmts: list[tuple[int, int]], line: int) -> tuple[int, int]:
    """The shortest statement that holds `line`, or the line alone."""
    holding = [s for s in stmts if s[0] <= line <= s[1]]
    return min(holding, key=lambda s: s[1] - s[0]) if holding else (line, line)


@dataclass
class Change:
    """What the change did to one file, in the lines the file has now."""

    lines: set[int] = field(default_factory=set)  # added or edited
    outlived: set[int] = field(default_factory=set)  # what is left of each statement that lost a line (`gen.outlived`)
    gaps: set[int] = field(default_factory=set)  # the line after each place it only deleted at

    def touches(self, stmt) -> bool:
        """
        Whether it adds or edits a line of the statement that owns the lines ``stmt``, or deleted one of that statement's
        (an operand of a long condition, the last call of a chain, its `else`), or a line between two of them (in the body of
        a callback, for `delete-call`). A statement deleted from between two others touches neither.
        """
        return (not (self.lines.isdisjoint(stmt) and self.outlived.isdisjoint(stmt))
                or any(n in stmt and n - 1 in stmt for n in self.gaps))


def _change(top: Path, merge_base: str, rel: str) -> Change:
    """
    What the change did to ``rel`` (as it is now, uncommitted edits included) since ``merge_base``; every line of a file
    Git does not track yet is new. This decides which mutants run, so a Git failure
    stops the run, and nothing in the user's Git setup may change them: a path is a name, never a pattern
    (``[slug].tsx``), and a file marked ``-diff`` still has lines.
    """
    diff = ["-c", "diff.interHunkContext=0", "diff", "-M", "--no-ext-diff", "--no-textconv"]
    try:
        if not _git(top, "--literal-pathspecs", "ls-files", "-z", "--", rel):
            return Change(set(range(1, (top / rel).read_bytes().count(b"\n") + 2)))
        # A renamed file diffs against its old path, or every line would read as new.
        paths = [rel]
        parts = _git(top, *diff, "--name-status", "-z", merge_base).split("\0")
        i = 0
        while i < len(parts) - 1:
            two = parts[i][:1] in ("R", "C")  # status, old path, new path; else status, path
            if parts[i][:1] == "R" and parts[i + 2] == rel:
                paths = [parts[i + 1], rel]
            i += 3 if two else 2
        out = subprocess.run([git(), "--no-optional-locks", "--literal-pathspecs", *diff, "-U0", "--no-color", "--text", merge_base, "--", *paths],
                             cwd=top, capture_output=True, check=True).stdout.decode("utf-8", errors="replace")
        # Only a file with a deleted line had a text to delete it from.
        before = subprocess.run([git(), "cat-file", "blob", f"{merge_base}:{paths[0]}"], cwd=top, capture_output=True,
                                check=True).stdout if re.search(r"^@@ -\d+(,[1-9]\d*)? ", out, re.M) else b""
    except (subprocess.CalledProcessError, OSError) as e:
        raise SystemExit(f"srcly mutate: git could not say which lines of {rel} the change touches "
                         f"({_one_line(str(getattr(e, 'stderr', None) or e), 160)})") from None
    got, gone, moved = Change(), set(), []
    for m in re.finditer(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", out, re.M):
        old, k, new, n = (int(x) if x is not None else 1 for x in m.groups())
        got.lines.update(range(new, new + n))
        gone.update(range(old, old + k))
        if not n:
            got.gaps.add(new + 1)
        moved.append((old + k if k else old + 1, new + n if n else new + 1))  # the first line after the hunk, then and now
    if gone:
        for line in gen.outlived(top / rel, before, gone):
            then, now = next(((a, b) for a, b in reversed(moved) if a <= line), (0, 0))
            got.outlived.add(line - then + now)
    return got


def _scope(own: list, plan, change: Change, res: dict, whole: bool, replay: bool = False) -> list:
    """
    srcly's own mutants that run, the control always. With a change to limit to (``merge_base`` in ``res``), only those
    whose statement the change touches; ``whole`` keeps them all. ``res["scope"]`` says what was limited: the changed
    lines inside the function, those that no mutant sits on, and how many mutants were left out.
    """
    if replay:
        return own
    if not res.get("merge_base"):
        res["scope"] = {"mutants": "function", "why": "no base"}
        return own
    a, b = plan.lines
    here = {n for n in change.lines if a <= n <= b}
    kept = [m for m in own if m.kind == "control" or whole or change.touches(m.stmt)]
    held = {n for m in own if m.kind != "control" for n in m.stmt}
    res["scope"] = {"mutants": "function" if whole else "changed lines", "changed_lines": _ranges(here),
                    "without_mutant": _ranges(here - held), "left_out": len(own) - len(kept)}
    return kept


def _scope_na(t_res: dict, plan) -> tuple[str, str] | None:
    """``(na_reason, why)`` when the change's scope left a function with mutants none to run: never a pass."""
    scope = t_res.get("scope") or {}
    if not scope.get("left_out"):
        return None
    rest = f"{_n(scope['left_out'], 'mutant')} on other lines left out (--whole-function runs them)"
    if not scope["changed_lines"]:
        return "no-changed-line", (f"the change adds or edits no line of {plan.symbol} (it may only delete lines), so nothing "
                                   f"was tested; {rest}")
    return "change-not-mutable", (f"no operator can change the lines of {plan.symbol} that the change touches "
                                  f"({_spans(scope['changed_lines'])}), so nothing was tested; {rest}")


def _spans(ranges: list[list[int]]) -> str:
    return ", ".join(f"{a}–{b}" if a != b else str(a) for a, b in ranges) or "none"


def _merge_base(top: Path, base: str) -> str:
    try:
        return _git(top, "merge-base", "--end-of-options", base, "HEAD").strip()
    except subprocess.CalledProcessError:
        raise SystemExit(f"srcly mutate: --base {base}: no merge base with HEAD (is it a branch or commit here?)")


def _ranges(lines: set[int]) -> list[list[int]]:
    """``{3, 4, 5, 9}`` → ``[[3, 5], [9, 9]]``."""
    out: list[list[int]] = []
    for n in sorted(lines):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out


def _sid(rel_top: str, src: bytes, m) -> str:
    """srcly's own mutant's ID. Not the symbol (`--at f:clamp` and `--at f:clamp@1` name the same mutants); the
    column tells two comparisons on one line apart."""
    col = m.start - (src.rfind(b"\n", 0, m.start) + 1)
    return caller.mutant_id(rel_top, m.kind, [m.line, col, m.old, m.new])


def _plan_symbol(path: Path, symbol: str, at: str, shown: str, src: bytes):
    """The plan for ``symbol`` in ``path``: a name (``Outer.name``, ``name@line``), or ``@<line>``, the innermost named
    function around that line's first character."""
    if not symbol.startswith("@"):
        return gen.plan(path, symbol, shown)
    line = int(symbol[1:])
    starts = [0] + [i + 1 for i, b in enumerate(src) if b == 10]
    if not 1 <= line <= len(starts):
        raise SystemExit(f"srcly mutate: --at {at}: {shown} has {len(starts)} lines")
    text = src[starts[line - 1] :].split(b"\n", 1)[0]
    off = starts[line - 1] + len(text) - len(text.lstrip())
    f = gen.enclosing(path, src, off)
    if f is None and text.strip():
        # `export function f() {`: the line's first character is the export statement's, its last the function's.
        f = gen.enclosing(path, src, starts[line - 1] + len(text.rstrip()) - 1)
    # `"/api/run": (body) => run(body),` in a table inside `routes`: the line opens the handler, so it names the handler.
    own = gen.starting_in(path, src, line, line)
    if own is not None and (f is None or (f[1] < starts[line - 1] and gen.opens_line(path, src, starts[line - 1], own))):
        f = own
    if f is None:
        raise SystemExit(f"srcly mutate: --at {at}: line {line} of {shown} is in no named function")
    return gen.plan(path, f[0], shown, start=f[1])


def _acts(condition: str) -> bool:
    """Whether reading a Python condition can do more than give its value: change something (a call) or raise (a lookup)."""
    try:
        tree = ast.parse(f"({condition}\n)", mode="eval")
    except SyntaxError:
        return True
    return any(isinstance(n, (ast.Call, ast.Subscript, ast.BinOp, ast.NamedExpr, ast.Await, ast.Yield, ast.YieldFrom)) for n in ast.walk(tree))


def _own_spans(own: list, plan, path: Path, src: bytes) -> dict[int, tuple[int, int] | None]:
    """
    The lines whose tests can tell each of srcly's own mutants apart (the warm pytest session runs only those tests):
    its own mutant's text (a drop-guard's body, and its condition when that does something by itself), the whole function for the control. Only lines in the body count:
    the `def` line, decorators and module-level code run at import, before any test, so the map never holds them,
    and a mutant there (a default, a constant the function reads) runs every test (None). Coverage credits a
    statement that spans lines to the lines its bytecode names, so a mutant inside a multi-line string or call widens
    to the whole statement: more tests, never fewer.
    """
    spans: dict[int, tuple[int, int] | None] = {}
    body = (own[0].line, plan.lines[1]) if own and own[0].kind == "control" else None
    stmts = _statements(path, src)
    for m in own:
        if m.kind == "control":
            spans[id(m)] = tuple(plan.lines)
            continue
        span = (m.line, m.line + m.old.count("\n"))
        if m.kind == "drop-guard" and m.body is not None:
            span = (min(m.line, m.body[0]), m.body[1]) if _acts(m.old) else m.body
        if body and body[0] <= span[0] and span[1] <= body[1]:
            wide = (_innermost(stmts, span[0])[0], _innermost(stmts, span[1])[1])
            spans[id(m)] = wide if body[0] <= wide[0] and wide[1] <= body[1] else span
        else:
            spans[id(m)] = None
    return spans


def _run(result: dict, at, cmd, tests, cold, timeout, limit, fmt, list_only, patches, replaces, record, jobs, life,
         base=None, whole=False) -> int:
    cwd = Path.cwd().resolve()
    top = git_top(cwd)
    if not cwd.is_relative_to(top):
        raise SystemExit("srcly mutate: run it inside a Git checkout")
    specs = caller.from_args(patches, replaces, cwd, top)
    if record is not None and record["source"] != "srcly":
        specs = [(top / record["file"], record["source"], record["name"],
                  [(e["find"].encode(), e["put"].encode(), e["at_line"]) for e in record["edits"]],
                  f"--replay {record['id']}")]
    if not at and not specs:
        raise SystemExit("srcly mutate: give --at <file>:<symbol>, --patch <diff> or --replace <file>:<old>::<new>")
    files = {p for p, *_ in specs}
    symbol = None
    if at:
        path, symbol = parse_at(at, cwd, top)
        files.add(path)
    if len(files) > 1:
        names = ", ".join(sorted(os.path.relpath(f, cwd) for f in files))
        raise SystemExit(f"srcly mutate: one file per run, and these mutants change {len(files)} ({names}); "
                         "run srcly mutate once per file")
    path = next(iter(files))
    if not path.is_relative_to(top):
        raise SystemExit(f"srcly mutate: run it inside the checkout that holds {path}")
    rel_top = path.relative_to(top).as_posix()
    shown = os.path.relpath(path, cwd)
    if specs and gen.language(path) is None:
        raise SystemExit(f"srcly mutate: {shown}: srcly mutate reads TypeScript, JavaScript and Python files only")
    src = path.read_bytes()
    cms = [caller.build(kind, name, p, top, src, hunks, what) for p, kind, name, hunks, what in specs]
    notes: list[str] = []
    file_sha = hashlib.sha256(src).hexdigest()
    if record is not None and record["source"] != "srcly" and record.get("file_sha") != file_sha:
        # The file changed since the run. An old text that occurs more than once was placed by its line, which may now
        # hold the other one: same line, same text, so the same ID, and another mutant. Only a unique one is safe.
        if any(e.by_line for e in cms[0].edits):
            raise SystemExit(f"srcly mutate: --replay {record['id']}: its old text occurs more than once and the file "
                             "changed since it ran, so the recorded line no longer picks the same one for certain; run "
                             "it again with --patch or --replace")
        if cms[0].id != record["id"]:
            notes.append(f"the file changed since {record['id']} ran: it is now at line {cms[0].line}, as {cms[0].id}")
            result["replayed_as"] = cms[0].id
    # The function around each caller-written mutant (its name and first byte): its control proves the tests run it.
    found = {cm.id: gen.enclosing(path, *cm.where(src)) for cm in cms}
    first = next((f for f in found.values() if f), None)
    if symbol is not None:
        plan = _plan_symbol(path, symbol, at, shown, src)
    elif first is not None:
        plan = gen.plan(path, first[0], shown, start=first[1])
    else:
        plan = gen.module_plan(path, src, shown)
    if plan.src != src:
        raise SystemExit(f"srcly mutate: {shown} changed while srcly planned the mutants; run it again")
    fn_name = plan.symbol if plan.start >= 0 else None

    def sid(m) -> str:
        return _sid(rel_top, src, m)

    own = plan.mutants
    change = Change()
    if base:
        merge_base = _merge_base(top, base)
        change = _change(top, merge_base, rel_top)
        result.update(base=base, merge_base=merge_base, changed_lines=_ranges(change.lines))
    if at:
        own = _scope(own, plan, change, result, whole, replay=record is not None)
    if specs and not at:
        own = own[:1]  # the control only: the caller named the mutants
    elif limit is not None:
        own = [m for m in own if m.kind == "control"] + [m for m in own if m.kind != "control"][:limit]
    if record is not None and record["source"] == "srcly":
        hit = [m for m in own if m.kind != "control" and sid(m) == record["id"]]
        if not hit:
            # Lines moved: the same operator on the same text, once in the function, is the same mutant.
            hit = [m for m in own if (m.kind, m.old, m.new) == (record["kind"], record["old"], record["new"])]
            if len(hit) != 1:
                raise SystemExit(f"srcly mutate: --replay {record['id']}: {shown}:{plan.symbol} no longer has that "
                                 f"mutant ({record['kind']} at line {record['line']}) once; run it again with --at")
            notes.append(f"the file changed since {record['id']} ran: it is now at line {hit[0].line}, as {sid(hit[0])}")
            result["replayed_as"] = sid(hit[0])
        own = [m for m in own if m.kind == "control"] + hit
    if record is None and not (specs and not at):
        own, aside = life.progress.hold.split(own, sid, plan.symbol, lambda m: against.digest(rel_top, plan.symbol, m, judgments.place(plan, m)))
        if aside:
            result["aside"] = aside
    if isinstance(life.progress.hold, confirm.Chosen):
        cms, _ = life.progress.hold.split(cms, lambda m: m.id, plan.symbol, lambda m: "")  # --confirm sets none aside
    ms = own + cms
    groups = {sid(m): fn_name for m in own}
    controls: dict[str, gen.Mutant | None] = {}
    spans = _own_spans(own, plan, path, src)
    # The first byte of the function whose control covers each mutant, in the file as planned: the cold runs find the
    # mutated function's lines from it, for the kill evidence.
    fn_start: dict[int, int] = {}
    for cm in cms:
        f = found[cm.id]
        if f is None:
            groups[cm.id] = None
        elif f[1] == plan.start:
            groups[cm.id] = fn_name  # the plan's own function: one control covers it
        else:
            groups[cm.id] = f[0]
            if f[0] not in controls:
                controls[f[0]] = gen.control_for(path, src, f[1])
                if controls[f[0]] is not None:
                    spans[id(controls[f[0]])] = gen.fn_lines(path, src, f[1])
                    fn_start[id(controls[f[0]])] = f[1]
        if f is not None:
            spans[id(cm)] = gen.fn_lines(path, src, f[1])
    if cms and fn_name and not (own and own[0].kind == "control"):
        notes.append(f"{fn_name} has no statement for a control: its mutants ran with nothing to prove the tests run it")
    result.update({
        **_srcly_fields(), "checkout": _checkout(top), "file": shown, "symbol": plan.symbol, "lines": list(plan.lines),
        "decision_points": plan.decision_points, "nested_functions": plan.nested_functions,
        "skipped_markers": plan.skipped, "mutants": sum(1 for m in ms if m.kind != "control"),
    })
    if cms:
        result["caller_mutants"] = len(cms)
    if record is not None:
        result["replay"] = record["id"]
    stmts = {cm.id: gen.statement_lines(path, src, [(e.start, e.end) for e in cm.edits]) for cm in cms}
    for m in own:
        if plan.start >= 0:
            fn_start[id(m)] = plan.start
    for cm in cms:
        if found[cm.id]:
            fn_start[id(cm)] = found[cm.id][1]

    def records(rows: list[dict]) -> list[dict]:
        by = {sid(m) if not isinstance(m, caller.CallerMutant) else m.id: m for m in ms}
        out = []
        for r in rows:
            m = by.get(r["id"])
            if m is None or r["kind"] == "control":
                continue
            rec = {"id": r["id"], "source": r["source"], "kind": r["kind"], "name": r["name"], "cwd": str(cwd),
                   "top": str(top), "file": rel_top, "file_shown": shown, "symbol": plan.symbol, "line": r["line"],
                   "old": r["old"], "new": r["new"], "command": cmd, "tests": result.get("tests") or None,
                   "file_sha": file_sha, "code": r["code"]}
            if isinstance(m, caller.CallerMutant):
                rec["edits"] = [{"find": e.find, "put": e.put, "at_line": e.at_line} for e in m.edits]
            out.append(rec)
        return out

    def row(m) -> dict:
        cm = isinstance(m, caller.CallerMutant)
        mid = m.id if cm else sid(m)
        out = asdict(Row(m.kind, m.line, m.old, m.new, "", "", 0.0, mid, None, m.kind if cm else "srcly",
                         m.name if cm else "", groups.get(mid)))
        _place(out, stmts[m.id] if cm else [m.stmt], change if base else None)
        if cm:
            # Each edit's smallest change: a mutant of several hunks shows its first in line, old, new and span.
            out["edits"] = [dict(zip(("line", "col", "old", "new"), e.key)) for e in m.edits]
            out["span"] = gen.span(src, m.edits[0].at, m.edits[0].at + len(m.edits[0].key[2].encode()))
        else:
            out["span"] = gen.span(src, m.start, m.end)
        out["code"] = judgments.place(plan, m)
        if getattr(m, "tags", ()):
            out["tags"], out["tag_why"] = list(m.tags), m.tag_why
        return out

    # Every planned mutant gets a --replay record however the run ends (#844).
    life.planned = lambda: records([row(m) for m in ms])
    if list_only:
        # Planned only: a listing never replaces the command and tests a run recorded.
        caller.save(life.planned(), replace=False)
        result["planned"] = [{k: v for k, v in row(m).items() if k not in ("outcome", "why", "secs", "failed")}
                             for m in [*own[:1], *controls.values(), *own[1:], *cms] if m is not None]
        result["_list"] = True
        return 0
    if not cmd:
        raise SystemExit("srcly mutate: give the test command after --, such as -- pnpm vitest run")
    run_dir, cmd = _prepare_command(cmd, cwd, top, [path], result, notes)
    if cms and not any(found.values()):
        notes.append("the mutants are outside any function, so no control proves the tests run them")

    if tests:
        listed = [(cwd / t).resolve() for t in tests]
        missing = [t for t, f in zip(tests, listed) if not f.exists()]
        if missing:
            raise SystemExit(f"srcly mutate: --tests: {', '.join(missing)} not found")
        cands = iter([Candidate("--tests", [f.relative_to(top).as_posix() for f in listed], [])])
    elif plan.symbol == "<module>":
        cands = _from_refs(top, run_dir, path, rel_top, plan, notes, cwd, hops=False)
    else:
        cands = _from_refs(top, run_dir, path, rel_top, plan, notes, cwd)

    if not any(m.kind != "control" for m in ms):
        if left := _scope_na(result, plan):
            result.update(tests=[], tests_from="refs", notes=notes, na_reason=left[0])
            return _finish(result, fmt, na=left[1])
        if result.get("aside"):
            result.update(tests=[], tests_from="refs", notes=notes, na_reason="held-out")
            return _finish(result, fmt, na=f"--hold-out set every mutant of {plan.symbol} aside")
        nested = plan.nested_functions
        where = f"; its branches are in {nested} nested function{'s' if nested != 1 else ''}, mutate one by name" if nested else ""
        result.update(tests=[], tests_from="refs", notes=notes)
        return _finish(result, fmt, na=f"{plan.symbol} has 0 decision points of its own{where}")
    first = next(cands, None)
    if first is None:
        result.update(tests=[], tests_from="refs", notes=notes)
        return _finish(result, fmt, na=(
            f"no test file imports {shown} or a file of its callers, {callers.HOPS} hops up (the lists `srcly refs` "
            "gives); pass --tests <test file> ..."))

    by_id = {(m.id if isinstance(m, caller.CallerMutant) else sid(m)): m
             for m in [*ms, *(c for c in controls.values() if c is not None)]}
    target = _Target(path, rel_top, shown, plan, ms, spans, controls, row, records, result, fn_start, by_id)
    return _run_in_copy(top, cwd, run_dir, [target], cmd, itertools.chain([first], cands), cold, timeout, result, notes,
                        fmt, life, jobs)


def _prepare_command(cmd: list[str], cwd: Path, top: Path, paths: list[Path], result: dict,
                     notes: list[str]) -> tuple[Path, list[str]]:
    """
    The folder the command runs from and the command as it runs (a package script expanded). Every file must run from
    the same folder; srcly stops when the command picks tests or is not one it reads.
    """
    given = cmd
    # A runner named after -- runs from the file's package when the current folder has no config for it.
    named = runners.runner_of(cmd)
    dirs = list(dict.fromkeys(run_folder(named[0], cwd, p) if named else cwd for p in paths))
    if len(dirs) > 1:
        raise SystemExit(f"srcly mutate: the files run from different folders ({', '.join(_where(d, top) for d in dirs)}): "
                         "run srcly mutate from the folder that holds the runner's config, once per package")
    run_dir = dirs[0]
    if runners.script_folder(cmd, run_dir):
        raise SystemExit(f"srcly mutate: {' '.join(cmd)} runs a package script from the folder that holds its package.json, "
                         "not from here; run srcly mutate from that folder")
    cmd = runners.expand_script(cmd, run_dir)
    script = f" (the package script runs: {' '.join(cmd)})" if cmd != given else ""
    # srcly owns the test list: one place picks the tests, and the report names them. So srcly runs only
    # runners whose words it reads, and refuses a command that picks tests itself.
    if runners.runner_of(cmd) is None:
        opt = runners.pytest_python_option(cmd)
        why = f" srcly cannot run pytest with Python's {opt}. Leave it out." if opt else ""
        raise SystemExit(
            f"srcly mutate: srcly runs Vitest, pytest, node --test or bun test, so that it knows which tests run; it cannot read "
            f"{' '.join(given)}{script}. Name the runner after --, such as -- pnpm vitest run, -- uv run pytest, "
            f"-- node --test or -- bun test. Another runner needs support in srcly first (docs/mutation.md).{why}")
    undo = [f"{k}={v}" for k, v in runners.env_pairs(cmd) if k in runners.NO_INSTALL and v != runners.NO_INSTALL[k]]
    if undo:
        # The copy links the checkout's venvs and packages: a sync or install would write the checkout through them (#823).
        raise SystemExit(
            f"srcly mutate: the command sets {', '.join(undo)}, which lets the package manager install or sync through "
            f"the copy's links into the checkout's {'venv' if any(w.startswith('UV_') for w in undo) else 'node_modules'}; "
            "srcly sets " + ", ".join(f"{k}={v}" for k, v in runners.NO_INSTALL.items()) + ". Drop the word, and install "
            "in the checkout before the run.")
    picked = runners.picks_tests(cmd)
    if picked:
        raise SystemExit(
            f"srcly mutate: the command picks tests itself ({' '.join(picked)}){script}; srcly picks them. Name the tests "
            "with --tests <test file> ..., or leave them out for the files srcly refs lists. The command after -- names "
            "the runner and its options only; write a flag's value as --flag=value.")
    result.update(command=given)
    if cmd != given:
        result["ran_as"] = cmd
    if run_dir != cwd:
        result["run_from"] = os.path.relpath(run_dir, cwd)
        notes.append(f"{_where(cwd, top)} has no "
                     f"{runners.kind_of(cmd)} config; ran from {result['run_from']}, the nearest folder above the file "
                     "that has one")
    return run_dir, cmd


# The fields of a whole-diff run's session that each function's receipt repeats: how it ran, not how long it took
# (the session's times are in the run's own receipt, once).
SESSION_FIELDS = ("command", "ran_as", "run_from", "tests", "tests_from", "runner", "baseline", "timeout_s", "jobs",
                  "selection", "cold_timeout_s", "stop", "touched_tests")
SESSION_ONLY = ("notes", "copy_s", "startup_s", "baseline_s", "cold_baseline_s", "mutants_s", "checks_s", "confirm_s",
                "evidence_s")


def changed_functions(cwd: Path, base: str | None) -> tuple[list[dict], dict]:
    """
    The functions and methods a diff changed under ``cwd``, deleted ones and tests too, as ``srcly changes --mode net`` lists them: against
    ``base`` (to HEAD and the working tree's edits, which the copy holds), else this branch against its base. Each is
    ``{path (absolute), id, name, startLine, endLine, netAdded, netDeleted, status, fileClass}``; the second value says which diff.
    """
    from app.services import reporting
    from app.services.changelens import service
    from app.services.changelens.window import LensError, Params

    params = Params(window="custom" if base else "branch", mode="net", base=base, head="HEAD" if base else None)
    try:
        payload = json.loads(reporting._json_dumps(service.build_payload(cwd, params)))
    except LensError as exc:
        raise SystemExit(f"srcly mutate --changed: {exc}") from exc
    sel = payload.get("selection") or {}
    top = Path(sel.get("repoRoot") or sel.get("repo_root") or git_top(cwd))
    out = []
    for ch in payload.get("chunks", []):
        if ch.get("kind") not in ("function", "method"):
            continue
        out.append({"path": top / ch["path"], "id": ch["id"], "name": ch["id"].split("::", 1)[-1],
                    "startLine": ch.get("startLine"),
                    "endLine": ch.get("endLine"), "netAdded": ch.get("netAdded", ch.get("added")),
                    "netDeleted": ch.get("netDeleted", ch.get("deleted")), "status": ch.get("status"),
                    "fileClass": ch.get("fileClass")})
    base_ep, head_ep = sel.get("base") or {}, sel.get("head") or {}
    return out, {"base": base or base_ep.get("ref"), "base_sha": base_ep.get("sha"), "head_sha": head_ep.get("sha"),
                 "includes_worktree": sel.get("includesWorktree", sel.get("includes_worktree"))}


def _place(row: dict, stmts: list, change: Change | None) -> None:
    """A row's statement, and with a base whether the change touches it: what the scope and the rank go by."""
    row["statement"] = min(stmts[0] if stmts else (), default=row["line"])
    if change is not None and row["kind"] != "control":
        row["on_change"] = any(map(change.touches, stmts))


def _own_target(path: Path, top: Path, cwd: Path, plan, limit: int | None, session: dict, ctx: dict,
                whole: bool = False, hold=None) -> _Target:
    """A function of a whole-diff run: srcly's own mutants, with the control first."""
    src, rel_top, shown = plan.src, path.relative_to(top).as_posix(), os.path.relpath(path, cwd)
    change = Change()
    res: dict = {}
    based = bool(session.get("merge_base"))
    if based:
        change = _change(top, session["merge_base"], rel_top)
        res.update(base=session["base"], merge_base=session["merge_base"], changed_lines=_ranges(change.lines))
    own = _scope(plan.mutants, plan, change, res, whole)
    if limit is not None:
        own = [m for m in own if m.kind == "control"] + [m for m in own if m.kind != "control"][:limit]
    if hold is not None:
        own, aside = hold.split(own, lambda m: _sid(rel_top, src, m), plan.symbol,
                                lambda m: against.digest(rel_top, plan.symbol, m, judgments.place(plan, m)))
        if aside:
            res["aside"] = aside
    fn_name = plan.symbol if plan.start >= 0 else None
    file_sha = hashlib.sha256(src).hexdigest()

    def row(m) -> dict:
        out = asdict(Row(m.kind, m.line, m.old, m.new, "", "", 0.0, _sid(rel_top, src, m), None, "srcly", "", fn_name))
        _place(out, [m.stmt], change if based else None)
        out["span"] = gen.span(src, m.start, m.end)
        out["code"] = judgments.place(plan, m)
        if getattr(m, "tags", ()):
            out["tags"], out["tag_why"] = list(m.tags), m.tag_why
        return out

    def records(rows: list[dict]) -> list[dict]:
        ids = {_sid(rel_top, src, m) for m in own}
        return [{"id": r["id"], "source": "srcly", "kind": r["kind"], "name": "", "cwd": str(cwd), "top": str(top),
                 "file": rel_top, "file_shown": shown, "symbol": plan.symbol, "line": r["line"], "old": r["old"],
                 "new": r["new"], "command": ctx.get("cmd"), "tests": session.get("tests") or None, "file_sha": file_sha,
                 "code": r["code"]}
                for r in rows if r["kind"] != "control" and r["id"] in ids]

    res = {"srcly": session["srcly"], "srcly_commit": session.get("srcly_commit"),
           "srcly_dirty": session.get("srcly_dirty"), "checkout": session["checkout"], "file": shown, "symbol": plan.symbol,
           "lines": list(plan.lines), "decision_points": plan.decision_points, "nested_functions": plan.nested_functions,
           "skipped_markers": plan.skipped, "mutants": sum(1 for m in own if m.kind != "control"), **res}
    fn_start = {id(m): plan.start for m in own} if plan.start >= 0 else {}
    by_id = {_sid(rel_top, src, m): m for m in own}
    return _Target(path, rel_top, shown, plan, own, _own_spans(own, plan, path, src), {}, row, records, res, fn_start,
                   by_id)


def _run_many(result: dict, ats: list[str], changed: bool, base: str | None, max_functions: int | None, cmd, tests,
              cold, timeout, limit, fmt, list_only, jobs, life, whole=False, within=()) -> int:
    """
    One session for several functions: every changed function of a diff (``--changed``), every function of some files
    (``--in``), or each ``--at``. One copy,
    one runner start, one baseline (one coverage run for warm pytest), one control per function, and every mutant of
    every function whose control died in one warm batch. Each function's receipt is a complete one-function receipt in
    ``functions``; the session's own fields and times are in the run's receipt.
    """
    cwd = Path.cwd().resolve()
    top = git_top(cwd)
    if not cwd.is_relative_to(top):
        raise SystemExit("srcly mutate: run it inside a Git checkout")
    notes: list[str] = []
    result.update(_srcly_fields(), checkout=_checkout(top))
    if base:
        # As in a one-function run: survivors on the change's lines rank first, and a touched test's kill is claimed.
        result.update(base=base, merge_base=_merge_base(top, base))
    picks: list[tuple[Path, str, dict]] = []  # (file, how to find the function, its changed chunk)
    for at in ats:
        path, symbol = parse_at(at, cwd, top)
        picks.append((path, symbol, {"at": at}))
    skipped: list[dict] = []

    def skip(ch: dict, shown: str, name: str, reason: str, why: str) -> None:
        # `id` and the lines are the ones `srcly changes` gives the function, so the two outputs join on them.
        skipped.append({"file": shown, "symbol": name, "reason": reason, "why": why,
                        **{k: ch[k] for k in ("id", "startLine", "endLine") if k in ch}})

    if changed:
        # From the merge base, as the changed lines are: a function that only the base branch changed is not this change's.
        found, which = changed_functions(cwd, result.get("merge_base"))
        if base:
            which["base"] = base
        elif which["base_sha"]:
            result.update(base=which["base"], merge_base=which["base_sha"])
        result["changed"] = {**which, "functions": 0, "skipped": skipped}
        for ch in found:
            picks.append((ch["path"], "", ch))
    elif within:
        picks = whole_files.picks(within, cwd, top, skip)
        result["within"] = {"paths": within, "files": len({p for p, *_ in picks}), "functions": len(picks), "skipped": skipped}
    targets: list[_Target] = []
    seen: set[tuple[str, int]] = set()
    ctx: dict = {}  # the command as it runs, for the --replay records
    for path, symbol, ch in picks:
        shown = os.path.relpath(path, cwd)
        name = ch.get("name") or symbol
        if not path.is_relative_to(top):
            raise SystemExit(f"srcly mutate: run it inside the checkout that holds {path}")
        if ch.get("status") == "deleted":
            skip(ch, shown, name, "deleted", "the change deletes it")
            continue
        if changed and ch.get("fileClass") != "code":
            skip(ch, shown, name, "not-code", f"srcly mutate changes code, and this is a {ch.get('fileClass')} file")
            continue
        if gen.language(path) is None and "at" in ch:
            raise SystemExit(f"srcly mutate: {shown}: srcly mutate reads TypeScript, JavaScript and Python files only")
        if gen.language(path) is None:
            skip(ch, shown, name, "language", "srcly mutate reads TypeScript, JavaScript and Python")
            continue
        if not path.is_file():
            skip(ch, shown, name, "no-file", "the file is not in the working tree")
            continue
        src = path.read_bytes()
        if "at" in ch:
            plan = _plan_symbol(path, symbol, ch["at"], shown, src)
        elif within:
            plan = gen.plan(path, name, shown, start=ch["start"])
        else:
            f = gen.starting_in(path, src, ch["startLine"], ch["endLine"], name)
            if f is None:
                skip(ch, shown, name, "no-named-function",
                     f"no named function starts in lines {ch['startLine']}–{ch['endLine']}")
                continue
            plan = gen.plan(path, f[0], shown, start=f[1])
        if plan.src != src:
            raise SystemExit(f"srcly mutate: {shown} changed while srcly planned the mutants; run it again")
        key = (path.relative_to(top).as_posix(), plan.start)
        if key in seen:
            if "at" not in ch:
                skip(ch, shown, name, "same-function", f"{plan.symbol} covers it")
            continue
        seen.add(key)
        t = _own_target(path, top, cwd, plan, limit, result, ctx, whole, life.progress.hold)
        if life.progress.hold.only is not None and not any(m.kind != "control" for m in t.ms):
            continue  # a run of the held-out mutants only, and none of them is here
        if changed:
            t.result["changed"] = {k: ch[k] for k in ("id", "startLine", "endLine", "netAdded", "netDeleted", "status")}
        targets.append(t)
    if not targets and changed and all(s["reason"] in ("deleted", "not-code") for s in skipped):
        notes.append("the diff changed no code function under this folder")
    # A function with no mutant of its own is N/A before any run, as a one-function run is.
    live = [t for t in targets if any(m.kind != "control" for m in t.ms)]
    for t in targets:
        if t not in live:
            if left := _scope_na(t.result, t.plan):
                t.result["na_reason"] = left[0]
                _finish(t.result, fmt, na=left[1])
                continue
            if t.result.get("aside"):
                t.result["na_reason"] = "held-out"
                _finish(t.result, fmt, na=f"--hold-out set every mutant of {t.plan.symbol} aside")
                continue
            nested = t.plan.nested_functions
            where = (f"; its branches are in {nested} nested function{'s' if nested != 1 else ''}, mutate one by name"
                     if nested else "")
            t.result["na_reason"] = "no-mutation-sites"
            _finish(t.result, fmt, na=f"{t.plan.symbol} has 0 decision points of its own{where}")
    if max_functions is not None and len(live) > max_functions:
        # The most lines the diff added first (the PR's own code), then the most mutants.
        keep = sorted(live, key=lambda t: (-(t.result.get("changed", {}).get("netAdded") or 0), -t.result["mutants"]))
        keep = keep[:max_functions]
        for t in live:
            if t not in keep:
                skip(t.result.get("changed", {}), t.shown, t.plan.symbol, "max-functions",
                     f"over --max-functions {max_functions}")
        targets = [t for t in targets if t in keep or t not in live]
        live = [t for t in live if t in keep]
    if changed:
        result["changed"]["functions"] = len(targets)
    scopes = [t.result["scope"] for t in targets]
    result["scope"] = ({"mutants": "function", "why": "no base"} if not result.get("merge_base") else
                       {"mutants": "function" if whole else "changed lines", "left_out": sum(s["left_out"] for s in scopes)})
    result["functions"] = [t.result for t in targets]
    result["notes"] = notes
    # Every planned mutant gets a --replay record however the run ends (#844).
    life.planned = lambda: [r for t in targets for r in t.records([t.row(m) for m in t.ms])]
    if list_only:
        caller.save(life.planned(), replace=False)
        for t in targets:
            t.result["planned"] = [{k: v for k, v in t.row(m).items() if k not in ("outcome", "why", "secs", "failed")}
                                   for m in t.ms]
        result["_list"] = True
        return 0
    if not cmd:
        raise SystemExit("srcly mutate: give the test command after --, such as -- pnpm vitest run")
    if not live:
        return _finish_many(result, targets, na=(
            "no function of it has a mutant" if within and targets else f"no function to mutate in {', '.join(within)}" if within else
            "no changed function has a mutant" if targets else
            "no function to mutate: the diff changed no code function under this folder"))
    run_dir, cmd = _prepare_command(cmd, cwd, top, list(dict.fromkeys(t.path for t in live)), result, notes)
    ctx["cmd"] = cmd
    if tests:
        listed = [(cwd / x).resolve() for x in tests]
        missing = [x for x, f in zip(tests, listed) if not f.exists()]
        if missing:
            raise SystemExit(f"srcly mutate: --tests: {', '.join(missing)} not found")
        cand = Candidate("--tests", [f.relative_to(top).as_posix() for f in listed], [])
    else:
        from app.services import affected

        # Of every changed function with a mutant, one that the scope left with none too: its tests may reach the others.
        rels = sorted({t.rel_top for t in targets if t in live or t.result["scope"].get("left_out")})
        imported = sorted(affected.importers(top, rels))
        inside, outside = callers.in_folder(imported, top, run_dir)
        if isinstance(life.progress.hold, confirm.Chosen):  # fewer functions than that run had, but never fewer tests
            inside = sorted({*inside, *(t for t in life.progress.old.tests() if (top / t).is_file())})
        if outside:
            notes.append(f"{_n(len(outside), 'test file')} that import the files are outside {_where(run_dir, top)} and "
                         f"need their own package's runner: {', '.join(os.path.relpath(top / x, cwd) for x in outside)}")
        if not inside:
            result.update(tests=[], tests_from="refs")
            return _finish_many(result, targets, na=(
                f"no test file imports the {'' if within else 'changed '}files (the list `srcly refs` gives; a run of several functions does not follow "
                "callers); pass --tests <test file> ..."))
        cand = Candidate("refs", inside, [])
    _run_in_copy(top, cwd, run_dir, live, cmd, iter([cand]), cold, timeout, result, notes, fmt, life, jobs, many=True)
    return _finish_many(result, targets, na=result.get("na"))


def _ended(th: threading.Thread) -> None:
    """Wait for a worker. One that Ctrl+C met while it started cannot be waited for, and finds no work when it does start."""
    with contextlib.suppress(RuntimeError):
        th.join(timeout=30)


# Why the functions of a whole-diff run have no result. None of these says that the tests do not run the function.
OUTCOMES = ("killed", "survived", "timeout", "crashed", "not-a-kill", "not-run", *confirm.PUT_OFF)
NA_TEXT = {
    "control-survived": "{n}: the tests pass with a throw at its first line, so none fails when it throws; pass --tests with one that does",
    "control-timeout": "{n}: the control timed out, so srcly cannot tell whether the tests reach it",
    "control-crashed": "{n}: the control crashed the test process, so srcly cannot tell whether the tests reach it",
    "control-not-run": "{n}: the control did not finish, since it filled the disk, so nothing was tested",
    "control-not-a-kill": "{n}: the control run did not count, so srcly cannot tell whether the tests reach it",
    "held-out": "{n}: --hold-out set every mutant aside",
    "no-mutation-sites": "{n}: no code to mutate, so nothing was tested",
    "change-not-mutable": "{n}: no operator can change the lines the change touches, so nothing was tested",
    "no-changed-line": "{n}: the change adds or edits no line of it (it may only delete lines), so nothing was tested",
}


def _finish_many(result: dict, targets: list[_Target], na: str | None = None) -> int:
    """Each function's receipt takes the session's run fields; the run's counts are the sum of the functions'."""
    for t in targets:
        for k in SESSION_FIELDS:
            if k in result and k not in t.result:
                t.result[k] = result[k]
        if na and "na" not in t.result:
            _finish(t.result, "json", na=na)
        t.result.setdefault("counts", {o: 0 for o in OUTCOMES})
    result.pop("rows", None)
    result.pop("control", None)
    reasons = collections.Counter(t.result["na_reason"] for t in targets if "na_reason" in t.result)
    if reasons:
        result["na_reasons"] = dict(reasons)
    if na:
        parts = [text.format(n=_n(reasons[key], "function")) for key, text in NA_TEXT.items() if reasons[key]]
        result["na"] = f"{na} ({'; '.join(parts)})" if parts else na
    _add_up(result, targets)
    ran = [t for t in targets if "na" not in t.result]
    return 0 if ran else NA_EXIT


def _add_up(result: dict, targets: list[_Target]) -> None:
    result["counts"] = {o: sum(t.result["counts"][o] for t in targets) for o in OUTCOMES}
    for k in ("leads", "weak_kills"):
        if any(k in t.result for t in targets):
            result[k] = sum(t.result.get(k, 0) for t in targets)


def _from_refs(top: Path, run_dir: Path, path: Path, rel_top: str, plan, notes: list[str], cwd: Path,
               hops: bool = True) -> Iterator[Candidate]:
    """
    The tests that import the file, then each hop of its callers' tests: the next one comes when the control survives.
    ``hops=False`` (mutants outside any function, which have no callers) gives the first list only.
    """
    from app.services import affected

    imported = sorted(affected.importers(top, [rel_top]))
    inside, outside = callers.in_folder(imported, top, run_dir)
    if outside:
        notes.append(f"{_n(len(outside), 'test file')} that import the file are outside {_where(run_dir, top)} and "
                     f"need their own package's runner: {', '.join(os.path.relpath(top / t, cwd) for t in outside)}")
    if inside:
        yield Candidate("refs", inside, [])
    if not hops:
        return
    t0 = time.perf_counter()
    for hop in callers.hops(top, run_dir, path, plan.symbol, plan.lines, set(imported)):
        if hop.n == 1:
            notes.append(f"callers from the symbol index of {_where(run_dir, top)} ({time.perf_counter() - t0:.1f} s)")
        if hop.tests:
            yield Candidate(f"callers ({_n(hop.n, 'hop')})", hop.tests,
                            [f"{os.path.relpath(top / f, cwd)}:{line} {name}" for f, line, name in hop.callers])


class _Held:
    """The runner in use, closed (its process group killed) when replaced or when the run ends."""

    runner = None

    def set(self, runner) -> None:
        if self.runner is not None and self.runner is not runner:
            self.runner.close()
        self.runner = runner


@dataclass
class _Slot:
    """One copy that cold runs write mutants into: the run's own copy, or another made for a parallel cold run."""
    copy: Path
    ccwd: Path
    env: dict
    cmd: list
    scratch: Path
    clock: Clock  # one for the copy's whole life: a second one could give a file the same second and size again
    stopped: bool = False  # a run in it was killed or died: see ``runners.Cold.sound``
    kills: list = field(default_factory=list)  # the mutants that died in it cold, until ``leftovers`` has looked at it


def _test_files(top: Path, tests: list[str]) -> list[str]:
    """The Python test files a test list names (a folder: the test files under it), Git-root-relative."""
    out = []
    for t in tests:
        p = top / t
        if p.is_dir():
            out += sorted(f.relative_to(top).as_posix() for f in p.rglob("*.py")
                          if f.name.startswith("test_") or f.name.endswith("_test.py") or f.name == "conftest.py")
        elif t.endswith(".py"):
            out.append(t)
    return out


@dataclass
class _Target:
    """
    One function a run mutates: its file, plan and mutants (the control first, when it has one), the lines whose tests
    can tell each mutant apart, the other functions' controls, and its receipt. A one-function run has one target,
    whose receipt is the run's own; a whole-diff run has one per changed function, sharing one copy and one runner.
    """
    path: Path
    rel_top: str
    shown: str
    plan: object
    ms: list
    spans: dict
    controls: dict
    row: object  # mutant -> its receipt row
    records: object  # rows -> the --replay records
    result: dict
    fn_start: dict = field(default_factory=dict)  # mutant -> first byte of its function, for kill evidence
    by_id: dict = field(default_factory=dict)  # mutant ID -> mutant


@dataclass
class Box:
    """The run's scratch copy, checked against the checkout, and the test command as it runs there."""
    scratch: Path
    copy: Path
    ccwd: Path  # the folder in the copy the command runs from
    env: dict
    cmd: list[str]
    named: dict  # the paths a venv can be named by, for a copy made later
    guard: Integrity
    secs: float
    spare: copies.Spare | None = None  # what the copies for parallel cold runs are cloned from

    @property
    def another_s(self) -> float:
        """About how many seconds one more copy takes."""
        return self.spare.secs if self.spare and self.spare.ok else self.secs


def open_copy(top: Path, run_dir: Path, cmd: list[str], life, files: dict[str, bytes], workspace_in_copy: bool = False,
              more: bool = False) -> Box:
    """
    Copy the checkout for one run. ``files`` (Git-root-relative path to the bytes srcly planned from) must hold those
    bytes in the checkout and in the copy, where each is a plain file. ``more``: the run may need further copies.
    """
    life.to("copy")
    t0 = time.perf_counter()
    scratch = life.scratch()
    copy = scratch / "repo"
    linked = copy_checkout(top, copy, workspace_in_copy)
    named = {**os.environ, **{f"the test command's env word {k}": v for k, v in runners.env_pairs(cmd)}}
    guard = Integrity()
    guard.watch(top, linked + link_named_venvs(top, copy, named))
    life.guard = guard  # after watch: a run it stopped before anything ran has nothing to check
    for rel, src in files.items():
        if (top / rel).read_bytes() != src:
            raise SystemExit(f"srcly mutate: {rel} changed while srcly copied the checkout; run it again")
        plain_copy(copy, rel, src)
    spare = copies.Spare(copy, scratch / copies.SPARE) if more else None  # before anything runs in the copy
    env = runners.copy_env(top, copy)
    env["SRCLY_ROOT"] = str(copy)  # the kill evidence's project root; a parallel cold copy sets its own
    cmd = runners.copy_cmd(top, copy, cmd)
    if runners.kind_of(cmd) == "pytest":
        env = runners.pytest_temp(env, scratch)
    return Box(scratch, copy, copy / run_dir.relative_to(top), env, cmd, named, guard, round(time.perf_counter() - t0, 2), spare)


def _run_in_copy(top, cwd, run_dir, targets, cmd, cands, cold, timeout, result, notes, fmt, life, jobs,
                 many: bool = False) -> int:
    given_cmd = cmd
    box = open_copy(top, run_dir, cmd, life, {t.rel_top: t.plan.src for t in targets}, more=jobs > 1)
    result["copy_s"] = box.secs
    scratch, copy, ccwd, env, cmd, named, guard = box.scratch, box.copy, box.ccwd, box.env, box.cmd, box.named, box.guard
    life.progress.copied(top, copy, env)
    held = _Held()
    life.own("runner", lambda: held.set(None))  # closed before the scratch folder it runs in
    set_runner = held.set
    files = list(dict.fromkeys(copy / t.rel_top for t in targets))  # each file the run mutates, in the copy
    # A whole-diff run is "many" even when one function is left to run (a diff that changed one function, or one with
    # a mutant): its receipt is the session's plus a function's, and a one-function run's rows would land in the session.
    owner = {id(m): t for t in targets for m in [*t.ms, *(c for c in t.controls.values() if c is not None)]}
    result["notes"] = notes
    if life.progress.put_off:
        result["no_confirm"] = True
    clock = Clock(copy)
    kind = runners.kind_of(cmd)
    flags = runners.vitest_flags(cmd) if kind == "vitest" else []
    if flags and not cold:
        notes.append(f"the warm Vitest worker does not read {' '.join(flags)}; ran cold")
        cold = True
    if runners.bun_runtime(cmd) and not cold:
        notes.append("the command runs Vitest on Bun (--bun) and the warm Vitest worker runs on Node; ran cold")
        cold = True
    runner = None
    merge_base = result.get("merge_base")
    touched: dict[str, list[int]] = {}  # Git-root-relative test file -> lines the change touched (--base)
    touched_files: dict[Path, Path] = {}

    def touched_file(root: Path, where: Path) -> Path | None:
        """The JSON file of the touched test lines, keyed by their real paths in the copy ``root``."""
        if not touched:
            return None
        if root not in touched_files:
            where.mkdir(parents=True, exist_ok=True)
            f = where / "touched.json"
            f.write_text(json.dumps({os.path.realpath(root / t): lines for t, lines in touched.items()}))
            touched_files[root] = f
        return touched_files[root]

    def fspan(t: _Target, m, data: bytes) -> tuple[int, int] | None:
        """The lines of the function the mutant belongs to, in the mutated file: what the kill evidence calls the
        mutated function on a cold run."""
        fs = t.fn_start.get(id(m))
        if fs is None:
            return None
        edits = m.edits if isinstance(m, caller.CallerMutant) else [m]
        shift = sum(len(e.new.encode()) - (e.end - e.start) for e in edits if e.end <= fs)
        return gen.fn_lines(t.path, data, fs + shift)

    def cold_evidence(r: dict, c) -> None:
        """A cold run's evidence: every failing test, in the order they failed. Only the first ran in a clean state; a
        later one may fail because an earlier failure left state behind, so it is kept but never counts."""
        if r["outcome"] == "killed" and c.plugin and c.focus is not None:
            r["evidence"] = [dict(e, after_failure=i > 0) for i, e in enumerate(c.evidence)]
        else:
            r.pop("evidence", None)

    alone_clean: dict[str, bool] = {}  # test -> whether it passes alone, cold, with nothing changed

    def stand_cold(r: dict, c, cap: float, write, data: bytes, orig: bytes) -> None:
        """
        A cold kill counts on a test that also fails alone with the mutant: one that fails only after others ran in the
        same process can be their doing. The failing tests are tried in order, ``ALONE`` of them; when none fails
        alone, the run is not a kill. A test that hangs or crashes alone says neither. A test that fails alone without
        the mutant too needs the tests before it: it cannot be judged alone, and the baseline passed it in this order,
        so the kill stands. A run that went past its limit after a test had failed is a timeout unless one fails alone.
        """
        if r["outcome"] == "not-run":
            r.pop("passed_over", None)
            r.pop("no_answer", None)
        if r["outcome"] != "killed" or not r.get("failed") or not c.runs_alone:
            return
        if c.kind == "pytest" and len(r["failed"]) == 1 and runners.only_one_ran(c.last_output):
            r["alone"] = "fails"
            return
        over: list[str] = []
        lost: dict[str, str] = {}  # test -> how its run alone ended with no answer
        focus, cut = c.focus, c.cut
        for test in r["failed"][:ALONE]:
            if (lost or cut) and not c.sound(cap):
                if c.lost:
                    r.update(outcome="not-run", why=c.lost, failed=[])
                    r.pop("evidence", None)
                    return
                break  # what the stopped run left behind could fail the next one
            c.focus = focus
            write(data)
            try:
                outcome, why, _ = c.run(cap, only=test)
            finally:
                write(orig)
            fails = outcome == "killed" and test in c.failed
            evidence = c.evidence
            if fails and test not in alone_clean:
                c.focus = None
                outcome, said, _ = c.run(cap, only=test)
                if outcome == "not-run":
                    why = said
                else:
                    alone_clean[test] = outcome == "survived"
            if outcome == "not-run":
                r.update(outcome=outcome, why=why, failed=[])
                r.pop("evidence", None)
                return
            if fails:
                if not alone_clean[test]:
                    c.stopped = True  # or the kill left something behind: the tests must pass before the next mutant
                r["alone"] = "fails" if alone_clean[test] else "needs others"
                if over or lost:
                    skip = (*over, *lost)
                    r.update(why=why, failed=[t for t in r["failed"] if t not in skip])
                    r.update({k: v for k, v in (("passed_over", over), ("no_answer", list(lost))) if v})
                    if "evidence" in r:
                        r["evidence"] = [*evidence, *(e for e in r["evidence"] if e["test"] not in (test, *skip))]
                return
            if outcome in ("timeout", "crashed"):
                lost[test] = why
            else:
                over.append(test)
        if cut:
            r.update(outcome="timeout", why=cut, failed=[])
            r.pop("evidence", None)
            return
        if not lost:
            return not_alone(r, over, len(r["failed"]))
        test, how = next(iter(lost.items()))
        r.update(outcome="not-a-kill", failed=[], no_answer=list(lost),
                 why=f"{test} failed with the mutant, but its run alone with the mutant gave no answer ({how}), so srcly cannot say "
                     "whether it fails by itself")
        if over:
            r["passed_over"] = over
        r.pop("evidence", None)

    def not_alone(r: dict, over: list[str], of: int) -> None:
        said = (f"{over[0]} failed with the mutant" if len(over) == 1 else
                f"{len(over)} tests failed with the mutant, {over[0]} first")
        r.update(outcome="not-a-kill", failed=[], passed_over=over,
                 why=f"{said}, but only after other tests ran: alone with the mutant {'it does' if len(over) == 1 else 'they do'} not fail"
                     + (f"; not finished: srcly did not try the other {of - len(over)} that failed" if of > len(over) else ""))
        r.pop("evidence", None)

    def stand_warm(kills: list[tuple], texts: dict, limit: float, later: list) -> None:
        """
        A warm kill counts on a test that fails alone with the mutant and passes alone without it, each in a fresh
        child. A test that passes alone with the mutant is passed over: one child runs the covering tests after it to
        the end, and the first failing one that holds up alone carries the kill. A test that fails alone without the
        mutant too leans on the tests before it: the kill stands when those tests and it pass unmutated, in the same
        order. Anything else runs cold. The unmutated runs come after the mutants', so a helper that a mutant left
        running fails them too.
        """
        state = []
        for r, data, prefix, t in kills:
            text, ran, file = texts[id(r)]
            state.append({"r": r, "data": data, "t": t, "text": text, "ran": ran, "file": file, "prefix": prefix,
                          "pick": r["failed"][0], "answer": None, "over": [], "lost": False})

        def alone(pairs: list[tuple[dict, str]]) -> list[dict]:
            return runner.mutants([(st["text"], [test], st["file"]) for st, test in pairs], limit) if pairs else []

        first = [(st, st["pick"]) for st in state if len(st["prefix"]) > 1]  # else its run was already alone
        for (st, test), a in zip(first, alone(first)):
            if "error" in a or a.get("timeout"):
                st["pick"], st["lost"] = None, True  # no answer is not a pass
            elif a.get("failed") != [test]:
                st["pick"], st["over"] = None, [test]
        search = [(st, rest) for st in state if st["pick"] is None and not st["lost"] and (rest := st["ran"][len(st["prefix"]) :])]
        found = runner.mutants([(st["text"], rest, st["file"]) for st, rest in search], limit, stop=False) if search else []
        tries = [(st, test) for (st, _), a in zip(search, found) for test in (a.get("failed") or [])[:ALONE]]
        for (st, test), a in zip(tries, alone(tries)):
            if st["pick"] is None and not st["lost"]:
                if "error" in a or a.get("timeout"):
                    st["lost"] = True  # the cold run says which test it is
                elif a.get("failed") == [test]:
                    st["pick"], st["answer"] = test, a
                else:
                    st["over"].append(test)

        def passes(lists: list[list[str]]) -> list[bool]:
            return [not (a.get("failed") or a.get("timeout") or "error" in a or "refused" in a)
                    for a in runner.checks(lists, limit)] if lists else []

        picks = list(dict.fromkeys(st["pick"] for st in state if st["pick"] is not None))
        clean = dict(zip(picks, passes([[p] for p in picks])))
        lean = [st for st in state if st["pick"] is not None and not clean[st["pick"]] and not st["over"]
                and len(st["prefix"]) > 1]
        backed = {id(st) for st, ok in zip(lean, passes([st["prefix"] for st in lean])) if ok}
        moved: list[str] = []
        for st in state:
            r, a = st["r"], st["answer"]
            if st["over"]:
                r["passed_over"] = st["over"]
            if st["pick"] is not None and (clean[st["pick"]] or id(st) in backed):
                r["alone"] = "fails" if clean[st["pick"]] else "needs others"
                if a is not None:
                    moved += st["over"][:1]
                    r.update(failed=[st["pick"]], why=runners._short(a.get("why") or st["pick"], 200))
                    if "evidence" in a:
                        r["evidence"] = a["evidence"]
                continue
            r.pop("evidence", None)
            r.update(outcome="", runner=None, failed=[], warm="killed",
                     went_cold="the child that checked its failing test alone gave no answer" if st["lost"] else
                     "no test that fails with the mutant fails alone with it" if st["pick"] is None else
                     "its failing test fails without the mutant too (it leans on other tests, or on running alone)")
            later.append((r, st["data"], st["t"]))
        if moved:
            notes.append(f"{_n(len(moved), 'kill')} counted on a later failing test: the first ones pass alone with the "
                         f"mutant, so they fail only after other tests ran ({_some(sorted(set(moved)))})")

    def no_room(c: runners.Cold) -> bool:
        """Whether the check after a stopped run (``Cold.sound``) could not run because the disk was full: it ends the run."""
        if c.lost:
            life.progress.full = life.progress.full or c.lost
        return bool(life.progress.full)

    def ended(r: dict, c: runners.Cold) -> None:
        """A mutant that the disk ended ends the run, also when there is room again: later ones would hide that it has no verdict."""
        if r["outcome"] == "not-run" and not c.closed:
            life.progress.full = life.progress.full or r["why"]

    def disk_full(r: dict) -> bool:
        """Whether the disk is too full to run ``r``'s mutant: it is then not run, and no later mutant is either."""
        if not life.progress.full and runners.low_disk():
            life.progress.full = runners.disk_why()  # ends the run, as a time budget does (progress.py)
        if not life.progress.full:
            return False
        r.update(outcome="not-run", why=life.progress.full, failed=[], secs=r.get("secs", 0.0))
        r.pop("passed_over", None)
        return True

    whole = [None]  # how many tests pass in a cold run with nothing changed, when srcly knows

    def answered(c: runners.Cold, outcome: str, why: str) -> tuple[str, str]:
        """A run that passed, unless the mutant kept tests from running: nobody knows what those would have said."""
        if outcome == "survived" and c.ran == []:
            return "not-a-kill", "no test ran"  # every listed test skipped or was left out
        if outcome == "survived" and whole[0] is not None and c.passed < whole[0]:
            return "not-a-kill", (f"{_n(whole[0] - c.passed, 'test')} of the {whole[0]} that pass with nothing changed did not run to the end "
                                  "with the mutant (skipped, say), and no other test failed")
        return outcome, why

    loading: set[tuple] = set()  # (target, function) that also runs while a module loads, before any test
    loading_note = threading.Lock()

    def reach(r: dict, t: _Target, c, got: tuple, cap: float, write, data: bytes, orig: bytes) -> tuple[tuple, bytes]:
        """
        A control's run, ``got``. When its throw kept every test from running, because a module calls the function as it
        loads, the control runs again and throws only while a test runs. That still proves that a test reaches the
        function, and a function that only runs at import survives it. The run that counts, and the file it ran on.
        """
        if r["kind"] != "control" or got[0] != "not-a-kill" or c.kind != "pytest" or c.ran:
            return got, data
        data = gen.control_in_tests(data)
        write(data)
        try:
            got = c.run(cap)
        finally:
            write(orig)
        with loading_note:
            say = lambda: (f"{_n(len(loading), 'function')} also {'runs' if len(loading) == 1 else 'run'} while a module loads, before any "  # noqa: E731
                           f"test: the control{'' if len(loading) == 1 else 's'} threw only while a test ran")
            if (old := say()) in notes:
                notes.remove(old)
            loading.add((id(t), r.get("function")))
            notes.append(say())
        return got, data

    clean_crashes: list[bool] = []  # the tests also crashed with nothing changed: later crashes need no check

    def cause_of(r: dict, c, cap: float, write, data: bytes, orig: bytes) -> dict:
        """
        A cold run that crashed, and its cause: ``mutant`` (it crashes each time with the mutant, and the same tests
        pass without it), ``unmutated`` (the tests crash without the mutant too), ``unsteady`` (a second run with the
        mutant finished) or ``unclear`` (without the mutant they fail some other way). A mutant that crashed its warm
        child too has crashed twice already.
        """
        crash = dict(c.crash, cause="unmutated")
        if clean_crashes:
            return crash
        c.focus = None
        if r.get("warm") != "crashed":
            write(data)
            try:
                outcome, why, _ = c.run(cap)
            finally:
                write(orig)
            if outcome == "not-run":
                return crash | {"cause": "unchecked"}
            if outcome != "crashed":
                crash["again"] = f"{outcome}: {why}"
        outcome, _, _ = c.run(cap)
        if outcome == "not-run":
            crash["cause"] = "unchecked"
        elif outcome == "crashed":
            clean_crashes.append(True)
        else:
            crash["cause"] = "unsteady" if "again" in crash else "mutant" if outcome == "survived" else "unclear"
        return crash

    cold_limit = [None]
    unproved = [False]  # a run was stopped in the copy and no runner has answered for it yet

    def use(new):
        nonlocal runner
        unproved[0] = unproved[0] or getattr(runner, "stopped", False)  # every runner here works in the run's own copy
        if new is not None:
            new.stopped, unproved[0] = new.stopped or unproved[0], False
        runner = new
        set_runner(new)

    def timed(limit: float, file: Path | None = None) -> tuple[str, str, int, float]:
        t = time.perf_counter()
        outcome, why, passed = runner.run(limit, file) if isinstance(runner, runners.WarmVitest) else runner.run(limit)
        return outcome, why, passed, time.perf_counter() - t

    def hidden(t: _Target, r: dict) -> bool:
        """A mutant that --against must not name."""
        return life.progress.against is not None and life.progress.against.hides(t, r)

    def where(t: _Target, r: dict) -> str:
        """A row's place in a note: its line, and its file in a run of several functions."""
        if hidden(t, r):
            return "a held-out mutant"
        return f"{t.shown}:{r['line']}" if many else f"line {r['line']}"

    # --- the warm Vitest worker: each verdict but a kill is confirmed cold; an unmutated run backs the kills ------
    vt_later: list[tuple[dict, bytes, _Target]] = []  # warm non-kills (and refused mutants) to run cold
    vt_kills: list[tuple[dict, bytes, _Target, int]] = []  # warm kills and their worker process, for the sentinel
    vt_cold: dict[tuple, str] = {}  # (target, function) whose control died only cold: why its mutants run cold

    def mutant(m, limit: float, run_tests: list[str], function: str | None = None) -> dict:
        if isinstance(runner, runners.WarmSession):
            return batch([(m, function)], limit, run_tests)[0]
        t = owner[id(m)]
        target, orig = copy / t.rel_top, t.plan.src
        r = t.row(m)
        if function is not None:
            r["function"] = function
        if target.read_bytes() != orig or t.path.read_bytes() != orig:
            raise SystemExit(f"srcly mutate: {t.rel_top} changed in the copy or the checkout during the run; stopped")
        data = m.apply(orig)
        if m.kind != "control" and (broken := gen.still_parses(t.path, orig, data)):
            # A mutant that does not load can only fail every test: it says nothing about them.
            return r | {"outcome": "not-a-kill", "why": broken, "failed": []}
        if disk_full(r):
            return r
        put_off = life.progress.put_off and m.kind != "control"
        if put_off and isinstance(runner, runners.Cold):
            r["went_cold"] = "this run has no warm runner (its notes say why)"
            confirm.put_off(r)
            return r
        warm_vt = isinstance(runner, runners.WarmVitest)
        if warm_vt and (why := vt_cold.get((id(t), r["function"]))):
            r.update(outcome="", why="", secs=0.0, failed=[], went_cold=why)
            vt_later.append((r, data, t))
            return r
        if isinstance(runner, runners.Cold):
            limit = max(limit, cold_limit[0] or 0)  # a warm worker that stopped had a shorter one
            if not runner.sound(limit):
                if no_room(runner) and disk_full(r):
                    return r
                raise SystemExit(unsound(runner))
        clock.write(target, data)
        if isinstance(runner, runners.Cold):
            runner.focus, runner.touched_file = (target, fspan(t, m, data)), touched_file(copy, scratch)
            if runner.focus[1] is None:
                runner.focus = None
        try:
            try:
                outcome, why, _, secs = timed(limit, target)
            except runners.WarmError as e:
                # The warm worker died: finish cold, starting with this mutant.
                notes.append(f"{runner.name} stopped at {where(t, r)} ({' '.join(str(e).split())}); finished cold")
                use(runners.Cold(ccwd, cmd, run_tests, scratch, env))
                result["runner"] += " then cold"
                if put_off:
                    r["went_cold"] = "the warm worker stopped while it ran"
                    confirm.put_off(r)
                    return r
                limit = max(limit, cold_limit[0] or 0)
                outcome, why, _, secs = timed(limit)
        finally:
            clock.write(target, orig)
        if isinstance(runner, runners.Cold):
            (outcome, why, _), data = reach(r, t, runner, (outcome, why, 0), limit, lambda d: clock.write(target, d), data, orig)
        failed = list(getattr(runner, "failed", []) or []) if outcome == "killed" else []
        if isinstance(runner, runners.Cold):
            outcome, why = answered(runner, outcome, why)
        elif outcome == "survived" and getattr(runner, "ran", None) == []:
            outcome, why = "not-a-kill", "no test ran"
        restart = None
        if outcome == "timeout":
            try:
                runner.restored()
            except runners.WarmError as e:
                # The warm worker did not come back after the timeout (#799): finish cold, as when it dies.
                restart = " ".join(str(e).split())
                notes.append(f"{runner.name} did not restart after the timeout at {where(t, r)} ({restart}); finished cold")
                use(runners.Cold(ccwd, cmd, run_tests, scratch, env))
                result["runner"] += " then cold"
        r |= {"outcome": outcome, "why": why, "secs": round(secs, 3), "failed": failed}
        if restart is not None and warm_vt:
            # A warm timeout is a lead the cold run confirms, as flush confirms the others.
            r.update(outcome="", warm="timeout", went_cold="the warm worker did not restart after it timed out")
            vt_later.append((r, data, t))
            return r
        if isinstance(runner, runners.Cold):
            cold_evidence(r, runner)
            if outcome == "crashed":
                r["crash"] = cause_of(r, runner, limit, lambda d: clock.write(target, d), data, orig)
            stand_cold(r, runner, limit, lambda d: clock.write(target, d), data, orig)
            ended(r, runner)
            runner.focus = None
            late([(r, data, t)])
        if warm_vt and isinstance(runner, runners.WarmVitest):
            r["runner"] = "warm"
            if outcome == "killed":
                vt_kills.append((r, data, t, runner.epoch))
            elif m.kind == "control":
                # Whether the tests run the function decides its other mutants: confirm now, not with the rest.
                r["warm"] = outcome
                cold_runs([(r, data, t)], run_tests)
                if r["outcome"] == "killed":
                    vt_cold[(id(t), r["function"])] = ("its control survived warm but died cold, so the warm worker does "
                                                       "not see the file the tests run")
            else:
                r["warm"] = outcome
                vt_later.append((r, data, t))  # a warm survivor, timeout or non-kill is a lead: confirm it cold
        return r  # a worker that died during this mutant left a cold verdict; flush sends its earlier kills cold

    def settle(later: list[tuple[dict, bytes, _Target]], run_tests: list[str]) -> None:
        """The cold runs of what the warm runner left open; with ``--no-confirm`` the controls' only."""
        if life.progress.put_off:
            for r, _, _ in later:
                if r["kind"] != "control":
                    confirm.put_off(r)
            later = [x for x in later if x[0]["kind"] == "control"]
        if not later:
            return
        tt = time.perf_counter()
        cold_runs(later, run_tests)
        result["confirm_s"] = round(result.get("confirm_s", 0.0) + time.perf_counter() - tt, 2)
        for r, _, t in later:
            if r.get("warm") in ("survived", "crashed") and r["outcome"] != r["warm"] and not hidden(t, r):
                notes.append(f"{where(t, r)} {r['kind']}: warm {r['warm']}, cold {r['outcome']} "
                             f"({_one_line(r['why'], 80)}); the cold verdict stands")
        refused = collections.Counter(r["went_cold"] for r, _, _ in later if r.get("went_cold"))
        for why, n in refused.items():
            progress.ran_cold(notes, why, n)

    def flush(limit: float, run_tests: list[str]) -> None:
        """
        Back the warm Vitest kills with an unmutated warm run in the same worker process, then run every warm non-kill
        (and every kill it does not back) cold. Called after the controls too, so a control's verdict is final before
        its function's mutants run.
        """
        if vt_kills:
            tt = time.perf_counter()
            warm_vt = isinstance(runner, runners.WarmVitest)
            why = runner.sentinel(limit) if warm_vt else "the warm worker stopped"
            result["checks_s"] = round(result.get("checks_s", 0.0) + time.perf_counter() - tt, 2)
            epoch = runner.epoch if warm_vt else None
            if why:
                notes.append(f"the warm worker's unmutated run after the mutants did not match the baseline ({why}): "
                             f"its {_n(len(vt_kills), 'kill')} {'need a cold run' if life.progress.put_off else 'ran cold'}")
            for r, data, t, e in vt_kills:
                if r.get("runner") != "warm":
                    continue
                if why:
                    went = "the warm worker's unmutated run after it did not match the baseline"
                elif e != epoch:
                    went = "the warm worker restarted after it (a timeout), so no unmutated run in its process backs it"
                else:
                    continue
                r.update(outcome="", runner=None, failed=[], warm="killed", went_cold=went)
                vt_later.append((r, data, t))
        settle(vt_later, run_tests)
        vt_kills.clear()
        vt_later.clear()

    # --- the warm pytest session: every mutant in memory, then the cold runs ------------------------------------
    slots: list[_Slot] = []
    copies_made = itertools.count(1)
    copying = threading.Lock()
    wide = [1]  # how many cold runs at once are proven not to collide (0: they collide, run one at a time)
    slower = [1.0]  # with no warm runner, how many times longer the unmutated tests take beside each other
    proven: set[tuple] = set()  # (target, function) whose control the warm session killed (checked): their map holds
    unproven: dict[tuple, str] = {}  # why a function's control ran cold

    def another() -> _Slot:
        """One more copy of the checkout for cold runs."""
        n = next(copies_made)
        other = scratch / f"repo-{n}"
        if not (box.spare and box.spare.another(other)):
            copy_checkout(top, other)
            link_named_venvs(top, other, named)
            life.progress.copied_again(other)  # a clone of the spare holds what the first copy did
        for t in targets:
            plain_copy(other, t.rel_top, t.plan.src)
        made = _Slot(other, other / run_dir.relative_to(top),
                     runners.pytest_temp(runners.copy_env(top, other) | {"SRCLY_ROOT": str(other)}, scratch),
                     runners.copy_cmd(top, other, given_cmd), scratch / f"cold-{n}", Clock(other))
        if "SRCLY_LEAVE_OUT" in env:
            made.env["SRCLY_LEAVE_OUT"] = env["SRCLY_LEAVE_OUT"]
        made.scratch.mkdir(exist_ok=True)
        return made

    def slot(i: int) -> _Slot:
        """The i-th copy for cold runs: the run's own first, then copies made on demand."""
        while len(slots) <= i:
            slots.append(another() if slots else _Slot(copy, ccwd, env, cmd, scratch / "cold-0", clock))
            slots[-1].scratch.mkdir(exist_ok=True)
        if i == 0 and getattr(runner, "stopped", False):  # the warm runs' copy is the first cold runs' too
            slots[0].stopped, runner.stopped = True, False
        return slots[i]

    def swap(s: _Slot) -> _Slot:
        """A new copy in the place of one where the tests no longer pass with nothing changed."""
        with copying:  # the copies' git reads and links are not thread work
            new = another()
            slots[slots.index(s)] = new
        if s.copy != copy:
            reaper.clear(str(s.copy))
        notes.append("the tests no longer passed in a copy with nothing changed (a run that was stopped, or a test that failed, left "
                     "something behind): a new copy took its place")
        new.stopped = True  # it has to pass once, too
        return new

    def unsound(c: runners.Cold) -> str:
        last = (c.last_output or "").strip().splitlines()
        return ("srcly mutate: after a run that was stopped, or a test that failed, the tests no longer pass with nothing changed"
                f"{f' ({_one_line(last[-1], 120)})' if last else ''}, so no later mutant can be judged; stopped")

    def fit(c: runners.Cold, s: _Slot, start, cap: float) -> tuple[runners.Cold, _Slot]:
        """
        The runner and its copy, once the tests pass there with nothing changed: asked only after a run that was stopped
        or a kill that may have left something behind. A copy where they don't is replaced, and the new one must pass.
        """
        if c.stopped and not c.sound(cap) and not c.closed and not no_room(c):
            s = swap(s)
            c = start(s)
            if not c.sound(cap) and not c.closed and not no_room(c):
                raise SystemExit(unsound(c))
        s.stopped = c.stopped
        return c, s

    def together(width: int, run_tests: list[str]) -> tuple[str, float]:
        """Run the unmutated tests in ``width`` copies at once: what went wrong in one of them, or '', and the seconds."""
        live: list[runners.Cold] = []
        got: list = []

        def start(s: _Slot) -> runners.Cold:
            c = runners.Cold(s.ccwd, s.cmd, run_tests, s.scratch, s.env)
            c.stopped = s.stopped
            live.append(c)
            return c

        def probe(i: int, c: runners.Cold, s: _Slot) -> None:
            try:
                got[i] = c.run(cold_limit[0])
            except Exception as e:  # noqa: BLE001 - a probe that cannot run counts as a clash
                got[i] = ("not-a-kill", " ".join(str(e).split()), 0)
            s.stopped = got[i][0] != "survived" or c.ran == []  # a clash, or something a test left behind: ``fit`` asks

        def once() -> tuple[str, float]:
            got[:] = [None] * width
            ths = [threading.Thread(target=probe, args=(i, start(s), s), daemon=True) for i, s in enumerate(slots[:width])]
            t = time.perf_counter()
            try:
                for th in ths:
                    th.start()
                for th in ths:
                    th.join()
            except BaseException:  # Ctrl+C: kill the tests, and no thread starts another run
                for c in live:
                    c.close()
                for th in ths:
                    _ended(th)
                raise
            secs = time.perf_counter() - t
            clash = next((g for g in got if g is None or g[0] != "survived"), False)
            return "" if clash is False else "no answer" if clash is None else f"{clash[0]}: {_one_line(clash[1], 120)}", secs

        suspect = any(s.stopped for s in slots[:width])
        clash, secs = once()
        if clash and suspect:
            # A run that was stopped there may have left a lock file behind, which is no clash: put those right first.
            for s in [s for s in slots[:width] if s.stopped]:
                fit(start(s), s, start, cold_limit[0])
            clash, secs = once()
        return clash, secs

    def cold_runs(todo: list[tuple[dict, bytes, _Target]], run_tests: list[str]) -> None:
        """Each (row, mutated bytes, target) runs cold, up to ``jobs`` at once, each in its own copy; the row takes its outcome."""
        if not todo:
            return
        width = 1 if getattr(runner, "serial", "") or wide[0] == 0 else min(jobs, len(todo))
        for i in range(width):
            slot(i)  # made here, one after the other: the copies' git reads and links are not thread work
        if width > max(wide[0], 1) and not isinstance(runner, runners.WarmSession):
            # The pytest session probed its own width. Here every copy runs the tests unmutated at once first: when
            # one fails, the tests collide side by side (a fixed port, a file, a database) and cold runs go one by one.
            clash, secs = together(width, run_tests)
            if clash:
                notes.append(f"the tests fail when {width} copies run at once ({clash}): cold runs went one at a time")
                wide[0], width = 0, 1
            elif isinstance(runner, runners.Cold) and width * result["baseline_s"] < PAYS * secs:
                notes.append(f"{width} copies at once are no faster than one after the other (the tests use many cores already): "
                             "cold runs went one at a time")
                wide[0], width = 0, 1
            else:
                wide[0] = width
                if isinstance(runner, runners.Cold):
                    slower[0] = max(1.0, secs / max(result["baseline_s"], 0.01))
        most = cold_limit[0] * (slower[0] if width > 1 else 1)
        work = list(todo)
        lock = threading.Lock()
        live: list[runners.Cold] = []
        errors: list[BaseException] = []
        stop: list[bool] = []

        def start(s: _Slot) -> runners.Cold:
            c = runners.Cold(s.ccwd, s.cmd, run_tests, s.scratch, s.env)
            c.touched_file, c.stopped = touched_file(s.copy, s.scratch), s.stopped
            with lock:
                c.closed = bool(errors or stop)
                live.append(c)
            return c

        def failed(e: BaseException) -> None:
            """Raised again on the main thread; the runs beside it are stopped, for no verdict of this part is used."""
            with lock:
                errors.append(e)
            for c in list(live):
                c.close()

        def worker(s: _Slot) -> None:
            c = None
            while True:
                try:
                    c = c or start(s)
                    if work and not (errors or stop or life.progress.full):
                        c, s = fit(c, s, start, most)
                except BaseException as e:  # noqa: BLE001
                    return failed(e)
                with lock:
                    if not work or errors or stop:
                        return
                    r, data, t = work.pop(0)
                    if disk_full(r):
                        continue
                target, orig = s.copy / t.rel_top, t.plan.src
                try:
                    if target.read_bytes() != orig or t.path.read_bytes() != orig:
                        raise SystemExit(f"srcly mutate: {t.rel_top} changed in a copy or the checkout during the run; stopped")
                    s.clock.write(target, data)
                    m = t.by_id.get(r["id"])
                    span = fspan(t, m, data) if m is not None else None
                    c.focus = (target, span) if span is not None else None
                    tt = time.perf_counter()
                    cap = most * again_by if "first_try" in r else most
                    try:
                        got = c.run(cap)
                    finally:
                        s.clock.write(target, orig)
                    (outcome, why, _), data = reach(r, t, c, got, cap, lambda d: s.clock.write(target, d), data, orig)
                    secs = time.perf_counter() - tt
                    outcome, why = answered(c, outcome, why)
                    r["cold"] = {"outcome": outcome, "why": why, "secs": round(secs, 3)} | ({"cut": c.cut} if c.cut else {})
                    r["secs"] = round(r.get("secs", 0.0) + secs, 3)
                    r.update(outcome=outcome, why=why, failed=list(c.failed) if outcome == "killed" else [], runner="cold")
                    cold_evidence(r, c)
                    if outcome == "crashed" and width > 1 and isinstance(runner, runners.Cold):
                        r["crash"] = dict(c.crash, cause="unchecked")  # it runs again alone (``all_cold``), which finds the cause
                    elif outcome == "crashed":
                        r["crash"] = cause_of(r, c, cap, lambda d: s.clock.write(target, d), data, orig)
                    stand_cold(r, c, cap, lambda d: s.clock.write(target, d), data, orig)
                    r["cold"]["outcome"] = r["outcome"]
                    ended(r, c)
                    if r["outcome"] == "killed" and r["kind"] != "control":
                        s.kills.append((r, data, t))
                except BaseException as e:  # noqa: BLE001
                    return failed(e)
                finally:
                    s.stopped = c.stopped

        threads = [threading.Thread(target=worker, args=(slots[i],), daemon=True) for i in range(width)]
        try:
            for th in threads:
                th.start()
            for th in threads:
                th.join()
        finally:
            with lock:
                stop.append(True)  # Ctrl+C: no thread starts another run
                work.clear()
            for c in list(live):
                c.close()  # kill the tests; each thread restores its file as its run returns
            for th in threads:
                _ended(th)
            for c in list(live):
                c.close()
        if errors:
            raise errors[0]
        late(todo)

    timed_out: list[tuple[dict, bytes, _Target]] = []  # mutants whose only cold run timed out: they run again after the last one
    again_by = 1 if timeout is not None else 2  # times the limit, unless --timeout set it

    def late(ran: list[tuple[dict, bytes, _Target]]) -> None:
        """
        Keep the mutants whose cold run timed out, for ``once_more``: the machine may have stalled. One that timed out in
        the warm session too has two runs that agree. A control runs again now, for its end decides what runs next.
        """
        new = [x for x in ran if x[0]["outcome"] == "timeout" and x[0].get("warm") != "timeout" and "first_try" not in x[0]]
        timed_out.extend(x for x in new if x[0]["kind"] != "control" and not any(x[0] is y[0] for y in timed_out))
        if controls := [x for x in new if x[0]["kind"] == "control"]:
            once_more(controls)

    def once_more(todo: list[tuple[dict, bytes, _Target]]) -> None:
        """
        Each mutant that timed out runs again with twice the limit. Side by side first, so those that hang wait together,
        once; one that ends there then runs alone, and that result counts.
        """
        for r, _, _ in todo:
            r["first_try"] = r["why"]
        cold_limit[0] = cold_limit[0] or limit
        slot(0).stopped = True
        left = todo
        if len(todo) > 1 and wide[0] and not getattr(runner, "serial", "") and (wide[0] > 1 or not isinstance(runner, runners.Cold)):
            cold_runs(todo, run_tests)
            left = [x for x in todo if x[0]["outcome"] not in ("timeout", "not-run")]
        if left:
            alone(left)
        for r, _, _ in todo:
            if r["outcome"] == "timeout":
                r["why"] = f"{r['first_try']}, and again when it was tried once more: {r['why']}"

    def evidence_rounds(items: list[tuple[dict, str, list[str], Path]], limit: float) -> int:
        """
        More evidence for warm kills, never a verdict. A kill's own child stops at its first failure (M3's verdict,
        unchanged). When that failure is not strong (assert, through), or --base named tests the change
        touched and none of them has checked the result yet, a fresh child runs the covering tests after that failure
        (the touched ones first), with the mutant, and stops at its first failure; up to three rounds. A fresh child
        each time, so no failure's leftover state reaches the next test. A strong failure found this way counts only
        when the same tests pass without the mutant. Returns the number of children run.
        """
        if not isinstance(runner, runners.WarmSession):
            return 0
        touched_ids = runner.touched if merge_base else set()
        state = []
        for r, text, tests, file in items:
            first = (r.get("failed") or [None])[0]
            if first not in tests:
                continue
            rest = tests[tests.index(first) + 1 :]
            state.append({"r": r, "text": text, "file": file, "rest": rest,
                          "touched": [t for t in rest if t in touched_ids]})
        n = 0
        for _ in range(3):
            todo = []
            for st in state:
                ev = st["r"].get("evidence") or []
                strong = any(e["kind"] in STRONG for e in ev)
                claim = any(e.get("touched") and e["kind"] in CLAIM for e in ev)
                if touched_ids and not claim and st["touched"]:
                    todo.append((st, st["touched"]))
                elif not strong and st["rest"]:
                    todo.append((st, st["rest"]))
            if not todo:
                break
            n += len(todo)
            checks = []
            for (st, tests), a in zip(todo, runner.mutants([(st["text"], tests, st["file"]) for st, tests in todo], limit)):
                if a.get("timeout") or "error" in a or "refused" in a:
                    st["cut"] = len(st["rest"])
                    st["rest"] = st["touched"] = []  # a hang or a crash here is not worth chasing
                    continue
                f = (a.get("failed") or [None])[0]
                ran = tests[: tests.index(f) + 1] if f in tests else tests
                st["rest"] = [t for t in st["rest"] if t not in ran]
                st["touched"] = [t for t in st["touched"] if t not in ran]
                for e in a.get("evidence") or []:
                    e = dict(e, probe=True)
                    if e["kind"] in STRONG:
                        checks.append((st, e, ran))
                    else:
                        st["r"].setdefault("evidence", []).append(e)
            if checks:
                n += len(checks)
                for (st, e, _), a in zip(checks, runner.checks([ran for _, _, ran in checks], limit)):
                    if not (a.get("failed") or a.get("timeout") or "error" in a or "refused" in a):
                        st["r"].setdefault("evidence", []).append(e)
        for st in state:
            # The search has a limit: a kill that stays weak with tests left is weak so far, and says so.
            left = st.get("cut") or len(st["rest"])
            if left and not any(e["kind"] in STRONG for e in st["r"].get("evidence") or []):
                st["r"]["evidence_left"] = left
        return n

    def batch(items: list[tuple], limit: float, run_tests: list[str]) -> list[dict]:
        """
        Run (mutant, function) pairs in the warm session: each with the tests that ran its lines, stopping at its first
        failure. A mutant no test reaches survives without a run. Survivors, timeouts and mutants the session would not
        swap then run cold (the cold verdict stands), several at once. The pairs may come from several functions and
        files: each runs with its own function's control and its own file's coverage.
        """
        rows, owners, jobs_, later = [], [], [], []
        texts: dict[int, tuple[str, list[str], Path]] = {}  # a warm kill's mutated source, its tests, its file
        for m, function in items:
            t = owner[id(m)]
            orig = t.plan.src
            r = t.row(m)
            if function is not None:
                r["function"] = function
            rows.append(r)
            owners.append(t)
            data = m.apply(orig)
            if m.kind != "control" and (broken := gen.still_parses(t.path, orig, data)):
                r.update(outcome="not-a-kill", why=broken, failed=[])
                continue
            fkey = (id(t), r["function"])
            if copy / t.rel_top not in runner.targets:
                r["went_cold"] = "the warm pytest session swaps Python code only"
                later.append((r, data, t))
                continue
            if m.kind != "control" and fkey not in proven:
                # The function's control did not die in memory: the tests reach it some way the swap and the coverage
                # map do not see (a subprocess, a reload), so neither a warm verdict nor "no coverage" would hold.
                r["went_cold"] = (unproven.get(fkey) or "its function's control was not killed in memory (the "
                                  "tests may run it in a subprocess or reload it)" if r["function"] else
                                  "it is outside any function, so no control proves the session runs it")
                later.append((r, data, t))
                continue
            span = t.spans.get(id(m))
            tests = runner.select(span, control=m.kind == "control", file=copy / t.rel_top)
            if tests == [] and runner.cold_only:
                r["went_cold"] = "no test of the warm session ran its lines, and the cold runs have more tests"
                later.append((r, data, t))
                continue
            if tests == []:
                a, b = span
                lines = f"line {a}" if a == b else f"lines {a}–{b}"
                r.update(outcome="survived", why=f"no coverage: no test ran {lines} in the baseline"
                         + (f" ({_n(len(runner.left_out), 'test')} left out)" if runner.left_out else ""), secs=0.0, failed=[],
                         runner="warm", tests_run=0, coverage="none")
                continue
            try:
                text = data.decode()
            except UnicodeDecodeError:
                r["went_cold"] = "the mutated file is not UTF-8"
                later.append((r, data, t))
                continue
            jobs_.append((r, data, text, tests, t))
        kills: list[tuple] = []
        tt = time.perf_counter()
        answers = (runner.mutants([(text, tests, copy / t.rel_top) for _, _, text, tests, t in jobs_], limit, stall=timeout is None)
                   if jobs_ else [])
        result["mutants_s"] = round(result.get("mutants_s", 0.0) + time.perf_counter() - tt, 2)
        for (r, data, text, tests, t), a in zip(jobs_, answers):
            r["tests_run"] = a.get("tests_run")
            if "disk" in a:
                if not disk_full(r):  # stopping it gave the space back: the run goes on
                    r.update(outcome="not-run", failed=[], why=f"{runners.disk_why()} while it ran, with "
                             f"{a['wrote'] / 1e6:,.0f} MB of its own temporary files")
            elif "refused" in a:
                r["went_cold"] = a["refused"]
                later.append((r, data, t))
            elif "crash" in a:
                # A forked child can crash on its own (a library that is not safe after fork), so a cold run decides.
                crash = runners.crash_of(a["crash"]["exit"], a["crash"]["test"], a["crash"]["output"])
                r.update(warm="crashed", warm_crash=crash,
                         went_cold="the warm child " + ("died from " + crash["signal"] if crash["signal"] else
                                                        f"ended with no result (exit {crash['exit']})"))
                later.append((r, data, t))
            elif "error" in a:
                r["went_cold"] = f"the warm child failed: {_one_line(a['error'], 160)}"
                later.append((r, data, t))
            elif a.get("timeout"):
                r.update(warm="timeout", secs=a.get("secs", round(limit, 3)))
                if a.get("test"):
                    r["hung"] = a["test"]
                later.append((r, data, t))  # a hang after fork is not a kill until a cold run agrees
            elif a.get("failed"):
                r.update(outcome="killed", why=runners._short(a.get("why") or a["failed"][0], 200), failed=a["failed"],
                         secs=a.get("secs", 0.0), runner="warm")
                if "evidence" in a:
                    r["evidence"] = a["evidence"]
                ran = tests if tests is not None else runner.all_tests()
                first = a["failed"][0]
                kills.append((r, data, ran[: ran.index(first) + 1] if first in ran else None, t))
                texts[id(r)] = (text, ran, copy / t.rel_top)
            elif not a.get("ran"):
                r["went_cold"] = "the tests that ran its lines all skipped"
                later.append((r, data, t))
            else:
                r.update(warm="survived", secs=a.get("secs", 0.0))
                later.append((r, data, t))  # a survivor is a lead: confirm it cold
        checked = [(r, data, prefix, t) for r, data, prefix, t in kills if prefix]
        for r, data, _, t in kills:
            if not any(r is c[0] for c in checked):
                r.update(outcome="", runner=None, went_cold="srcly could not place its failing test to check the kill")
                later.append((r, data, t))
        if checked:
            tt = time.perf_counter()
            stand_warm(checked, texts, limit, later)
            result["checks_s"] = round(result.get("checks_s", 0.0) + time.perf_counter() - tt, 2)
        tt = time.perf_counter()
        probed = evidence_rounds([(r, *texts[id(r)]) for r, _, _, _ in kills
                                  if r.get("outcome") == "killed" and r.get("runner") == "warm" and id(r) in texts
                                  and r.get("kind") != "control"], limit)
        if probed:
            result["evidence_s"] = round(result.get("evidence_s", 0.0) + time.perf_counter() - tt, 2)
        for r, t in zip(rows, owners):
            fkey = (id(t), r.get("function"))
            if r.get("kind") == "control" and r.get("runner") == "warm" and r.get("outcome") == "killed":
                proven.add(fkey)
            elif r.get("kind") == "control" and r.get("went_cold"):
                unproven[fkey] = r["went_cold"]
        settle(later, run_tests)
        for r in rows:
            r.setdefault("secs", 0.0)
        return rows

    def judge(t: _Target, rows: list[dict]) -> None:
        """A function's kill strength (from the evidence) and its survivors' rank, as a run of its own gives them."""
        covering = None
        if isinstance(runner, runners.WarmSession) and runner.covmap is not None:
            def covering(r: dict) -> set[str] | None:
                m = t.by_id.get(r["id"])
                span = t.spans.get(id(m)) if m is not None else None
                if span is None or (id(t), r.get("function")) not in proven:
                    return None
                if any(not span[0] <= e["line"] <= span[1] for e in r.get("edits") or []):
                    return None  # an edit outside the function: its tests are not this function's
                return set(runner.select(span, file=copy / t.rel_top) or []) | runner.cold_only
            result["stop"] = "first failure; evidence children for weak or unclaimed kills"
            if merge_base:
                result["touched_tests"] = sorted(runner.touched)
        _judge(rows, covering, bool(merge_base))
        _rank(rows, t.by_id)

    def na_all(na: str) -> int:
        """The whole session is N/A (the tests failed before any mutant): every function's receipt says why."""
        for t in targets:
            if t.result is not result:
                _finish(t.result, fmt, na=na)
        return _finish(result, fmt, na=na)

    stall = timeout if timeout is not None else STALL

    def baseline() -> tuple[str, str, int, float]:
        """
        The tests with nothing changed. A pytest test that fails or hangs there would seem to catch every mutant, so
        the runner leaves it out by name; the seconds are then those of the run that passed without it.
        """
        if isinstance(runner, runners.WarmVitest) or runner.kind != "pytest":
            return timed(BASELINE_LIMIT)
        t = time.perf_counter()
        first = runner.run if isinstance(runner, runners.WarmSession) else runner.steady
        got = first(BASELINE_LIMIT, stall)
        if again := getattr(runner, "again", ""):
            notes.append(again)
        return *got, runner.took if runner.left_out or again else time.perf_counter() - t

    def alone(todo: list[tuple[dict, bytes, _Target]]) -> None:
        """Cold runs with nothing beside them, in the run's own copy."""
        was, wide[0] = wide[0], 0
        ours = {id(r) for r, _, _ in todo}
        for s in slots:
            s.kills = [k for k in s.kills if id(k[0]) not in ours]
        for r, _, _ in todo:
            for k in ("crash", "cold", "alone", "passed_over", "no_answer", "evidence"):
                r.pop(k, None)
        cold_runs(todo, run_tests)
        wide[0] = was

    def leftovers() -> list[tuple]:
        """
        After the last mutant: the tests once more, with nothing changed, in each copy where a mutant died cold. When
        they fail, a test left something behind there that may have made the kills after it. Each of those mutants
        runs again, in a copy where the tests pass first. Before that, the mutants that timed out run ``once_more``. The
        (target, row) of each that ran again.
        """
        tried = [x for x in timed_out if x[0]["outcome"] == "timeout"]
        timed_out.clear()
        budget = life.progress.budget
        if tried and budget is not None and time.time() - life.progress.started >= budget:
            seen = sum(not hidden(t, r) for r, _, t in tried)
            if seen:
                notes.append(f"{_n(seen, 'mutant')} timed out once and did not run again, because the time budget ended (--budget {budget:g})")
            tried = []
        elif tried:
            once_more(tried)
            seen = [r for r, _, t in tried if not hidden(t, r)]
            ends = collections.Counter(OUTCOME_TEXT.get(r["outcome"], r["outcome"]) for r in seen)
            if seen:
                notes.append(f"{_n(len(seen), 'mutant')} timed out and ran again after the others"
                             f"{', with twice the limit' if again_by > 1 else ''}: " + ", ".join(f"{n} {k}" for k, n in ends.items()))
        again = []
        for s in slots:
            if not s.kills:
                continue
            c = runners.Cold(s.ccwd, s.cmd, run_tests, s.scratch, s.env)
            c.stopped = True
            if not c.sound(cold_limit[0] or limit) and not c.closed:
                no_room(c)  # then nobody knows, and ``alone`` leaves them as not run
                again += s.kills
                s.stopped = True
            s.kills = []
        for x in again:
            slot(0).stopped = True
            alone([x])
        for s in slots:
            s.kills = []
        if again and not life.progress.full:
            notes.append(f"after the mutants, the tests failed in a copy with nothing changed (a test left something behind): "
                         f"{_n(len(again), 'mutant')} that died there ran again")
        return [(t, r) for r, _, t in [*tried, *again]]

    def one_by_one() -> bool:
        """Whether cold runs with no warm runner go one after the other: they collide, or copies cost more than they save."""
        if not isinstance(runner, runners.Cold) or wide[0] > 1:
            return False
        # The controls come first: the copies made for them serve the mutants after them too.
        left = sum(len(t.ms) for t in targets) - life.progress.done
        return wide[0] == 0 or not _worth_copies(left, jobs, result["baseline_s"], box.another_s)

    def all_cold(part: list[tuple]) -> list[dict]:
        """
        Mutants with no warm runner. Several run at once, each in its own copy, when that pays. They then get more time,
        as much as the unmutated tests are slower beside each other, so several that hang wait together, once. A crash,
        a kill that no test confirmed by itself, or a run that ended only in that extra time runs again alone. When the
        unmutated tests no longer pass side by side after the part, the whole part does.
        """
        rows, todo = [], []
        for m, t in part:
            r = t.row(m)
            data = m.apply(t.plan.src)
            if m.kind != "control" and (broken := gen.still_parses(t.path, t.plan.src, data)):
                r.update(outcome="not-a-kill", why=broken, failed=[])
            else:
                todo.append((r, data, t))
            rows.append(r)
        cold_limit[0] = cold_limit[0] or limit
        tt = time.perf_counter()
        crashed = len(clean_crashes)
        if one_by_one():
            alone(todo)
        else:
            cold_runs(todo, run_tests)
            if wide[0] > 1 and len(todo) > 1:
                result["cold_jobs"] = wide[0]
                del clean_crashes[crashed:]  # seen beside others
                alone_clean.clear()
                # So may be a kill whose test did not fail alone: another run beside that check can have changed its end.
                again = [x for x in todo if x[0]["outcome"] == "crashed" or x[0].get("no_answer")
                         or x[0]["outcome"] == "not-a-kill" and x[0].get("passed_over")
                         or x[0]["outcome"] != "timeout" and "first_try" not in x[0] and "cut" not in x[0].get("cold", {})
                         and x[0].get("cold", {}).get("secs", 0) > cold_limit[0]]
                # Tests that collide can also pass with a mutant they would catch alone: no verdict of the part holds then.
                rest = [x for x in todo if x[0]["outcome"] != "not-run" and x not in again]
                if rest and not life.progress.full and (clash := together(wide[0], run_tests)[0]) and not runners.low_disk():
                    notes.append(f"the unmutated tests failed beside each other after the mutants ({clash}): {_n(len(rest), 'mutant')} ran again "
                                 "alone, and the rest one at a time")
                    wide[0] = 0
                    again += rest
                elif rest and not life.progress.full:
                    for s in slots[: wide[0]]:
                        s.kills = []  # the tests just passed there
                alone(again)
        result["confirm_s"] = round(result.get("confirm_s", 0.0) + time.perf_counter() - tt, 2)
        return rows

    def some(part: list[tuple]) -> list[dict]:
        """A part of the mutants, each (mutant, target), to their final rows, as the run's record keeps them."""
        rows = tried_out(part)
        if _broken(result):
            for r in rows:
                if r["kind"] != "control" and r["outcome"] in ("survived", confirm.UNCONFIRMED):
                    r["finished"] = False  # it never met the tests that are left out of every run
        return rows

    def tried_out(part: list[tuple]) -> list[dict]:
        if isinstance(runner, runners.WarmSession):
            return batch([(m, None) for m, _ in part], limit, run_tests)
        if isinstance(runner, runners.Cold) and not (life.progress.put_off and part[0][0].kind != "control"):
            return all_cold(part)
        got = [mutant(m, limit, run_tests) for m, _ in part]
        flush(limit, run_tests)
        return got

    if life.probe:
        life.probe.check(slot, targets, top, cwd)  # first: a probe that proves nothing stops the run before an hour of tests
    def not_run(t: _Target, m) -> dict:
        return t.row(m) | {"outcome": "not-run", "why": life.progress.why, "failed": []}

    tried: list[dict] = []
    control = None
    for cand in cands:
        life.to("baseline")
        run_tests = callers.rel_to(cand.tests, top, run_dir)
        result.update(tests=[os.path.relpath(top / t, cwd) for t in cand.tests], tests_from=cand.source)
        touched.clear()
        touched_files.clear()
        if merge_base:
            for t in _test_files(top, cand.tests):
                if lines := _change(top, merge_base, t).lines:
                    touched[t] = sorted(lines)
        if cand.callers:
            result["callers"] = cand.callers
        env.pop("SRCLY_LEAVE_OUT", None)
        result.pop("left_out", None)
        t0 = time.perf_counter()
        use(None)
        runners.until = life.progress.until()
        if not cold and kind in ("vitest", "pytest"):
            try:
                if kind == "vitest":
                    (scratch / "cold-baseline").mkdir(exist_ok=True)
                    use(runners.WarmVitest(ccwd, cmd, run_tests, files, env,
                                           runners.Cold(ccwd, cmd, run_tests, scratch / "cold-baseline", env)))
                else:
                    # The session swaps Python code: a TypeScript file in the same diff runs cold (see batch).
                    py = [f for f in files if gen.language(f) == "python"]
                    if not py:
                        raise runners.WarmError("no file it mutates is Python")
                    (scratch / "cold-baseline").mkdir(exist_ok=True)
                    use(runners.WarmSession(ccwd, cmd, run_tests, py, scratch, env, jobs,
                                            runners.Cold(ccwd, cmd, run_tests, scratch / "cold-baseline", env),
                                            touched={os.path.realpath(copy / t): v for t, v in touched.items()},
                                            stall=stall))
            except runners.OverBudget:
                pass  # the cold run below does not start, and says so
            except (runners.WarmError, OSError) as e:
                notes.append(f"warm {kind} did not start ({' '.join(str(e).split())}); ran cold")
        if runner is None:
            use(runners.Cold(ccwd, cmd, run_tests, scratch, env))
        result["startup_s"] = round(time.perf_counter() - t0, 2)

        # Baseline: the unmutated tests must pass. A warm runner that fails it gets one cold try.
        t0 = time.perf_counter()
        try:
            outcome, why, passed, secs = baseline()
        except runners.WarmError as e:
            outcome, why, passed, secs = "not-a-kill", " ".join(str(e).split()), 0, 0.0
        except runners.OverBudget:
            outcome = "not-run"
        if outcome != "survived" and runner.name != "cold" and not runners.over():
            notes.append(f"{runner.name} failed the baseline ({' '.join(why.split())}); ran cold")
            use(runners.Cold(ccwd, cmd, run_tests, scratch, env))
            outcome, why, passed, secs = baseline()
        over, runners.until = runners.over(), None
        if outcome != "survived" and over:
            runner.close()
            life.progress.over_early()
            result.update(runner=runner.name, baseline_s=round(time.perf_counter() - t0, 2), baseline="not finished")
            control = not_run(targets[0], targets[0].ms[0]) if not many and targets[0].ms[0].kind == "control" else None
            break
        if left := getattr(runner, "left_out", None):
            only_cold = getattr(runner, "cold_only", set())
            result["left_out"] = [{"test": t, "why": w, "runs": "cold only" if t in only_cold else "none"} for t, w in left.items()]
            for tests, what in ((sorted(left.keys() - only_cold), "left out {n}, no use as a judge of mutants: with nothing changed"),
                                (sorted(only_cold), "only the cold runs have {n}: in a forked child with nothing changed")):
                if tests:
                    notes.append(f"{what.format(n=_n(len(tests), 'test'))}, {_some([f'{t} {left[t]}' for t in tests], FULL)}")
        result.update(runner=runner.name, baseline_s=round(secs, 2), baseline=why)
        guard.check()  # the baseline ran every runner's start: stop before the mutants if it installed
        if outcome == "survived" and runner.ran is not None:
            # Runner config (a Vitest `include`, pytest `addopts = -k`) or a skip can leave a listed file with no test
            # that ran, and Vitest's path filter can run more: the report names the files that ran (#718).
            outcome, why = _ran(result, notes, cand, run_tests, runner.ran, ccwd, copy, top, cwd, outcome, why)
        if outcome != "survived":
            tail = getattr(runner, "last_output", "")
            detail = f"\n{tail.strip()[-1500:]}" if tail and fmt == "md" else ""
            result["tried"] = tried
            if outcome == "not-run":
                return na_all(f"{why} while the tests ran with nothing changed, so no mutant ran")
            if left and outcome == "not-a-kill":
                return na_all(f"no test is left to judge a mutant: with nothing changed, "
                              f"{_some([f'{t} {w}' for t, w in left.items()])}{detail}")
            return na_all(f"the tests fail before any mutant ({outcome}: {_one_line(why, 160)}); fix them or narrow "
                          f"--tests{detail}")
        life.to("mutate")
        cold_baseline = getattr(runner, "cold_baseline", None)
        whole[0] = passed if isinstance(runner, runners.Cold) else cold_baseline[2] if cold_baseline else None
        limit = timeout if timeout is not None else max(MIN_LIMIT, 10 * secs)
        result["timeout_s"] = round(limit, 2)
        if isinstance(runner, runners.WarmSession):
            cold_secs = runner.cold_secs or secs
            cold_limit[0] = timeout if timeout is not None else max(MIN_LIMIT, 10 * cold_secs)
            if runner.serial:
                notes.append(f"{runner.serial}: mutants and cold runs went one at a time")
            result.update(jobs=runner.jobs, cold_baseline_s=round(cold_secs, 2), cold_timeout_s=round(cold_limit[0], 2),
                          selection="covering tests" if runner.covmap is not None else "every test")
            if runner.covmap is None:
                notes.append(f"each mutant runs every test: {runner.coverage_why}")
        if isinstance(runner, runners.WarmVitest):
            cold_secs = runner.cold_secs or secs
            cold_limit[0] = timeout if timeout is not None else max(MIN_LIMIT, 10 * cold_secs)
            result.update(jobs=jobs, cold_baseline_s=round(cold_secs, 2), cold_timeout_s=round(cold_limit[0], 2),
                          selection="every listed test file")
        if many:
            break  # one test list for every function: each function's control below decides whether it runs it
        ms = targets[0].ms
        if ms[0].kind != "control":
            control = None  # mutants outside any function: nothing to prove, the first list runs them
            break
        control = mutant(ms[0], limit, run_tests)
        flush(limit, run_tests)  # a warm kill of the control is backed (or run cold) before it decides the list
        if control["outcome"] == "killed" or life.progress.cut:
            break  # cut: the disk is full, so no mutant runs and nothing is known about the function
        # These tests do not fail when the function throws, so they can kill no mutant: the next hop does not carry them.
        tried.append({"tests_from": cand.source, "tests": result["tests"], "control": control["outcome"], "reach": _reach(control["outcome"]),
                      "why": control["why"]})
        result.pop("callers", None)
    else:
        t = targets[0]
        result["tried"] = tried
        result["control"] = control
        result["rows"] = [control]
        return _finish(result, fmt, na=_control_na(t.plan, tried))
    result["tried"] = tried
    if not life.progress.early:
        life.progress.ready([os.path.relpath(cwd / x, top) for x in result["tests"]], env, kind, result.get("left_out", []))

    def probed(code: int) -> int:
        if life.progress.against:
            life.progress.against.part(targets, result, life.progress.state, lambda res: _finish(res, "json", na=res.get("na")))
            if many:
                _add_up(result, targets)
        judgments.apply(targets, top, result)
        if life.probe:
            life.probe.run(targets, slot, slots, jobs, life.progress, result)
        if many:
            result["weakest"] = weakest.table({**result, "functions": [t.result for t in targets]})
        return code

    if many:
        return probed(_run_many_in_session(targets, result, fmt, jobs, one_by_one, some, judge, life.progress, leftovers))
    t = targets[0]
    ms, row, controls = t.ms, t.row, t.controls
    result["control"] = control
    # Each other function a caller-written mutant is in gets its own control: a mutant whose function the tests do not
    # run cannot be killed, so it is not a kill, not a survivor.
    extra, dead = [], {}
    live = [(fn, c) for fn, c in controls.items() if c is not None]
    for fn, c in controls.items():
        if c is None:
            dead[fn] = f"{fn} has no statement for a control"
    if life.progress.early:
        extra = [not_run(t, c) | {"function": fn} for fn, c in live]
    elif isinstance(runner, runners.WarmSession):
        extra = batch([(c, fn) for fn, c in live], limit, run_tests) if live else []
    else:
        extra = [mutant(c, limit, run_tests, function=fn) for fn, c in live]
        flush(limit, run_tests)
    for (fn, _), r in zip(live, extra):
        if r["outcome"] == "timeout":
            dead[fn] = f"the control of {fn} timed out, so srcly cannot tell whether the tests run it"
        elif r["outcome"] != "killed" and not life.progress.cut:
            dead[fn] = (f"the control of {fn} {r['outcome']} ({_one_line(r['why'], 80)}): no test fails when it throws"
                        if r["outcome"] == "survived" else
                        f"the control of {fn} gave no result ({_one_line(r['why'], 80)}), so srcly cannot tell whether the tests run it")
    result["controls"] = extra
    rest = ms[1:] if control is not None else ms
    rows = [r for r in [control, *extra] if r is not None]
    for r in rows:
        life.progress.keep(t, r)
    todo = [m for m in rest if row(m)["function"] not in dead]
    done = iter(life.progress.run([(m, t) for m in todo], some, jobs, one_by_one, leftovers))
    for m in rest:
        r = row(m)
        if r["function"] in dead:
            rows.append(r | {"outcome": "not-a-kill", "why": dead[r["function"]], "failed": []})
            life.progress.keep(t, rows[-1])
        else:
            rows.append(next(done))
    result["rows"] = rows
    judge(t, rows)
    return probed(_finish(result, fmt))


def _worth_copies(n: int, jobs: int, each: float, copy_s: float) -> bool:
    """
    Whether ``n`` cold runs of ``each`` seconds are worth running side by side. That costs a copy for each, the
    unmutated runs before and after, and some of the speed.
    """
    width = min(jobs, n)
    return width > 1 and width * copy_s + 3 * each + 1.5 * n * each / width < 0.8 * n * each


PAYS = 1.3  # how many times faster copies side by side must be than one after the other
ALONE = 5  # failing tests srcly tries alone before it says none of them carries the kill
OUTCOME_TEXT = {"timeout": "timed out", "crashed": "crashed", "not-run": "did not run", "not-a-kill": "gave no result"}


def _reach(outcome: str) -> str:
    """What a control that no test killed says about the tests: ``no-failure`` when they all passed, else ``unknown``."""
    return "no-failure" if outcome == "survived" else "unknown"


def _control_line(control: dict) -> str:
    if control["outcome"] == "killed":
        return f"Control: killed ({_one_line(control['why'], 100)}); the tests run this function."
    return (f"Control: {OUTCOME_TEXT.get(control['outcome'], control['outcome'])} ({_one_line(control['why'], 100)}); "
            "nobody knows yet whether the tests run this function.")


def _control_na(plan, tried: list[dict]) -> str:
    """Why a function is N/A when its control was killed by no test list tried. Only a survivor says the tests passed."""
    hint = (" If the project is installed in its .venv as editable, the tests may import the checkout's copy."
            if plan.language == "python" else "")
    last = tried[-1]
    where = ("the listed tests" if last["tests_from"] == "--tests"
             else f"the tests of the file and of its callers up to {callers.HOPS} hops ({len(tried)} lists tried)")
    unsure = next((t for t in tried if t["control"] != "survived"), None)
    if unsure is not None:
        cause = (" A throw at the first line can stop an event that a test waits for." if unsure["control"] == "timeout" else "")
        return (f"the control mutant {OUTCOME_TEXT[unsure['control']]} ({_one_line(unsure['why'], 100)}), so srcly cannot tell "
                f"whether {', '.join(unsure['tests'])} reach {plan.symbol}.{cause} Pass --tests with a test that fails "
                f"when it throws.{hint}")
    return (f"the control mutant survived ({_one_line(last['why'], 100)}): with a throw at its first line, "
            f"{where} still pass: they do not call {plan.symbol}, something catches the throw, or a test accepts any error. "
            f"Pass --tests with a test that fails when it throws.{hint}")


def _run_many_in_session(targets, result, fmt, jobs, serial, some, judge, prog, last) -> int:
    """
    Every function of a whole-diff run, after the one baseline: each function's control, then the mutants of every
    function whose control died (``some`` runs a part of either in one warm batch, so the session's children span
    functions). A function whose control did not die is N/A, with its control, as a one-function run with --tests is.
    """
    with_control = [t for t in targets if t.ms and t.ms[0].kind == "control"]
    # Every control's verdict is final before the mutants: a warm kill is backed or run cold.
    controls = prog.run([(t.ms[0], t) for t in with_control], some, jobs, serial)
    control_of = {id(t): r for t, r in zip(with_control, controls)}
    alive = []
    for t in targets:
        t.result.update(tests=result["tests"], tests_from=result["tests_from"], tried=[])
        c = control_of.get(id(t))
        # When the run ended before this function's control, nothing is known about it: its mutants did not run either.
        if c is not None and c["outcome"] != "killed" and not (c["outcome"] == "not-run" and prog.cut):
            t.result.update(control=c, rows=[c], tried=[{"tests_from": result["tests_from"], "tests": result["tests"],
                                                          "control": c["outcome"], "reach": _reach(c["outcome"]), "why": c["why"]}])
            t.result["na_reason"] = f"control-{c['outcome']}"
            _finish(t.result, fmt, na=_control_na(t.plan, t.result["tried"]))
            continue
        t.result["control"] = c
        t.result["controls"] = []
        alive.append(t)
    rest = [(m, t) for t in alive for m in (t.ms[1:] if control_of.get(id(t)) is not None else t.ms)]
    rows_of: dict[int, list[dict]] = {id(t): [] for t in alive}
    for (m, t), r in zip(rest, prog.run(rest, some, jobs, serial, last)):
        rows_of[id(t)].append(r)
    for t in alive:
        c = control_of.get(id(t))
        t.result["rows"] = [r for r in [c, *rows_of[id(t)]] if r is not None]
        judge(t, t.result["rows"])
        _finish(t.result, fmt)
    ran = [t for t in targets if "na" not in t.result]
    return _finish(result, fmt, na=None if ran else "no function's control died")


def _ran(result, notes, cand, run_tests, ran, ccwd, copy, top, cwd, outcome, why) -> tuple[str, str]:
    """Set ``result["tests"]`` to the listed test files that ran, then any others that ran; note the difference."""
    ran = {Path(os.path.realpath(r)) for r in ran}
    listed = [Path(os.path.realpath(ccwd / t)) for t in run_tests]
    hit = [any(r == f or r.is_relative_to(f) for r in ran) for f in listed]
    extra = sorted(r for r in ran if not any(r == f or r.is_relative_to(f) for f in listed))
    own = Path(os.path.realpath(copy))
    shown = [os.path.relpath(top / r.relative_to(own), cwd) if r.is_relative_to(own) else str(r) for r in extra]
    missing = [t for t, h in zip(result["tests"], hit) if not h]
    result["tests"] = [t for t, h in zip(result["tests"], hit) if h] + shown
    if missing:
        notes.append(f"the runner ran no test in {_n(len(missing), 'listed test file')} (its config left them out, or "
                     f"every test skipped): {', '.join(missing)}; the Tests line names the files that ran")
    if shown:
        notes.append(f"the runner also ran {_n(len(shown), 'test file')} srcly did not list: {', '.join(shown)}")
    if not any(hit):
        return "not-a-kill", f"the runner ran none of the listed test files ({cand.source})"
    return outcome, why


STRONG = ("assert", "through")  # as pytest_plugin/srcly_ran.py: a test checked, or the function raised
CLAIM = ("assert",)  # a test asserted on the result


def _judge(rows: list[dict], covering, claims: bool) -> None:
    """
    Each kill's strength from its evidence: strong when a test that ran the mutant's lines failed on an assertion or
    saw an error raised through the mutated function; weak when only later errors (in the test's own code too),
    timeouts or tests that never ran the lines failed. Claimed (with --base): a test the change touched asserted on
    the result. A failure that came after another one in the same run never counts. A kill with no evidence (Vitest,
    node --test, a hidden plugin) gets no strength.
    """
    for r in rows:
        if r["kind"] == "control" or r["outcome"] != "killed" or "evidence" not in r:
            continue
        cov = covering(r) if covering is not None else None
        for e in r["evidence"]:
            if cov is not None and e["test"] not in cov:
                e["seen"], e["kind"] = e["kind"], "uncovered"  # it never ran these lines: a flake or an order effect
        clean = [e for e in r["evidence"] if not e.get("after_failure")]
        if not clean:
            continue
        r["strength"] = "strong" if any(e["kind"] in STRONG for e in clean) else "weak"
        if claims:
            # A touched test's own assertion, not its fixtures': a conftest assert fails every test that uses it.
            r["claimed"] = any(e.get("touched") and e["kind"] in CLAIM and e.get("when", "call") == "call" for e in clean)


GUARD = "a guard that returns or raises"


def _broken(res: dict) -> list[str]:
    """The tests no run has, because they fail with nothing changed. Nobody knows which mutants they would catch."""
    return [t["test"] for t in res.get("left_out", []) if t["runs"] == "none"]


def _rank(rows: list[dict], by_id: dict) -> None:
    """
    Order the survivors by stated reasons, no score (R15): leads (untagged) before low-signal ones (tagged); within
    each, in a statement the change touches (``on_change``), then a mutant the caller wrote (a defense the change claims), then
    one in a guard that returns or raises; ties keep the plan's order.
    """
    for outcome in ("survived", confirm.UNCONFIRMED):  # each in an order of its own
        _rank_some([r for r in rows if r["kind"] != "control" and r["outcome"] == outcome], by_id)


def _rank_some(surv: list[dict], by_id: dict) -> None:
    keys = []
    for i, r in enumerate(surv):
        m = by_id.get(r["id"])
        reasons = []
        on = r.get("on_change", False)
        if on:
            reasons.append("in a statement the change touches")
        if r["source"] != "srcly":
            reasons.append("a mutant you wrote: a defense the change claims")
        guard = getattr(m, "guard", False) or r["kind"] == "drop-guard"
        if guard:
            reasons.append(GUARD + ("; no test enters its body" if r.get("coverage") == "none" and r["kind"] == "drop-guard"
                                    else ""))
        r["rank_reasons"] = reasons
        r["lead"] = not r.get("tags")
        keys.append((not r["lead"], not on, r["source"] == "srcly", not guard, i))
    for k, (_, r) in enumerate(sorted(zip(keys, surv), key=lambda kr: kr[0]), 1):
        r["rank"] = k


def _where(folder: Path, top: Path) -> str:
    return "the checkout root" if folder == top else os.path.relpath(folder, top)


def _n(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def _finish(result: dict, fmt: str, na: str | None = None) -> int:
    if na:
        result["na"] = na
    rows = [r for r in result.get("rows", []) if r["kind"] != "control"]
    result["counts"] = {o: sum(1 for r in rows if r["outcome"] == o) for o in OUTCOMES}
    if lost := len(rows) - sum(result["counts"].values()):
        raise RuntimeError(f"{_n(lost, 'mutant')} with an outcome that no count has: {sorted({r['outcome'] for r in rows} - set(OUTCOMES))}")
    if rows and not na:
        result["leads"] = sum(1 for r in rows if r["outcome"] == "survived" and r.get("lead", True))
        result["weak_kills"] = sum(1 for r in rows if r.get("strength") == "weak")
        tags: dict[str, dict[str, int]] = {}
        for r in rows:
            for t in r.get("tags") or []:
                c = tags.setdefault(t, {"killed": 0, "survived": 0, "other": 0})
                k = r["outcome"] if r["outcome"] in ("killed", "survived") else "no_verdict" if r["outcome"] in confirm.PUT_OFF else "other"
                c[k] = c.get(k, 0) + 1
        if tags:
            result["tag_counts"] = tags
    return NA_EXIT if na else 0


def _lead(file: str, r: dict) -> str:
    return f"{file}:{r['line']} {r['outcome']} {_edit(r)}"



def _format_plan(res: dict) -> str:
    out = [_head(res), *_scope_line(res), *holdout.lines(res), ""]
    for m in res["planned"]:
        name = f" {m['name']}" if m.get("name") else ""
        tags = f" (low signal: {', '.join(m['tags'])})" if m.get("tags") else ""
        out.append(f'{res["file"]}:{m["line"]} {m["kind"]}{name} "{_one_line(m["old"])}" → "{_one_line(m["new"])}" '
                   f'[{m["id"]}]{tags}')
    return "\n".join(out)


def _head(res: dict) -> str:
    nested = res["nested_functions"]
    extra = f"; {nested} nested function{'s' if nested != 1 else ''} not mutated" if nested else ""
    skipped = ", ".join(f"{n} {k}" for k, n in sorted(res["skipped_markers"].items()))
    skip = f"; no mutant for {skipped}" if skipped else ""
    a, b = res["lines"]
    if res.get("caller_mutants"):
        theirs = res["caller_mutants"]
        own = res["mutants"] - theirs
        replay = f" (replay of {res['replay']})" if res.get("replay") else ""
        return (f"srcly mutate {res['file']}:{res['symbol']} (lines {a}–{b}): {theirs} caller-written mutant"
                f"{'s' if theirs != 1 else ''}{f' and {own} of its own' if own else ''}{replay}")
    replay = f" (replay of {res['replay']})" if res.get("replay") else ""
    return (f"srcly mutate {res['file']}:{res['symbol']} (lines {a}–{b}): {res['decision_points']} decision points, "
            f"{res['mutants']} mutants{extra}{skip}{replay}")


def _format_many(res: dict, planned: bool = False) -> str:
    """A whole-diff run: the session once, then each function's own report without the session's lines."""
    ch = res.get("changed")
    fns = res["functions"]
    na = sum(1 for f in fns if "na" in f)
    late = sum(1 for f in fns if "na" not in f and f.get("rows") and all(r["outcome"] == "not-run" for r in f["rows"]))  # it ended first
    within = res.get("within")
    what = (f"--changed against {ch.get('base') or 'the branch base'}" if ch else
            f"--in {' '.join(within['paths'])}" if within else "several --at")
    head = f"srcly mutate {what}: {_n(len(fns), 'function')}" + (
        "" if planned else f", {len(fns) - na - late} ran, {na} N/A" + (f", {late} not reached" if late else ""))
    out = [head]
    if line := _build_line(res):
        out.append(line)
    skipped = (ch or {}).get("skipped", [])
    if left := collections.Counter(s["reason"] for s in skipped if s["reason"] in ("deleted", "not-code")):
        # Nobody expects a mutant here: a count, with each one in --format json.
        out.append(f"Left out: {_n(left['deleted'], 'deleted function')}, {_n(left['not-code'], 'function')} in test or other files")
    for s in skipped:
        if s["reason"] in left:
            continue
        out.append(f"Skipped {s['file']}:{s['symbol']}: {s['why']}")
    out += whole_files.lines(within["skipped"]) if within else []
    out += _scope_line(res) if not within or res.get("merge_base") else []
    if not planned:
        # The diff's base and merge base are per function (each has its own changed lines and "Change:" line below);
        # the session's lines are only how the run went, and `_format` reads changed_lines whenever `base` is there.
        session = {k: v for k, v in res.items()
                   if k not in ("functions", "rows", "counts", "control", "base", "merge_base", "scope")}
        session.update(nested_functions=0, skipped_markers={}, lines=[0, 0], file="", symbol="", decision_points=0,
                       mutants=0)
        lines = _format(session | {"rows": [], "counts": res["counts"]}).splitlines()
        # Keep the session's own lines: tests, runner, warm session, notes and N/A; not the empty head or counts.
        out += [line for line in lines[1:] if line.startswith(("Tests", "Ran ", "Runner", "Warm", "Note", "N/A"))]
        # A function with no result is never left to a count: each is named with its reason.
        na: dict[str, list[str]] = {}
        for f in fns:
            if "na" in f and "na" not in res:
                na.setdefault(f.get("na_reason") or f["na"], []).append(f"{f['file']}:{f['symbol']}")
        for reason, at in na.items():
            out.append(f"N/A, {NA_TEXT.get(reason, '{n}: ' + reason).format(n=_n(len(at), 'function'))}: {', '.join(at)}")
        out += ["", *_outcomes(fns, res)]
        return "\n".join(out)
    out += holdout.lines(res)
    for f in fns:
        out += ["", _format_plan(f)]
    return "\n".join(out)


def _scope_line(res: dict) -> list[str]:
    """Which mutants the run limited itself to, and how many it left out."""
    scope = res.get("scope")
    if not scope:
        return []
    if scope.get("why"):
        return ["Scope: whole functions; with no --base there is no change to limit the mutants to"]
    since = f"since {res['base']} ({res['merge_base'][:12]})"
    if scope["mutants"] == "function":
        return [f"Scope: whole functions (--whole-function); the change is {since}"]
    out = [f"Scope: statements changed {since}; {_n(scope['left_out'], 'mutant')} on other lines left out (--whole-function runs them)"]
    if scope.get("without_mutant"):
        out.append(f"Changed lines with no mutant: {_spans(scope['without_mutant'])}")
    return out


def _build_line(res: dict) -> str | None:
    """Which srcly produced the run: the version, and the commit when it is known (a release's version is not enough)."""
    if "srcly" not in res:
        return None
    commit = res.get("srcly_commit")
    return f"srcly {res['srcly']}" + (f" at {commit[:12]}{' (uncommitted changes)' if res.get('srcly_dirty') else ''}"
                                     if commit else " (commit unknown)")


def _format(res: dict) -> str:
    out = [_head(res)]
    if line := _build_line(res):
        out.append(line)
    out += _scope_line(res)
    for t in res.get("tried", []):
        said = ("the control survived", "none of them fails when it throws") if t["control"] == "survived" else \
            (f"the control {OUTCOME_TEXT.get(t['control'], t['control'])}", "whether they reach it is unknown")
        out.append(f"Tried {_n(len(t['tests']), 'test file')} from {t['tests_from']}: {said[0]} "
                   f"({_one_line(t['why'], 60)}), so {said[1]}: {', '.join(t['tests'])}")
    if "tests" in res:
        out.append(f"Tests ({len(res['tests'])}, from {res['tests_from']}): {', '.join(res['tests']) or 'none'}")
    if res.get("callers"):
        out.append(f"Callers at that hop: {', '.join(res['callers'])}")
    if "run_from" in res:
        out.append(f"Ran from: {res['run_from']}")
    if "ran_as" in res:
        out.append(f"Ran as: {' '.join(res['ran_as'])} (the package script)")
    if "runner" in res and "copy_s" in res:
        out.append(f"Runner: {res['runner']}; copy {res['copy_s']} s, start {res['startup_s']} s, baseline {res['baseline_s']} s"
                   + (f" ({res['baseline']})" if res.get("baseline") else "")
                   + (f"; timeout {res['timeout_s']:.0f} s per mutant" if "timeout_s" in res else "")
                   + (f"; up to {res['cold_jobs']} mutants at once, each in its own copy" if "cold_jobs" in res else ""))
    if "jobs" in res and "cold_baseline_s" in res:
        out.append(f"Warm session: {res['jobs']} at once, {res['selection']} per mutant, stops at the first failure; "
                   f"mutants {res.get('mutants_s', 0)} s in memory, "
                   f"{'no cold run of a mutant (--no-confirm)' if res.get('no_confirm') else f'cold runs {res.get("confirm_s", 0)} s'} "
                   f"(cold baseline {res['cold_baseline_s']} s, timeout {res['cold_timeout_s']:.0f} s)")
    if "evidence_s" in res:
        out.append(f"Kill evidence: {res['evidence_s']} s more for weak or unclaimed kills (fresh runs past the first "
                   f"failure; the verdicts stay the first run's)")
    if "base" in res:
        touched = res.get("touched_tests")
        out.append(f"Change: since {res['base']} ({res['merge_base'][:12]}), lines "
                   f"{_spans(res['changed_lines'])} of this file"
                   + (f"; {_n(len(touched), 'test')} it touched" if touched is not None else ""))
    for note in res.get("notes", []):
        out.append(f"Note: {note}")
    if "na" in res:
        out += ["", f"N/A: {res['na']}"]
        return "\n".join(out)
    control = res.get("control")
    if control:
        out.append(_control_line(control))
    for c in res.get("controls", []):
        ran = ("the tests run it" if c["outcome"] == "killed" else
               f"{'no test fails when it throws' if c['outcome'] == 'survived' else 'whether the tests run it is unknown'}: its mutants are not a kill")
        out.append(f"Control of {c['function']}: {c['outcome']} ({_one_line(c['why'], 80)}); {ran}.")
    return "\n".join(out + ["", *_outcomes([res], res)])


FULL = 15  # statements whose survivors the report prints in full; each other statement gets one line


CRASH_TEXT = {
    "mutant": "each time with the mutant and never without it, so look at what it breaks",
    "unmutated": "and the tests crash without the mutant too, so it says nothing about the mutant",
    "unsteady": "once, and a second run with the mutant finished, so it says nothing certain about the mutant",
    "unchecked": "and srcly could not run it again to find the cause (the disk is almost full)",
    "unclear": "and the tests fail some other way without the mutant, so it says nothing certain about the mutant",
}


def _outcomes(fns: list[dict], res: dict) -> list[str]:
    """
    What the mutants of a run did, for the reader who has to act on it: the counts, then each statement with a survivor,
    leads first. A killed mutant srcly made is only counted; one the caller wrote is what the run was for, so it has a
    line. The receipt holds every row.
    """
    c, broken = res["counts"], _broken(res)
    rows = [(f, r) for f in fns for r in f.get("rows", []) if r["kind"] != "control"]
    none = "confirmation" in res and all(r.get("coverage") == "none" for _, r in rows if r["outcome"] == "survived")
    marks = ["no test reaches them"] * none + ["not finished"] * bool(broken)
    marked = f" ({'; '.join(marks)})" if c["survived"] and marks else ""
    out = [*resume.line(res), *holdout.lines(res),
           f"{_n(sum(c.values()), 'mutant')}: {c['killed']} killed, {c['survived']} survived{marked}, {c['timeout']} timed out, "
           + (f"{c['crashed']} crashed, " if c.get("crashed") else "") + f"{c['not-a-kill']} not a kill"
           + (f", {c['not-run']} not run" if c.get("not-run") else "") + confirm.count(c) + ".",
           *confirm.lines(res), *progress.lines(res, fns), *against.lines(res, _edit), *weakest.lines(res)]
    asked = [(f, r) for f, r in rows if r["outcome"] == "killed" and (r["source"] != "srcly" or res.get("replay"))]
    if asked:
        out += ["", "Killed (the tests that failed):"]
        for f, r in asked:
            failed = r.get("failed") or []
            why = (f": {', '.join(failed[:3])}" + (f" and {len(failed) - 3} more" if len(failed) > 3 else "") if failed
                   else f" ({_one_line(r['why'], 80)})")
            if r.get("strength") == "weak":
                why += f" (weak kill: {_weak(r)})"
            elif r.get("claimed"):
                why += " (claimed: a test the change touched checked it)"
            out.append(_lead(f["file"], r) + why + probe.after(r))
    if other := [(f, r) for f, r in rows if r["outcome"] != "killed" and probe.edited(r) and "probe" in r]:
        out += ["", "Your other edits (no failing test caught them, and they are no survivors):"]
        out += [f"{_lead(f['file'], r)} ({_one_line(r['why'], 100)}){probe.after(r)}" for f, r in other]
    out += probe.lines(res)
    sunk = [(f, r) for f, r in rows if r["outcome"] in ("survived", confirm.UNCONFIRMED) and judgments.sunk(r)]  # harmless or noise
    for outcome, noun, title in (
        ("survived", "survivor", "Survivors in {n}: leads, not bugs. A survivor can be equivalent (no caller tells it apart) or move "
                                 "only an exact threshold."),
        (confirm.UNCONFIRMED, "unconfirmed mutant", confirm.TITLE),
    ):
        here = [(f, r) for f, r in rows if r["outcome"] == outcome and not judgments.sunk(r)]
        low = sum(1 for _, r in here if not r.get("lead", True))
        if lines := _by_statement(here, noun):
            out += ["", title.format(n=_n(lines.pop(0), "statement"))
                    + (f" {low} low signal (a log, a message, a fallback), listed last." if low else "")]
            if broken:
                out.append(f"Not finished: no {noun} met {_some(broken, 3)}, left out because {'it fails' if len(broken) == 1 else 'they fail'} "
                           f"with nothing changed. Repair {'it' if len(broken) == 1 else 'them'} and run again before you write a test.")
            out += lines
    out += judgments.lines(res, [(r, f"  {f['file']}:{r['line']} {_edit(r)} ({'; '.join([*judgments.mark(r), *probe.mark(r)])})") for f, r in sunk])
    crashes: dict[tuple, list[tuple]] = {}
    for f, r in rows:
        if r["outcome"] == "crashed":
            crash = r.get("crash") or {"cause": "unclear", "signal": None, "exit": None, "output": []}
            crashes.setdefault((crash["cause"], crash["signal"] or f"exit {crash['exit']}"), []).append((f, r, crash))
    for (cause, how), hits in crashes.items():
        out += ["", f"{len(hits)} crashed ({how}), {CRASH_TEXT[cause]}: "
                    f"{_some([f'{f["file"]}:{r["line"]} [{r["id"]}]' for f, r, _ in hits], FULL)}"]
        _, r, crash = hits[0]
        out.append(f"  {'the first' if len(hits) > 1 else 'it'} died in {crash.get('test') or 'no test srcly can name'}; its last output:")
        out += [f"  | {_one_line(line, 160)}" for line in crash["output"]] or ["  | (none)"]
    weak = [(f, r) for f, r in rows if r.get("strength") == "weak" and (f, r) not in asked]
    for title, hits, why in (
        ("weak kill", [(f, r) for f, r in weak if not r.get("evidence_left")], _weak),
        ("weak kill so far", [(f, r) for f, r in weak if r.get("evidence_left")], _weak),
        ("timed out", [(f, r) for f, r in rows if r["outcome"] == "timeout"], lambda r: ""),
        ("not a kill", [(f, r) for f, r in rows if r["outcome"] == "not-a-kill"], lambda r: _one_line(r["why"], 100)),
        ("not run", [(f, r) for f, r in rows if r["outcome"] == "not-run" and r["why"] != (res.get("unfinished") or {}).get("why")],
         lambda r: _one_line(r["why"], 140)),
        ("in need of a cold run", [(f, r) for f, r in rows if r["outcome"] == confirm.NEEDS_COLD], lambda r: _one_line(r["why"], 140)),
    ):
        by: dict[str, list[str]] = {}
        for f, r in hits:
            by.setdefault(why(r), []).append(f"{f['file']}:{r['line']} [{r['id']}]")
        for reason, at in by.items():
            said = {"weak kill": f"no test that runs the line checked the result ({reason})",
                    "weak kill so far": f"the tests srcly looked at did not check the result ({reason}), and it did not look "
                                        "at every test that runs the line (evidence_left in the receipt)",
                    "timed out": "detected, listed apart"}.get(title, reason)
            out += ["", f"{len(at)} {title.replace('kill', 'kills') if title.startswith('weak') and len(at) != 1 else title}, {said}: {_some(at, FULL)}"]
    if "run" in res and not res.get("unfinished"):
        out += ["", f"This run is {res['run']['id']}. After new tests, srcly mutate --against {res['run']['id']} says what they catch."
                    + (" Confirm first: a mutant without a verdict is not compared." if "confirmation" in res else "")]
    return out


def _by_statement(rows: list[tuple[dict, dict]], noun: str) -> list:
    """(function, row) pairs grouped by statement, leads first: how many statements, then the report's lines."""
    groups = {k: [r for _, r in hits] for k, hits in confirm.by_statement(rows).items()}
    out: list = [len(groups)] if groups else []
    for i, ((file, line), hits) in enumerate(groups.items()):
        fn = hits[0].get("function")
        where = f"{file}:{line}" + (f" in {re.sub(r'@[0-9]+$', '', fn)}" if fn else "")
        if i == FULL:
            out.append(f"{_n(len(groups) - FULL, 'more statement')}, one line each (--format json or --receipt has every mutant):")
        if i >= FULL:
            out.append(f"{where}: {_n(len(hits), noun)}, first {hits[0]['kind']} [{hits[0]['id']}]")
            continue
        out.append(where)
        for r in hits:
            marks = [f"line {r['line']}"] if r["line"] != line else []
            if r.get("coverage") == "none":
                marks.append("no test runs it")
            if r.get("tags"):
                marks.append(f"low signal: {', '.join(r['tags'])}")
            marks += judgments.mark(r) + probe.mark(r)
            out.append(f"  {_edit(r)}" + (f" ({'; '.join(marks)})" if marks else ""))
    return out


def _weak(r: dict) -> str:
    return ", ".join(sorted({e["kind"] for e in r["evidence"] if not e.get("after_failure")}))


def _edit(r: dict) -> str:
    name = f" {r['name']}" if r.get("name") else ""
    return f'{r["kind"]}{name} "{_one_line(r["old"])}" → "{_one_line(r["new"])}" [{r["id"]}]'
