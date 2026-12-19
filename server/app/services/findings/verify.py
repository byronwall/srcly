"""
``srcly fix --verify``: keep only the fixes that add no error to the repo's own checks.

The fixes are applied in one scratch copy of the Git checkout (``mutate.command.copy_checkout``), never in the
checkout. In the copy each ``node_modules`` is a real folder of links: a package links to the checkout's
install, a workspace package links to the copy's own folder (so a dependent reads the edited build), and the
tool caches (``.cache``, ``.vite``) start empty in the copy, so a build cannot write back into the checkout.

Which scripts run comes from the package model: the type-check script of each package a fix touches and of
each workspace package that depends on one; the build of a touched package that publishes declarations, and of
any package another checked package depends on. The scripts first run on the unchanged copy (the baseline),
so an error the repo already has is not blamed on a fix. A round applies a set of fixes and runs the scripts in
dependency order; it fails at the first script whose errors are not all in its baseline.

A fix that deletes a file also runs its package's build. When all fixes fail, the fixes are split by file, then a bad file's fixes one by one, each half tried with the
fixes already proven good (``_bad``). The fixes left are checked once more together. A fix whose package has
no type-check script is not tried: it is named unverified.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from app.services import packages as pkgs
from app.services.findings.model import Finding
from app.services.mutate import command as sandbox
from app.services.mutate import lifecycle
from app.services.mutate.runners import NO_INSTALL

TYPE_CHECKS = ("check-types", "typecheck", "type-check")
NODE_KEEP = {".bin", ".pnpm"}
"""Dot entries of a ``node_modules`` that the copy links; others (``.cache``, ``.vite``) are tool caches."""
MIN_TIMEOUT = 120.0
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# `file(12,3): error TS1234: msg` (tsc, tsgo) and `file:12:3 - error TS1234: msg` (--pretty).
_TS = re.compile(r"^(?P<file>[^\s(:][^(:]*?)(?:\(\d+,\d+\)|:\d+:\d+)\s*[:-]\s*error\s+(?P<code>TS\d+):\s*(?P<msg>.*)$")
_ERROR = re.compile(r"\berror\b|\[ERROR\]|✘", re.I)


@dataclass
class Script:
    pkg: pkgs.Package
    name: str
    command: str

    @property
    def label(self) -> str:
        return f"{self.pkg.path} {self.name}"


@dataclass
class Run:
    code: int
    errors: Counter
    tail: str
    secs: float

    @property
    def checked(self) -> bool:
        """It ran a type check: it passed, or it failed with type errors (not a missing tool or a crash)."""
        return self.code == 0 or any(" error TS" in k for k in self.errors)


@dataclass
class Outcome:
    kept: list[Finding] = field(default_factory=list)
    """The fixes that passed: what ``--write`` applies."""
    original: dict[str, bytes] = field(default_factory=dict)
    """The bytes each tried file had when verification started (deleted files too)."""
    verified: int = 0
    dropped: list[tuple[Finding, str]] = field(default_factory=list)
    unverified: dict[str, list[Finding]] = field(default_factory=dict)
    """Why → the fixes no script checked."""
    scripts: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    rounds: int = 0
    secs: float = 0.0


def git_top(root: Path) -> Optional[Path]:
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return Path(out.stdout.strip()).resolve()


def _status(top: Path) -> str:
    return subprocess.run(["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"], cwd=top,
                          capture_output=True, text=True).stdout


# -- the copy -----------------------------------------------------------------


def relink(copy: Path, top: Path, linked: list[Path]) -> None:
    """
    Make each ``node_modules`` link ``copy_checkout`` made a real folder of links: a workspace package (a link
    that resolves into the checkout, outside any ``node_modules``) to the copy's folder, every other package to
    the checkout's, and no tool cache.
    """
    for src in linked:
        if src.name != "node_modules":
            continue
        out = copy / src.relative_to(top)
        if not out.is_symlink():
            continue
        out.unlink()
        _link_folder(src, out, copy, top, scoped=False)


def _link_folder(src: Path, out: Path, copy: Path, top: Path, scoped: bool) -> None:
    out.mkdir()
    for e in os.scandir(src):
        if not scoped and e.name.startswith(".") and e.name not in NODE_KEEP:
            continue
        if not scoped and e.name.startswith("@") and e.is_dir(follow_symlinks=False):
            _link_folder(Path(e.path), out / e.name, copy, top, scoped=True)
            continue
        target = Path(e.path)
        if e.is_symlink():
            real = target.resolve()
            if real.is_relative_to(top) and "node_modules" not in real.relative_to(top).parts:
                target = copy / real.relative_to(top)
        os.symlink(target, out / e.name)


def copy_ignored(copy: Path, top: Path, folders: set[str]) -> None:
    """
    Clone the ignored folders under ``folders`` into the copy (generated code such as ``styled-system`` or a
    Prisma client, and builds), except dependency folders: without them a check fails where the checkout's passes.
    """
    listed = subprocess.run(["git", "ls-files", "-z", "-oi", "--exclude-standard", "--directory", "--", *sorted(folders)],
                            cwd=top, capture_output=True).stdout.decode("utf-8", "replace")
    for rel in sorted({x.rstrip("/") for x in listed.split("\0") if x.endswith("/")}):
        src, dst = top / rel, copy / rel
        if set(Path(rel).parts) & sandbox.LINKED or src.is_symlink() or not src.is_dir():
            continue
        if dst.exists() or dst.is_symlink():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        # A copy-on-write clone where the file system has one (APFS, Btrfs); a plain copy otherwise.
        flags = ["-cR"] if sys.platform == "darwin" else ["-R", "--reflink=auto"]
        if subprocess.run(["cp", *flags, str(src), str(dst)], capture_output=True).returncode != 0:
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst, symlinks=True)


# -- scripts ------------------------------------------------------------------


def _deps(copy: Path, pkg: pkgs.Package, names: dict[str, pkgs.Package]) -> set[str]:
    """The workspace packages ``pkg`` depends on, by folder."""
    try:
        manifest = json.loads((copy / pkg.path / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    out: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        for name in manifest.get(key) or {}:
            if name in names and names[name].path != pkg.path:
                out.add(names[name].path)
    return out


def _publishes_types(pkg: pkgs.Package) -> bool:
    return any(e.key == "types" or e.target.endswith((".d.ts", ".d.mts", ".d.cts")) for e in pkg.entries)


def type_check(pkg: pkgs.Package) -> Optional[str]:
    return next((name for name in TYPE_CHECKS if name in pkg.checks), None)


def plan_scripts(copy: Path, packages: list[pkgs.Package], touched: set[str], deleting: set[str] = frozenset()
                 ) -> tuple[list[Script], list[Script], list[str]]:
    """
    The scripts each round runs, the builds the setup runs once, and notes on what is not checked. A package in
    ``deleting`` loses a file: its build runs too, since a bundler loads files no type checker reads (``?raw``
    imports, SSR and HTML entries).
    """
    node = {p.path: p for p in packages if p.kind == "node" and not p.problem}
    names = pkgs.by_name(list(node.values()))
    deps = {path: _deps(copy, p, names) for path, p in node.items()}
    users: dict[str, set[str]] = {path: set() for path in node}
    for path, ds in deps.items():
        for d in ds:
            users[d].add(path)
    checked = set(touched)
    todo = list(touched)
    while todo:  # every package that depends on a touched one, at any depth
        for u in users.get(todo.pop(), ()):
            if u not in checked:
                checked.add(u)
                todo.append(u)
    upstream: set[str] = set()
    todo = [d for c in checked for d in deps.get(c, ())]
    while todo:
        d = todo.pop()
        if d not in checked and d not in upstream:
            upstream.add(d)
            todo += deps.get(d, ())

    order: list[str] = []
    seen: set[str] = set()

    def visit(path: str) -> None:  # dependencies first
        if path in seen:
            return
        seen.add(path)
        for d in sorted(deps.get(path, ())):
            visit(d)
        order.append(path)

    for path in sorted(checked | upstream):
        visit(path)
    rounds: list[Script] = []
    setup: list[Script] = []
    notes: list[str] = []
    for path in order:
        p = node.get(path)
        if p is None:
            continue
        needed = bool(users.get(path, set()) & (checked | upstream))
        if path in upstream:
            if needed and "build" in p.checks:
                setup.append(Script(p, "build", p.checks["build"]))
            continue
        tc = type_check(p)
        if tc:
            rounds.append(Script(p, tc, p.checks[tc]))
        elif path not in touched:
            notes.append(f"{path} depends on a changed package and has no {', '.join(TYPE_CHECKS)} script: not checked")
        if "build" in p.checks and (needed or (path in touched and (_publishes_types(p) or path in deleting))):
            rounds.append(Script(p, "build", p.checks["build"]))
    return rounds, setup, notes


def errors(output: str, copy: Path) -> Counter:
    """Each error line, with the copy's path and line numbers taken out, so two runs compare."""
    text = _ANSI.sub("", output)
    # Longest first: `/private/var/…` before the `/var/…` it contains.
    for root in sorted({str(copy), str(copy.resolve()), str(copy.resolve()).replace("/private/", "/", 1)}, key=len, reverse=True):
        text = text.replace(root, "<repo>")
    out: Counter = Counter()
    for raw in text.splitlines():
        line = raw.strip()
        m = _TS.match(line)
        if m:
            out[f"{m['file']}: error {m['code']}: {m['msg']}"] += 1
        elif _ERROR.search(line):
            out[re.sub(r"\d+", "N", line)] += 1
    return out


