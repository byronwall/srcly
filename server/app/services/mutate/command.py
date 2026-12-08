"""
``srcly mutate``: the copy, the run loop and the report.

The checkout is never written. One scratch copy per run holds the Git files (tracked and untracked,
not ignored), with each ``node_modules``, ``.venv`` and ``venv`` linked back to the checkout. The test
command must not install through those links (``runners.NO_INSTALL``); ``Integrity`` stops the run
loudly if their links, their top files or ``git status`` change anyway. Each
mutant is written into the copy's file, run, and the file is restored. Before each mutant the copy's
file must equal the checkout's, or the run stops. SIGINT and SIGTERM restore the file, kill the test
processes and remove the copy.

The run is N/A, with the reason, never "0 survivors", when no test is listed, when the tests fail
before any mutant, or when the control survives (the tests do not run the function).
"""

from __future__ import annotations

import hashlib
import json
import re
import os
import shutil
import signal
import subprocess
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from app.services.mutate import mutants as gen
from app.services.mutate import runners

LINKED = {"node_modules", ".venv", "venv"}
BASELINE_LIMIT = 600.0  # seconds for the unmutated run
MIN_LIMIT = 5.0
NA_EXIT = 3


@dataclass
class Row:
    kind: str
    line: int
    old: str
    new: str
    outcome: str
    why: str
    secs: float


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def git_top(cwd: Path) -> Path:
    try:
        return Path(_git(cwd, "rev-parse", "--show-toplevel").strip()).resolve()
    except (subprocess.CalledProcessError, FileNotFoundError):
        raise SystemExit("srcly mutate: run it inside a Git checkout (it copies the files Git lists)")


def parse_at(at: str, cwd: Path) -> tuple[Path, str]:
    """``file::symbol`` or ``file:symbol``, the file relative to the current folder."""
    file, sep, symbol = at.partition("::")
    if not sep:
        file, sep, symbol = at.rpartition(":")
    if not sep or not file or not symbol:
        raise SystemExit(f"srcly mutate: --at {at}: give <file>:<symbol>, such as src/query.ts:compareKeys")
    path = (cwd / file).resolve()
    if not path.is_file():
        raise SystemExit(f"srcly mutate: --at {at}: {file} is not a file")
    return path, symbol


def listed_tests(top: Path, rel_top: str, cwd: Path) -> list[str]:
    """Test files that import or mock the file: the list ``srcly refs`` and ``explain --at`` give."""
    from app.services import affected

    return sorted(os.path.relpath(top / t, cwd) for t in affected.importers(top, [rel_top]))


def copy_checkout(top: Path, dest: Path) -> list[Path]:
    """Copy the Git files of ``top`` into ``dest``; return the checkout's dependency folders it linked."""
    def lines(*args: str) -> list[str]:
        return [x for x in _git(top, *args).split("\0") if x]

    made: set[Path] = set()
    linked: list[Path] = []

    def parent(p: Path) -> None:
        if p.parent not in made:
            p.parent.mkdir(parents=True, exist_ok=True)
            made.add(p.parent)

    for rel in lines("ls-files", "-z", "-co", "--exclude-standard"):
        src, out = top / rel, dest / rel
        if src.is_symlink():
            parent(out)
            os.symlink(os.readlink(src), out)
        elif src.is_file():
            parent(out)
            shutil.copy(src, out)
        elif src.is_dir():  # a submodule
            parent(out)
            os.symlink(src, out)
    for rel in lines("ls-files", "-z", "-oi", "--exclude-standard", "--directory"):
        src, out = top / rel.rstrip("/"), dest / rel.rstrip("/")
        if src.name in LINKED and src.is_dir():
            # A dependency folder (or a link to one): link it, never copy it.
            if not out.exists():
                parent(out)
                os.symlink(src, out)
                linked.append(src)
        elif rel.endswith("/"):
            continue
        elif src.is_file() and not src.is_symlink() and src.stat().st_size < 1_000_000:
            # Small ignored files a test may read, such as `.env.test`.
            parent(out)
            shutil.copy(src, out)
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
        return state

    def read_status(self) -> dict[str, str]:
        try:
            out = subprocess.run(["git", "status", "--porcelain", "-z"], cwd=self.top, capture_output=True, text=True,
                                 check=True).stdout
        except (subprocess.CalledProcessError, OSError):
            return {}
        status: dict[str, str] = {}
        for entry in out.split("\0"):
            if len(entry) < 4:
                continue  # empty, or the source path of a rename
            rel = entry[3:]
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
        parts = []
        if temp:
            parts.append(f"left {len(temp)} links in the checkout pointing into srcly's removed copy: {_some(temp)}")
        other = [k for k in changed if k not in temp]
        if other:
            parts.append(f"changed {len(other)} {'other ' if temp else ''}links or files in the checkout's dependency "
                         f"folders, which the copy links to: {_some(other)}")
        if edited:
            parts.append(f"changed the checkout's git status ({len(edited)} files: {_some(edited)}); if you or another "
                         "tool edited them during the run, ignore this part, else check them with git diff")
        repair = self.repair(sorted(set(changed) | set(temp)))
        self.top = None  # say it once
        raise SystemExit(
            "srcly mutate: the test command " + "; it ".join(parts) + ". srcly stopped. "
            + (f"The checkout's installs may now point into srcly's removed copy. {repair} " if repair else "")
            + "Report the command at https://github.com/byronwall/srcly/issues.")