def run_script(script: Script, copy: Path, timeout: float) -> Run:
    folder = copy / script.pkg.path
    bins = [str(d / "node_modules" / ".bin") for d in [folder, *folder.parents] if d.is_relative_to(copy)]
    env = {**os.environ, **NO_INSTALL, "CI": "1", "NO_COLOR": "1", "FORCE_COLOR": "0",
           "PATH": os.pathsep.join([*bins, os.environ.get("PATH", "")])}
    t0 = time.perf_counter()
    proc = subprocess.Popen(["sh", "-c", script.command], cwd=folder, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=timeout)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        _kill(proc)
        out, code = b"", -1
    finally:
        _kill(proc)
    text = out.decode("utf-8", "replace")
    found = errors(text, copy)
    if code == -1:
        found[f"timed out after {timeout:.0f} s"] += 1
    tail = "\n".join(text.strip().splitlines()[-3:])
    return Run(code, found, tail, time.perf_counter() - t0)


def _kill(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait()


# -- the search ---------------------------------------------------------------


class _Copy:
    """The copy's files a fix touches, written to match a set of fixes."""

    def __init__(self, copy: Path, top: Path, every: list[Finding], planner: Callable) -> None:
        self.copy, self.top, self.planner = copy, top, planner
        full = planner(every)
        self.original: dict[str, bytes] = dict(full.original)  # deleted files too
        for path, data in self.original.items():
            if self.at(path).read_bytes() != data:
                raise SystemExit(f"srcly fix: {self.rel(path)} changed while srcly verified the fixes; srcly wrote nothing. "
                                 "Run it again.")
        self.now: dict[str, Optional[bytes]] = dict(self.original)
        self.clock = sandbox.Clock()

    def rel(self, path: str) -> str:
        return Path(path).relative_to(self.top).as_posix()

    def at(self, path: str) -> Path:
        return self.copy / self.rel(path)

    def apply(self, fixes: list[Finding]) -> None:
        sub = self.planner(fixes)
        for path, data in self.original.items():
            want: Optional[bytes] = None if path in sub.deleted else sub.changed.get(path, data)
            if self.now[path] == want:
                continue
            if want is None:
                self.at(path).unlink()
            else:
                self.clock.write(self.at(path), want)
            self.now[path] = want


class _Search:
    def __init__(self, copy: _Copy, scripts: list[Script], baseline: dict[str, Run], timeout: dict[str, float]) -> None:
        self.copy, self.scripts, self.baseline, self.timeout = copy, scripts, baseline, timeout
        self.rounds = 0
        self.seen: dict[frozenset[int], Optional[str]] = {}

    def check(self, fixes: list[Finding]) -> Optional[str]:
        """None when ``fixes`` add no error; else the first script's new errors."""
        key = frozenset(id(f) for f in fixes)
        if key not in self.seen:
            self.seen[key] = self._check(fixes)
        return self.seen[key]

    def _check(self, fixes: list[Finding]) -> Optional[str]:
        self.copy.apply(fixes)
        self.rounds += 1
        print(f"srcly fix --verify: round {self.rounds}, {len(fixes)} fixes", file=sys.stderr, flush=True)
        for s in self.scripts:
            base = self.baseline[s.label]
            got = run_script(s, self.copy.copy, self.timeout[s.label])
            new = got.errors - base.errors
            if not new and got.code != 0 and base.code == 0:
                new = Counter({f"exit {got.code}: {' '.join(got.tail.split())[-200:]}": 1})
            if new:
                first = next(iter(new))
                more = sum(new.values()) - 1
                return f"{s.label}: {first}" + (f" (and {more} more)" if more else "")
        return None

    def bad(self, units: list[list[Finding]], good: list[Finding], why: Optional[str] = None) -> list[tuple[list[Finding], str]]:
        """The units that add errors when applied with ``good``; ``why`` when this set is known to fail."""
        if why is None:
            why = self.check(good + [f for u in units for f in u])
            if why is None:
                return []
        if len(units) == 1:
            return [(units[0], why)]
        half = len(units) // 2
        left = self.bad(units[:half], good)
        lost = {id(f) for u, _ in left for f in u}
        good = good + [f for u in units[:half] for f in u if id(f) not in lost]
        return left + self.bad(units[half:], good)


def run(root: Path, applied: list[Finding], planner: Callable) -> Outcome:
    """Verify ``applied`` (the fixes of one plan) in a scratch copy; ``planner`` turns fixes into a ``FixPlan``."""
    t0 = time.perf_counter()
    out = Outcome()
    top = git_top(root)
    if top is None:
        out.unverified["not a Git checkout (srcly copies the files Git lists)"] = list(applied)
        return out
    packages = pkgs.find_packages(top, top)
    try_: list[Finding] = []
    touched: set[str] = set()
    deleting: set[str] = set()
    for f in applied:
        p = pkgs.owner(packages, Path(f.path), top)
        if p is None or p.problem:
            why = "no package.json holds it"
        elif not p.is_installed:
            why = f"{p.path} has no installed dependencies"
        elif type_check(p) is None:
            why = f"{p.path} has no {', '.join(TYPE_CHECKS)} script"
        else:
            try_.append(f)
            touched.add(p.path)
            if f.fix and f.fix.get("delete"):
                deleting.add(p.path)
            continue
        out.unverified.setdefault(why, []).append(f)
    if not try_:
        out.secs = time.perf_counter() - t0
        return out

    scratch = Path(tempfile.mkdtemp(prefix="srcly-fix-")).resolve()
    guard = sandbox.Integrity()
    before = _status(top)
    try:
        with lifecycle.terminate_as_exit():
            copy = scratch / "repo"
            linked = sandbox.copy_checkout(top, copy)
            guard.watch(top, linked)
            relink(copy, top, linked)
            scripts, setup, out.notes = plan_scripts(copy, packages, touched, deleting)
            copy_ignored(copy, top, {s.pkg.path for s in scripts + setup})
            out.scripts = [s.label for s in scripts]
            for s in setup:
                r = run_script(s, copy, 1800)
                if r.code != 0:
                    out.notes.append(f"{s.label} (a dependency, built once) failed: {' '.join(r.tail.split())[-200:]}")
            baseline = {s.label: run_script(s, copy, 1800) for s in scripts}
            for s in list(scripts):
                b = baseline[s.label]
                # A type check that reports type errors still checks every file. A build that fails stops at
                # its first failing step, so the steps after it (a bundler) run in no round.
                if b.code == 0 or (s.name in TYPE_CHECKS and b.checked):
                    if b.code != 0:
                        out.notes.append(f"{s.label} fails before any fix ({sum(b.errors.values())} errors); "
                                         "only errors it did not have count")
                    continue
                # It did not run its check, so it cannot tell a good fix from a bad one.
                scripts.remove(s)
                out.scripts.remove(s.label)
                said = next(iter(b.errors), "") or " ".join(b.tail.split())[-200:]
                why = (f"{s.label} fails on the unchanged copy without a type error ({said})" if s.name in TYPE_CHECKS
                       else f"{s.label} fails on the unchanged copy, so it checks nothing ({said})")
                if s.pkg.path in touched:
                    # The fixes that needed it: all of the package's for its type check or a declaration build,
                    # its deletions for any other build.
                    every = s.name in TYPE_CHECKS or _publishes_types(s.pkg)
                    lost = [f for f in try_ if _owner_path(packages, f, top) == s.pkg.path
                            and (every or (f.fix or {}).get("delete"))]
                    try_ = [f for f in try_ if f not in lost]
                    out.unverified.setdefault(why, []).extend(lost)
                else:
                    out.notes.append(f"not checked: {why}")
            if not try_:
                return out
            timeout = {k: max(MIN_TIMEOUT, 5 * b.secs) for k, b in baseline.items()}
            files = _Copy(copy, top, try_, planner)
            out.original = files.original
            search = _Search(files, scripts, baseline, timeout)
            by_file: dict[str, list[Finding]] = {}
            for f in try_:
                by_file.setdefault(f.path, []).append(f)
            bad_files = search.bad(list(by_file.values()), [])
            lost = {id(f) for u, _ in bad_files for f in u}
            good = [f for f in try_ if id(f) not in lost]
            for unit, why in bad_files:
                if len(unit) == 1:
                    out.dropped.append((unit[0], why))
                    continue
                # Try the file's fixes one by one; the file as a whole is known to fail with `good`.
                found = search.bad([[f] for f in unit], good, why)
                gone = {id(u[0]) for u, _ in found}
                out.dropped += [(u[0], w) for u, w in found]
                good += [f for f in unit if id(f) not in gone]
            if bad_files:
                last = search.check(good)
                if last is not None:
                    out.dropped += [(f, f"the fixes left still fail together: {last}") for f in good]
                    good = []
            out.kept = good
            out.verified = len(good)
            out.rounds = search.rounds
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        changed = _guard_changes(guard)
        after = _status(top)
        if changed or after != before:
            what = (f"{len(changed)} links or files in its dependency folders ({', '.join(changed[:5])})" if changed
                    else "its git status")
            raise SystemExit(
                f"srcly fix: a check script changed the checkout's {what} while srcly verified in a copy; srcly wrote "
                "no fix. Look at `git status`." + (f" {guard.repair(changed)}" if changed else ""))
    out.secs = time.perf_counter() - t0
    return out


def _owner_path(packages: list[pkgs.Package], f: Finding, top: Path) -> Optional[str]:
    p = pkgs.owner(packages, Path(f.path), top)
    return p.path if p else None


def _guard_changes(guard: sandbox.Integrity) -> list[str]:
    if guard.top is None:
        return []  # never watched, or it stopped before the copy ran anything
    after = guard.read_links()
    return sorted(k for k in guard.before.keys() | after.keys() if guard.before.get(k) != after.get(k))