def _some(items: list[str], n: int = 5) -> str:
    return ", ".join(items[:n]) + (f" and {len(items) - n} more" if len(items) > n else "")


class Clock:
    """Each write gets a later mtime, so no cache keyed on (mtime, size) can mistake a mutant for another."""

    def __init__(self) -> None:
        self.last = 0

    def write(self, path: Path, data: bytes) -> None:
        path.write_bytes(data)
        self.last = max(time.time_ns(), self.last + 1_000_000_000)
        os.utime(path, ns=(self.last, self.last))


@contextmanager
def _terminate_as_exit():
    """SIGTERM unwinds like Ctrl+C, so ``finally`` restores the file and kills the tests."""
    def handler(signum, frame):
        raise SystemExit(128 + signum)

    old = signal.signal(signal.SIGTERM, handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, old)


def _one_line(text: str, n: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def run(at: str, cmd: list[str], *, tests: list[str] | None = None, cold: bool = False, timeout: float | None = None,
        limit: int | None = None, fmt: str = "md", list_only: bool = False) -> int:
    cwd = Path.cwd().resolve()
    path, symbol = parse_at(at, cwd)
    top = git_top(cwd)
    if not path.is_relative_to(top) or not cwd.is_relative_to(top):
        raise SystemExit(f"srcly mutate: run it inside the checkout that holds {path}")
    rel_top = path.relative_to(top).as_posix()
    shown = os.path.relpath(path, cwd)
    plan = gen.plan(path, symbol, shown)
    ms = plan.mutants
    if limit is not None:
        ms = [m for m in ms if m.kind == "control"] + [m for m in ms if m.kind != "control"][:limit]
    result: dict = {
        "file": shown, "symbol": symbol, "lines": list(plan.lines), "decision_points": plan.decision_points,
        "nested_functions": plan.nested_functions, "skipped_markers": plan.skipped, "mutants": len(plan.mutants) - 1,
    }
    if list_only:
        result["planned"] = [asdict(m) | {"start": None, "end": None} for m in ms]
        for p in result["planned"]:
            del p["start"], p["end"]
        print(json.dumps(result, indent=1) if fmt == "json" else _format_plan(result))
        return 0
    if not cmd:
        raise SystemExit("srcly mutate: give the test command after --, such as -- pnpm vitest run")
    given = cmd
    if runners.script_folder(cmd, cwd):
        raise SystemExit(f"srcly mutate: {' '.join(cmd)} runs a package script from the folder that holds its package.json, "
                         "not from here; run srcly mutate from that folder")
    cmd = runners.expand_script(cmd, cwd)
    script = f" (the package script runs: {' '.join(cmd)})" if cmd != given else ""
    # srcly owns the test list: one place picks the tests, and the report names them. So srcly runs only
    # runners whose words it reads, and refuses a command that picks tests itself.
    if runners.runner_of(cmd) is None:
        raise SystemExit(
            f"srcly mutate: srcly runs Vitest, pytest or node --test, so that it knows which tests run; it cannot read "
            f"{' '.join(given)}{script}. Name the runner after --, such as -- pnpm vitest run, -- uv run pytest or "
            "-- node --test. Another runner needs support in srcly first (docs/mutation.md).")
    picked = runners.picks_tests(cmd)
    if picked:
        raise SystemExit(
            f"srcly mutate: the command picks tests itself ({' '.join(picked)}){script}; srcly picks them. Name the tests "
            "with --tests <test file> ..., or leave them out for the files srcly refs lists. The command after -- names "
            "the runner and its options only; write a flag's value as --flag=value.")
    if tests:
        test_list, tests_from = [os.path.relpath((cwd / t).resolve(), cwd) for t in tests], "--tests"
        missing = [t for t in test_list if not (cwd / t).exists()]
        if missing:
            raise SystemExit(f"srcly mutate: --tests: {', '.join(missing)} not found")
    else:
        test_list, tests_from = listed_tests(top, rel_top, cwd), "refs"
    result.update(tests=test_list, tests_from=tests_from, command=given)
    if cmd != given:
        result["ran_as"] = cmd

    if len(ms) <= 1:
        nested = plan.nested_functions
        where = f"; its branches are in {nested} nested function{'s' if nested != 1 else ''}, mutate one by name" if nested else ""
        return _finish(result, fmt, na=f"{symbol} has 0 decision points of its own{where}")
    if not test_list:
        return _finish(result, fmt, na=f"no test file imports {shown} (the list `srcly refs` gives); pass --tests <test file> ...")

    # The real path: a runner that keys modules by real path (Vite) must see the file srcly writes.
    scratch = Path(tempfile.mkdtemp(prefix="srcly-mutate-")).resolve()
    held, guard = _Held(), Integrity()
    try:
        with _terminate_as_exit():
            return _run_in_copy(top, cwd, path, rel_top, scratch, plan, ms, cmd, test_list, cold, timeout, result, fmt,
                                held.set, guard)
    finally:
        held.set(None)
        shutil.rmtree(scratch, ignore_errors=True)
        guard.check()  # after the processes are gone; replaces the result or error with the damage report


class _Held:
    """The runner in use, closed (its process group killed) when replaced or when the run ends."""

    runner = None

    def set(self, runner) -> None:
        if self.runner is not None and self.runner is not runner:
            self.runner.close()
        self.runner = runner


def _run_in_copy(top, cwd, path, rel_top, scratch, plan, ms, cmd, test_list, cold, timeout, result, fmt, set_runner,
                 guard) -> int:
    t0 = time.perf_counter()
    copy = scratch / "repo"
    guard.watch(top, copy_checkout(top, copy))
    target = copy / rel_top
    # The mutants' offsets point into the bytes srcly planned from; both files must still hold them.
    orig = plan.src
    if path.read_bytes() != orig:
        raise SystemExit(f"srcly mutate: {rel_top} changed while srcly copied the checkout; run it again")
    if target.is_symlink() or not target.resolve().is_relative_to(copy.resolve()) or target.read_bytes() != orig:
        raise SystemExit(f"srcly mutate: the copy of {rel_top} is not a plain copy of the checkout's file")
    ccwd = copy / cwd.relative_to(top)
    result["copy_s"] = round(time.perf_counter() - t0, 2)
    clock = Clock()
    notes: list[str] = []

    def cold_runner():
        return runners.Cold(ccwd, cmd, test_list, scratch)

    t0 = time.perf_counter()
    runner = None
    kind = runners.kind_of(cmd)
    flags = runners.vitest_flags(cmd) if kind == "vitest" else []
    if flags and not cold:
        notes.append(f"the warm Vitest worker does not read {' '.join(flags)}; ran cold")
        cold = True
    if not cold and kind in ("vitest", "pytest"):
        try:
            if kind == "vitest":
                runner = runners.WarmVitest(ccwd, test_list, target)
            else:
                runner = runners.WarmPytest(ccwd, cmd, test_list, [copy.resolve(), top])
        except (runners.WarmError, OSError) as e:
            notes.append(f"warm {kind} did not start ({' '.join(str(e).split())}); ran cold")
    runner = runner or cold_runner()
    set_runner(runner)
    result["startup_s"] = round(time.perf_counter() - t0, 2)

    def timed(limit: float) -> tuple[str, str, int, float]:
        t = time.perf_counter()
        outcome, why, passed = runner.run(limit)
        return outcome, why, passed, time.perf_counter() - t

    # Baseline: the unmutated tests must pass. A warm runner that fails it gets one cold try.
    outcome, why, passed, secs = timed(BASELINE_LIMIT)
    if outcome != "survived" and runner.name != "cold":
        notes.append(f"{runner.name} failed the baseline ({' '.join(why.split())}); ran cold")
        runner = cold_runner()
        set_runner(runner)
        outcome, why, passed, secs = timed(BASELINE_LIMIT)
    result.update(runner=runner.name, baseline_s=round(secs, 2), baseline=why, notes=notes)
    guard.check()  # the baseline ran every runner's start: stop before the mutants if it installed
    if outcome != "survived":
        tail = getattr(runner, "last_output", "")
        detail = f"\n{tail.strip()[-1500:]}" if tail and fmt == "md" else ""
        return _finish(result, fmt, na=f"the tests fail before any mutant ({outcome}: {_one_line(why, 160)}); fix them or narrow --tests{detail}")
    limit = timeout if timeout is not None else max(MIN_LIMIT, 10 * secs)
    result["timeout_s"] = round(limit, 2)

    rows: list[Row] = []
    for m in ms:
        if target.read_bytes() != orig or path.read_bytes() != orig:
            raise SystemExit(f"srcly mutate: {rel_top} changed in the copy or the checkout during the run; stopped")
        clock.write(target, m.apply(orig))
        try:
            try:
                outcome, why, _, secs = timed(limit)
            except runners.WarmError as e:
                # The warm worker died: finish cold, starting with this mutant.
                notes.append(f"{runner.name} stopped at line {m.line} ({' '.join(str(e).split())}); finished cold")
                runner = cold_runner()
                set_runner(runner)
                result["runner"] += " then cold"
                outcome, why, _, secs = timed(limit)
        finally:
            clock.write(target, orig)
        if outcome == "timeout":
            runner.restored()
        rows.append(Row(m.kind, m.line, m.old, m.new, outcome, why, round(secs, 3)))
        if m.kind == "control" and outcome != "killed":
            result["rows"] = [asdict(r) for r in rows]
            hint = (" If the project is installed in its .venv as editable, the tests may import the checkout's copy."
                    if plan.language == "python" else "")
            return _finish(result, fmt, na=(
                f"the control mutant {outcome} ({_one_line(why, 100)}): with a throw at its first line, the listed tests "
                f"still pass, so they do not run {plan.symbol}. Pass --tests with a test that calls it.{hint}"))
    result["rows"] = [asdict(r) for r in rows]
    return _finish(result, fmt)


def _finish(result: dict, fmt: str, na: str | None = None) -> int:
    if na:
        result["na"] = na
    rows = [r for r in result.get("rows", []) if r["kind"] != "control"]
    result["counts"] = {o: sum(1 for r in rows if r["outcome"] == o) for o in ("killed", "survived", "timeout", "not-a-kill")}
    print(json.dumps(result, indent=1) if fmt == "json" else _format(result))
    return NA_EXIT if na else 0


def _lead(file: str, r: dict) -> str:
    return f'{file}:{r["line"]} {r["outcome"]} {r["kind"]} "{_one_line(r["old"])}" → "{_one_line(r["new"])}"'


def _format_plan(res: dict) -> str:
    out = [_head(res), ""]
    for m in res["planned"]:
        out.append(f'{res["file"]}:{m["line"]} {m["kind"]} "{_one_line(m["old"])}" → "{_one_line(m["new"])}"')
    return "\n".join(out)


def _head(res: dict) -> str:
    nested = res["nested_functions"]
    extra = f"; {nested} nested function{'s' if nested != 1 else ''} not mutated" if nested else ""
    skipped = ", ".join(f"{n} {k}" for k, n in sorted(res["skipped_markers"].items()))
    skip = f"; no mutant for {skipped}" if skipped else ""
    a, b = res["lines"]
    return (f"srcly mutate {res['file']}:{res['symbol']} (lines {a}–{b}): {res['decision_points']} decision points, "
            f"{res['mutants']} mutants{extra}{skip}")


def _format(res: dict) -> str:
    out = [_head(res)]
    if "tests" in res:
        out.append(f"Tests ({len(res['tests'])}, from {res['tests_from']}): {', '.join(res['tests']) or 'none'}")
    if "ran_as" in res:
        out.append(f"Ran as: {' '.join(res['ran_as'])} (the package script)")
    if "runner" in res:
        out.append(f"Runner: {res['runner']}; copy {res['copy_s']} s, start {res['startup_s']} s, baseline {res['baseline_s']} s"
                   + (f" ({res['baseline']})" if res.get("baseline") else "")
                   + (f"; timeout {res['timeout_s']:.0f} s per mutant" if "timeout_s" in res else ""))
    for note in res.get("notes", []):
        out.append(f"Note: {note}")
    if "na" in res:
        out += ["", f"N/A: {res['na']}"]
        return "\n".join(out)
    rows = res["rows"]
    control = next((r for r in rows if r["kind"] == "control"), None)
    if control:
        out.append(f"Control: killed ({_one_line(control['why'], 100)}); the tests run this function.")
    c = res["counts"]
    out += ["", f"{sum(c.values())} mutants: {c['killed']} killed, {c['survived']} survived, {c['timeout']} timed out, "
                f"{c['not-a-kill']} not a kill."]
    groups = [
        ("survived", "Survivors: leads, not bugs. A survivor can be equivalent (no caller tells it apart) or move only an exact threshold."),
        ("timeout", "Timed out (detected, listed apart):"),
        ("not-a-kill", "Not a kill (the tests did not load or did not run):"),
    ]
    for outcome, title in groups:
        hits = [r for r in rows if r["outcome"] == outcome and r["kind"] != "control"]
        if hits:
            out += ["", title]
            for r in hits:
                why = f" ({_one_line(r['why'], 80)})" if outcome != "timeout" else ""
                out.append(_lead(res["file"], r) + why)
    return "\n".join(out)
