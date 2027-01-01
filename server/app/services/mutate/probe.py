"""
``--probe '<command>'``: does a survivor change what the code does?

A survivor says that no test noticed a change, not that the change matters. The caller gives a command that runs the code
on inputs of their choice and prints what came out. srcly runs it on clean code, then once per survivor, and compares
standard output, byte for byte, and the exit code:

- other output, twice the same: **proven** to change behavior, with the first lines that differ;
- the process died or ended with an uncaught exception: **crashed**;
- the same output: still a lead. The probe may not try the input that tells the two apart, so srcly never says that the
  change is equivalent.

What keeps a verdict honest:

- ``check`` runs before any test: the clean probe runs twice, and a probe that fails, prints nothing or prints two
  different things stops the run there. Each further copy of the checkout runs it clean too.
- A difference counts only when a second run of the same mutant prints it again, and when the clean probe still prints the
  clean output afterwards (every ``EVERY`` mutants, and after the last one of each copy). Else every verdict since the last
  good clean run is withdrawn: a mutant left something behind, or the output varies.
- It is tried on a few changes that the tests catch (``selfcheck.py``): one that notices none of them proves nothing.
- ``probe_reach/sitecustomize.py`` notes which lines a clean probe runs. A survivor on a line it never ran is **not
  reached** and does not run: up to that line both runs are the same. Where no such map can be had (another language, a
  child program srcly cannot watch), a throw at the function's first line tells whether the probe notices the function.

Every run is a fresh process in one of the run's own copies, several at once. The results are on the rows (``probe``), in
the receipt and in the run's ``probes.jsonl``. They are never reused: a probe can read anything.
"""

from __future__ import annotations

import collections
import itertools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.services.mutate import mutants as gen
from app.services.mutate import judgments, progress, runners, selfcheck
from app.services.mutate.reaper import clear

PROBED = ("survived", "unconfirmed")  # the outcomes of a mutant that no test is known to catch
EVERY = 10  # mutants between two clean runs in one copy
MIN_LIMIT = 5.0  # seconds a probe of a mutant may take at least; else ten times the clean probe
CLEAN_LIMIT = 600.0
MOST_OUTPUT = 64_000_000  # bytes the clean probe may print; a mutant that prints far more than the clean probe is stopped
REACH = Path(__file__).with_name("probe_reach")
SHELL = {"|", "||", "&&", ";", "&", ">", ">>", "<", "2>", "2>&1", "&>"}
CHANGES = ("proven", "crashed")  # the verdicts that show other behavior


@dataclass
class Out:
    """What one run of the probe did."""
    stdout: bytes = b""
    stderr: bytes = b""
    code: int = 0
    secs: float = 0.0
    late: bool = False  # it ran past its limit
    big: bool = False  # it was stopped because it printed far more than the clean probe

    def says(self, other: Out) -> bool:
        return (self.stdout, self.code, self.late, self.big) == (other.stdout, other.code, other.late, other.big)


@dataclass
class _Item:
    """One survivor to probe; the same mutant listed by two functions (a constant both read) is one item."""
    target: object
    mutant: object
    rows: list[dict] = field(default_factory=list)


class Probe:
    def __init__(self, text: str, most: int | None = None, only: list[str] | None = None):
        self.text, self.most, self.only = text, most, only
        self.words = parse(text)
        self.copied: list[str] = []  # the probe's files that srcly put in the copy, as the caller names them
        self.clean: Out | None = None
        self.steady_err = True  # the clean runs' standard error was the same each time
        self.runs = 0
        self.reached: dict[str, set[int]] | None = None  # mutated file -> the lines the clean probe ran; None: unknown
        self.elsewhere: dict[str, str] = {}  # mutated file -> another copy of it that the probe loaded
        self.notes: list[str] = []
        self.self_check: dict | None = None  # whether it notices changes the tests catch (selfcheck.py)
        self._ready: set[Path] = set()
        self._dirty: set[Path] = set()  # copies in which the clean probe prints something else now
        self._live: set[subprocess.Popen] = set()
        self._lock = threading.Lock()
        self._over = False

    # --- the command ----------------------------------------------------------------------------------------------

    def files(self, cwd: Path, top: Path) -> list[Path]:
        """The files of the checkout that the command names: the script, an input file."""
        found = []
        for k, w in enumerate(self.words):
            p = Path(os.path.normpath(cwd / w))
            if (k or "/" in w) and not w.startswith("-") and p.is_relative_to(top) and p.is_file():
                found.append(p)
        return found

    def new_since(self, old) -> list[str]:
        """
        The probe's files that no session of the run being resumed had: the tests passed without them, so adding a probe
        script must not run every recorded mutant again.
        """
        from app.services.mutate.command import git_top

        cwd = Path(old.asked["cwd"])
        top = git_top(cwd)
        had = {f for state in old.states.values() for f in state.get("files", {})}
        return [str(p) for p in self.files(cwd, top) if p.relative_to(top).as_posix() not in had]

    def _command(self, s) -> list[str]:
        """The command for the copy of ``s``: a file the copy lacks (Git ignores it) is put there first."""
        if s.copy not in self._ready:
            for p in self.files(self.cwd, self.top):
                there = s.copy / p.relative_to(self.top)
                if not os.path.lexists(there):
                    there.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, there)
                    if (name := os.path.relpath(p, self.cwd)) not in self.copied:
                        self.copied.append(name)
            self._ready.add(s.copy)
        words = []
        for k, w in enumerate(self.words):
            p = Path(os.path.normpath(self.cwd / w))
            # A relative path that leads out of the checkout names nothing from inside the copy.
            out = (k or "/" in w) and not w.startswith("-") and not p.is_relative_to(self.top) and p.exists()
            words.append(str(p) if out else w)
        return runners.copy_cmd(self.top, s.copy, words)

    def _once(self, s, limit: float, extra: dict[str, str] | None = None) -> Out:
        """One fresh process in the copy of ``s``."""
        cwd = s.copy / self.cwd.relative_to(self.top)
        path = [str(s.ccwd), *([p] if (p := s.env.get("PYTHONPATH")) else [])]  # where the tests run from
        env = {**s.env, "PYTHONPATH": os.pathsep.join(path), **(extra or {})}
        own = Path(runners.temp or s.scratch) / f"probe-{s.copy.name}"  # the same path each time: a probe may print it
        own.mkdir(exist_ok=True)
        env["TMPDIR"] = str(own)
        full = runners._env(cwd, env)
        if extra:  # first: its sitecustomize must be the one that Python finds
            full["PYTHONPATH"] = os.pathsep.join([str(REACH), full["PYTHONPATH"]])
        most = max(16_000_000, 4 * len(self.clean.stdout)) if self.clean else MOST_OUTPUT
        out = Out()
        with tempfile.TemporaryFile() as said, tempfile.TemporaryFile() as err:
            t0 = time.perf_counter()
            with self._lock:
                if self._over:
                    return Out(late=True)
                self.runs += 1
                try:
                    proc = runners._started(subprocess.Popen(
                        self._command(s), cwd=cwd, stdout=said, stderr=err, stdin=subprocess.DEVNULL, env=full,
                        start_new_session=True), cwd)
                except OSError as e:
                    return Out(stderr=f"the command did not start: {e}. Start the probe as you start the tests, such as 'uv run python probe.py'".encode(), code=127)
                self._live.add(proc)
            try:
                while True:
                    left = limit - (time.perf_counter() - t0)
                    try:
                        proc.wait(timeout=max(0.0, min(left, 0.25)))
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    out.big = os.fstat(said.fileno()).st_size + os.fstat(err.fileno()).st_size > most
                    out.late = not out.big and time.perf_counter() - t0 >= limit
                    if out.big or out.late:
                        break
            finally:
                out.secs = time.perf_counter() - t0
                runners._kill(proc)
                with self._lock:
                    self._live.discard(proc)
            said.seek(0)
            err.seek(0)
            out.stdout, out.stderr = said.read(most + 1), err.read(1_000_000)
            out.code = 0 if out.big or out.late else proc.returncode
        clear(str(own))
        return out

    # --- clean code -----------------------------------------------------------------------------------------------

    def check(self, slot, targets, top: Path, cwd: Path) -> None:
        """Before any test runs: the clean probe works and repeats itself, and which lines it runs."""
        self.top, self.cwd = top, cwd
        s = slot(0)
        a = self._once(s, CLEAN_LIMIT)
        if why := self._fails(a):
            raise SystemExit(f"srcly mutate: --probe fails with nothing changed: {why}{_tail(a)}")
        b = self._once(s, CLEAN_LIMIT)
        if not a.says(b):
            raise SystemExit("srcly mutate: --probe prints something else each time, so a difference would prove nothing: "
                             f"{'; '.join(differ(a, b))}. Leave times, random values, addresses and the order of sets out of what it prints")
        self.clean, self.steady_err = a, a.stderr == b.stderr
        self.limit = max(MIN_LIMIT, 10 * max(a.secs, b.secs))
        self._reach(s, targets)

    def _fails(self, out: Out) -> str:
        if out.late:
            return f"it ran past {CLEAN_LIMIT:.0f} s"
        if out.big:
            return f"it printed more than {MOST_OUTPUT // 1_000_000} MB"
        if out.code:
            return f"it exited {out.code} (it must exit 0)"
        return "" if out.stdout.strip() else "it printed nothing to compare"

    def _reach(self, s, targets) -> None:
        """The lines of each mutated Python file that the clean probe ran, or None when srcly cannot be sure of them."""
        rels = list(dict.fromkeys(t.rel_top for t in targets if gen.language(t.path) == "python"))
        if not rels:
            return
        folder = Path(tempfile.mkdtemp(prefix="reach-", dir=s.scratch))
        real = [os.path.realpath(s.copy / r) for r in rels]
        got = self._once(s, 10 * self.limit, {"SRCLY_REACH": str(folder), "SRCLY_REACH_FILES": os.pathsep.join(real)})
        lines: dict[str, set[int]] = {r: set() for r in rels}
        unseen, started = set(), False
        for file in folder.glob("*.txt"):
            for line in file.read_text(errors="replace").splitlines():
                what, _, rest = line.partition(" ")
                n, _, value = rest.partition(" ")
                if what == "P":
                    started = True
                elif what == "L":
                    lines[rels[int(n)]].add(int(value))
                elif what == "O":
                    self.elsewhere[rels[int(n)]] = value
                elif what == "X":
                    unseen.add(rest)
        if not started or not got.says(self.clean):
            return  # Python ran without srcly's hook, or the hook changed what the probe prints
        if unseen:
            self.notes.append(f"the probe starts {', '.join(sorted(unseen)[:3])}, which srcly cannot watch, so which lines it runs is not known")
            return
        self.reached = lines

    def _unreached(self, t, m) -> str:
        """Why the clean probe cannot tell the mutant apart, when its lines show that; "" when it may."""
        if self.reached is None or t.rel_top not in self.reached or not hasattr(m, "stmt"):
            return ""  # a mutant the caller wrote can change a function whose changed line never runs
        lines = self.reached[t.rel_top]
        if not lines:
            other = self.elsewhere.get(t.rel_top)
            return f"the probe never loads {t.rel_top}" + (f"; it loads {other}" if other else "")
        span = t.spans.get(id(m))
        if span is None or any(span[0] <= n <= span[1] for n in lines):
            return ""  # with no span: a default or a constant, read when the file loads
        if m.kind == "drop-guard":
            return f"the probe never enters the guard on line {m.line}"
        return f"the probe does not run line {m.line}"

    def _unseen(self, t, m, r: dict) -> str:
        """Why a change that the tests catch is no check of the probe. One the caller wrote has to be on a line it runs too."""
        if hasattr(m, "stmt") or self.reached is None:
            return self._unreached(t, m)
        return "" if {r["line"], r.get("statement")} & self.reached.get(t.rel_top, set()) else f"the probe does not run line {r['line']}"

    # --- the survivors --------------------------------------------------------------------------------------------

    def run(self, targets, slot, slots, jobs: int, prog, result: dict) -> None:
        """Probe the survivors of a judged run, most useful first. Each gets a ``probe`` with its verdict."""
        t0 = time.perf_counter()
        items = [*self._items(targets), *self._edits(targets)]
        for item in items:
            if why := self._unreached(item.target, item.mutant):
                _set(item, "not-reached", why)
        todo = [i for i in items if "probe" not in i.rows[0]]
        if self.only is not None:
            for i in todo:
                if i.rows[0]["id"] not in self.only:
                    _set(i, "not-probed", "--probe-only names others")
        todo = [i for i in todo if "probe" not in i.rows[0]]
        if self.most is not None:
            for i in todo[self.most :]:
                _set(i, "not-probed", f"--probe-limit {self.most}")
            todo = todo[: self.most]
        if prog.cut:
            for i in todo:
                _set(i, "not-probed", prog.why)
            todo = []
        if todo:
            self._survivors(todo, targets, slot, slots, jobs, prog)
        rows = [r for i in items for r in i.rows]
        left = [i.rows[0] for i in items if i.rows[0]["outcome"] in PROBED]
        edits = collections.Counter(i.rows[0]["probe"]["verdict"] for i in items if i.rows[0]["outcome"] not in PROBED)
        counts = collections.Counter(r["probe"]["verdict"] for r in left)
        unconfirmed = sum(1 for r in left if r["outcome"] != "survived")
        result["probe"] = {
            "command": self.text, "clean_s": round(self.clean.secs, 2), "copied": self.copied, "runs": self.runs,
            "secs": round(time.perf_counter() - t0, 2), "survivors": len(left), "counts": dict(counts),
            "reach": "lines" if self.reached is not None else "unknown", "notes": self.notes,
            **({"self_check": self.self_check} if self.self_check else {}),
            **({"edits": dict(edits)} if edits else {}), **({"unconfirmed": unconfirmed} if unconfirmed else {})}
        self._keep(prog, rows)

    def _items(self, targets) -> list[_Item]:
        """
        The survivors, the most useful first: leads before low-signal ones, and in each the best-ranked survivor of every
        statement before the second of any, since one proven change of a statement already asks for a test there. The ones
        judged harmless or noise come last.
        """
        found: dict[tuple, _Item] = {}
        for t in targets:
            for r in t.result.get("rows", []):
                if r["kind"] != "control" and r["outcome"] in PROBED and r["id"] in t.by_id:
                    r.pop("probe", None)
                    found.setdefault((t.rel_top, r["id"]), _Item(t, t.by_id[r["id"]])).rows.append(r)
        items = sorted(found.values(), key=lambda i: (judgments.order(i.rows[0]), i.rows[0].get("rank", 0)))
        nth: collections.Counter = collections.Counter()
        turn = {}
        for i in items:
            at = (i.target.rel_top, i.rows[0].get("statement"), i.rows[0].get("lead", True))
            turn[id(i)], nth[at] = nth[at], nth[at] + 1
        return sorted(items, key=lambda i: (judgments.sunk(i.rows[0]), not i.rows[0].get("lead", True), turn[id(i)]))

    def _edits(self, targets) -> list[_Item]:
        """The edits the caller wrote that are no survivors: whoever wrote one wants to see what it changes, caught or not."""
        found: dict[tuple, _Item] = {}
        for t in targets:
            for r in t.result.get("rows", []):
                if edited(r) and r["id"] in t.by_id:
                    r.pop("probe", None)
                    found.setdefault((t.rel_top, r["id"]), _Item(t, t.by_id[r["id"]])).rows.append(r)
        return list(found.values())

    def _survivors(self, todo: list[_Item], targets, slot, slots, jobs: int, prog) -> None:
        # A copy costs a second or two: no more of them than the work pays for.
        width = min(jobs, len(todo), max(len(slots), int(len(todo) * self.clean.secs / 2) + 1))
        use = [slot(i) for i in range(width)]
        checks: list[_Item] = []
        try:
            use = self._side_by_side(use, slot, slots)
            if self.reached is None:
                todo = self._functions(todo, use, prog)
            left = [i for i in todo if i.rows[0]["outcome"] in PROBED]
            edits = {id(i.mutant): i for i in todo if i.rows[0]["outcome"] not in PROBED}
            if left:
                checks = [edits.get(id(m)) or _Item(t, m, [t.row(m)]) for t, m in selfcheck.pick(targets, self._unseen, left)]
            # In turns, so an early stop leaves some of both. The caller's edits that no check needed come last.
            mixed = [i for pair in itertools.zip_longest(left, checks) for i in pair if i is not None]
            mixed += [i for i in edits.values() if not any(i is c for c in checks)]
            late = self._spread(mixed, use, prog)
            # Alone now: a slow machine is not a mutant that hangs.
            self._spread(late, use[:1], prog, alone=True)
        except (KeyboardInterrupt, SystemExit) as e:
            if not progress.interrupt(e):
                raise
            prog.stopped = e  # raised again once the report is out
        if checks or any(i.rows[0]["outcome"] in PROBED for i in todo):
            self.self_check = selfcheck.result(checks, self.reached is not None)
        for i in todo:
            if "probe" not in i.rows[0]:
                _set(i, "not-probed", prog.why or self._ended or "every copy changed what the clean probe prints")

    _ended = ""

    def _side_by_side(self, use: list, slot, slots) -> list:
        """The copies to probe in, each of which still prints the clean output: the tests ran in them since ``check``."""
        got: dict[Path, Out] = {}

        def one(s) -> None:
            got[s.copy] = self._once(s, self.limit)

        self._threads([lambda s=s: one(s) for s in use])
        bad = [s for s in use if not got[s.copy].says(self.clean)]
        if not bad:
            return use
        first = got[bad[0].copy]
        for s in bad:
            one(s)
        if len(use) > 1 and (alone := [s for s in bad if got[s.copy].says(self.clean)]):
            self.notes.append("the clean probe prints something else when several copies run at once "
                              f"({differ(self.clean, first)[0]}), so the probes went one at a time")
            return alone[:1]
        # What the tests left in a copy, or the copy's own path, shows in the output.
        if kept := [s for s in use if s not in bad]:
            return kept
        fresh = slot(len(slots))
        one(fresh)
        if got[fresh.copy].says(self.clean):
            return [fresh]
        self._ended = f"the clean probe prints something else now than before the tests ({differ(self.clean, first)[0]})"
        return []

    def _threads(self, jobs_: list) -> None:
        errors: list[BaseException] = []

        def safe(job) -> None:
            try:
                job()
            except BaseException as e:  # noqa: BLE001 - raised again on the main thread
                errors.append(e)
                self._stop()

        ths = [threading.Thread(target=safe, args=(job,), daemon=True) for job in jobs_]
        try:
            for th in ths:
                th.start()
            for th in ths:
                th.join()
        except BaseException:
            self._stop()
            for th in ths:
                if th.ident is not None:
                    th.join(timeout=30)
            raise
        if errors:
            raise errors[0]

    def _stop(self) -> None:
        with self._lock:
            self._over = True
            live = list(self._live)
        for p in live:
            runners._kill(p)

    def _functions(self, todo: list[_Item], use: list, prog) -> list[_Item]:
        """With no map of lines: a function whose first line can throw without the probe noticing is not worth its mutants."""
        by: dict[int, list[_Item]] = collections.defaultdict(list)
        for i in todo:
            if hasattr(i.mutant, "stmt") and i.target.ms and i.target.ms[0].kind == "control":
                by[id(i.target)].append(i)
        controls = [_Item(hits[0].target, hits[0].target.ms[0], [{}]) for hits in by.values() if len(hits) > 1]
        self._spread(controls, use, prog)
        for c in controls:
            if c.rows[0].get("probe", {}).get("verdict") == "same":
                for i in by[id(c.target)]:
                    _set(i, "not-reached", f"the probe prints the same when {c.target.plan.symbol} throws at its first line: it "
                                           "does not run it, or ignores what it does")
        return [i for i in todo if "probe" not in i.rows[0]]

    def _spread(self, todo: list[_Item], use: list, prog, alone: bool = False) -> list[_Item]:
        """Probe ``todo`` over the copies ``use``; the ones that ran out of time come back."""
        if not todo:
            return []
        use = [s for s in use if s.copy not in self._dirty]
        work, late = collections.deque(todo), []
        said, done = [time.time()], [0]

        def worker(s) -> None:
            since: list[_Item] = []
            n = 0  # mutants since the last clean run
            while True:
                with self._lock:
                    if not work or self._over:
                        break
                    if prog.budget is not None and time.time() - prog.started >= prog.budget:
                        self._ended = f"the time budget ended (--budget {prog.budget:g})"
                        break
                    if runners.low_disk():
                        self._ended = runners.disk_why()
                        break
                    item = work.popleft()
                    done[0] += 1
                    if time.time() - said[0] > progress.SAY_EVERY:
                        said[0] = time.time()
                        print(f"srcly mutate: probed {done[0]} of {len(todo)}", file=sys.stderr, flush=True)
                n += 1
                (since if self._one(s, item, alone) else late).append(item)
                if n == EVERY:
                    if not self._still_clean(s, since):
                        return
                    since, n = [], 0
            if n:
                self._still_clean(s, since)

        self._threads([lambda s=s: worker(s) for s in use])
        return late

    def _one(self, s, item: _Item, alone: bool) -> bool:
        """One survivor in one copy. False when it ran out of time beside others: it runs again alone."""
        t, src = item.target, item.target.plan.src
        file = s.copy / t.rel_top
        if file.read_bytes() != src:
            raise SystemExit(f"srcly mutate: {t.rel_top} changed in a copy during the probe; stopped")
        s.clock.write(file, item.mutant.apply(src))
        try:
            a = self._once(s, self.limit)
            b = None if a.late or a.says(self.clean) else self._once(s, self.limit)
        finally:
            s.clock.write(file, src)
        if self._over:
            return True  # stopped: what the killed process printed says nothing
        if not alone and (a.late or b is not None and b.late):
            return False
        secs = round(a.secs + (b.secs if b else 0.0), 3)
        if a.late:
            _set(item, "timeout", f"the probe ran past {self.limit:.0f} s, twice", secs=secs)
        elif b is None:
            more = {"stderr": True} if self.steady_err and a.stderr != self.clean.stderr else {}
            _set(item, "same", "the probe prints the same", secs=secs, **more)
        elif not a.says(b):
            _set(item, "unstable", "two runs of the probe with this change disagree: " + differ(a, b)[0], secs=secs)
        else:
            diff = differ(self.clean, a)
            if why := uncaught(a, self.clean):
                _set(item, "crashed", why, secs=secs, diff=diff)
            else:
                _set(item, "proven", "; ".join(diff), secs=secs, diff=diff)
        return True

    def _still_clean(self, s, since: list[_Item]) -> bool:
        now = self._once(s, self.limit)
        if self._over or now.says(self.clean):
            return True
        self._dirty.add(s.copy)
        for i in since:
            if i.rows[0].get("probe", {}).get("verdict") in (*CHANGES, "timeout"):
                _set(i, "unstable", "the clean probe no longer printed the clean output after this change ran (a change left something "
                                    "behind, or the output varies): " + differ(self.clean, now)[0])
        self.notes.append("one copy's clean probe changed what it prints while the survivors ran; srcly took back what that copy had proven since")
        return False

    def _keep(self, prog, rows: list[dict]) -> None:
        if not prog.folder.is_dir():
            return
        try:
            (prog.folder / "probes.jsonl").write_text("".join(
                json.dumps({"id": r["id"], "function": r.get("function"), "command": self.text, **r["probe"]}) + "\n" for r in rows))
        except OSError:
            pass



def _set(item: _Item, verdict: str, why: str, **more) -> None:
    for r in item.rows:
        r["probe"] = {"verdict": verdict, "why": why, **more}


def asked(text: str | None, most: int | None, only: list[str] | None) -> Probe | None:
    """The ``--probe`` flags."""
    if text is None:
        if most or only:
            raise SystemExit("srcly mutate: --probe-limit and --probe-only go with --probe")
        return None
    return Probe(text, most, only)


def parse(text: str) -> list[str]:
    """The words of the command. It runs with no shell, so a pipe or a redirect cannot be meant as one."""
    try:
        words = shlex.split(text)
    except ValueError as e:
        raise SystemExit(f"srcly mutate: --probe {text[:60]}: {e}") from None
    if not words:
        raise SystemExit("srcly mutate: --probe needs a command, such as --probe 'uv run python probe.py'")
    if hit := next((w for w in words if w in SHELL), None):
        raise SystemExit(f"srcly mutate: --probe runs one command with no shell, so {hit} would be a plain word; put the steps in a script")
    return ["env", *words] if re.match(r"[A-Za-z_]\w*=", words[0]) else words


def _tail(out: Out) -> str:
    text = (out.stderr.strip() or out.stdout.strip()).decode("utf-8", "replace")
    return "\n" + text[-1500:] if text else ""


WIDE = 90  # characters of a differing line that the report shows


def differ(a: Out, b: Out) -> list[str]:
    """The first line that two runs print differently, and the exit codes when they differ, in words."""
    found = []
    if a.stdout != b.stdout:
        x, y = (o.stdout.decode("utf-8", "replace").splitlines() for o in (a, b))
        n = next((k for k, (p, q) in enumerate(zip(x, y)) if p != q), min(len(x), len(y)))
        if n < len(x) and n < len(y):
            at = next((k for k, (p, q) in enumerate(zip(x[n], y[n])) if p != q), min(len(x[n]), len(y[n])))
            found.append(f"output line {n + 1}: {_clip(x[n], at)} → {_clip(y[n], at)}")
        elif n < len(x):
            found.append(f"output line {n + 1}: {_clip(x[n], 0)} → nothing ({len(x)} lines → {len(y)})")
        elif n < len(y):
            found.append(f"output line {n + 1}: nothing → {_clip(y[n], 0)} ({len(x)} lines → {len(y)})")
        else:
            found.append("the output differs only in its line ends")
    if a.big != b.big:
        found.append("it printed far more than the clean probe")
    if a.late != b.late:
        found.append("one of the two ran out of time")
    if a.code != b.code:
        found.append(f"exit code {a.code} → {b.code}")
    return found or ["the same"]


def _clip(line: str, at: int) -> str:
    """The part of a line around column ``at``, quoted."""
    start = max(0, at - WIDE // 3) if len(line) > WIDE else 0
    part = line[start : start + WIDE]
    return json.dumps(("…" if start else "") + part + ("…" if start + WIDE < len(line) else ""), ensure_ascii=False)


def uncaught(out: Out, clean: Out) -> str:
    """How the probe's process died: a signal, or an exception nobody caught; "" when it ended by itself."""
    if out.big or out.late or not out.code:
        return ""
    if signal := runners.signal_of(out.code):
        return f"the probe died with {signal}"
    text = out.stderr.decode("utf-8", "replace")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if "Traceback (most recent call last):" in text and "Traceback (most recent call last):" not in clean.stderr.decode("utf-8", "replace"):
        return f"the probe fails with {lines[-1][:200]}"
    if re.search(r"^(Node\.js|Bun) v\d", text, re.M):
        return f"the probe fails with {next((x for x in lines if re.match(r'(Uncaught )?\w*Error\b|error: ', x)), lines[0])[:200]}"
    return ""


# --- the report -----------------------------------------------------------------------------------


def order(r: dict) -> int:
    """Where a survivor goes among those of its kind: what a probe proved comes first."""
    return 0 if r.get("probe", {}).get("verdict") in CHANGES else 1


def mark(r: dict) -> list[str]:
    """What the report says of one survivor's probe."""
    p = r.get("probe")
    if p is None:
        return []
    why = {"proven": f"PROVEN: {p['why']}", "crashed": f"CRASHES: {p['why']}", "same": "same output, still a lead"
           + (", but it prints something else to standard error" if p.get("stderr") else ""),
           "not-probed": ""}.get(p["verdict"], p["why"])
    return [why] if why else []


def edited(r: dict) -> bool:
    """An edit that the caller wrote, that ran, and that is not in the list of survivors."""
    return (r["kind"] != "control" and r.get("source") in ("patch", "replace") and r["outcome"] not in (*PROBED, "not-run")
            and not r["why"].startswith("the mutant does not "))  # parse, or compile


def after(r: dict) -> str:
    """What a probe says of an edit that is no survivor: what it prints before and after."""
    p = r.get("probe")
    if p is None or p["verdict"] == "not-probed":
        return ""
    return "; " + {"proven": p["why"], "crashed": f"crashes the probe: {p['why']}", "same": "the probe prints the same"}.get(p["verdict"], p["why"])


def _edits(p: dict) -> list[str]:
    c = p.get("edits")
    if not c:
        return []
    n = sum(c.values())
    said = ", ".join(f"{c[k]} {text}" for k, text in SAID if c.get(k)).replace(" (still leads)", "")
    return [f"It also ran on the {n} {'edit of yours that is no survivor' if n == 1 else 'edits of yours that are no survivors'}: {said}."]


def _secs(secs: float) -> str:
    return f"{secs:.1f} s" if secs < 10 else progress.minutes(secs)


SAID = (("proven", "proven to change the output"), ("crashed", "making the probe crash"), ("same", "with the same output (still leads)"),
        ("not-reached", "not reached by the probe"), ("timeout", "out of time"), ("unstable", "not steady"), ("not-probed", "not probed"))


def lines(res: dict) -> list[str]:
    """What the report says of the probe as a whole."""
    p = res.get("probe")
    if p is None:
        return []
    c = p["counts"]
    if not p["survivors"]:
        return ["", f"Probe ({p['command']}): there is no survivor to probe.", *_edits(p)]
    open_ = p.get("unconfirmed", 0)
    sure = p["survivors"] - open_
    what = " and ".join([f"{sure} survivor{'' if sure == 1 else 's'}"] * bool(sure or not open_)
                        + [f"{open_} unconfirmed mutant{'' if open_ == 1 else 's'}"] * bool(open_))
    out = ["", f"Probe ({p['command']}): of {what}, "
               + ", ".join(f"{c[k]} {text}" for k, text in SAID if c.get(k)) + f". {p['runs']} runs in {_secs(p['secs'])}."]
    out += _edits(p)
    out += selfcheck.line(p.get("self_check"))
    if c.get("same"):
        out.append("The same output is not proof that a change is harmless: the probe may not try the input that shows it.")
    if open_:
        out.append("An unconfirmed mutant is no survivor yet, also when it is proven: a full run of the tests may still catch it.")
    if p["copied"]:
        out.append(f"srcly copied {', '.join(p['copied'])} into the run's copy of the checkout, because Git ignores "
                   f"{'it' if len(p['copied']) == 1 else 'them'}.")
    left = collections.Counter(r["probe"]["why"] for f in res.get("functions", [res]) for r in f.get("rows", [])
                               if r.get("probe", {}).get("verdict") == "not-probed")
    out += [f"Not probed: {n}, {why}." for why, n in left.items()]
    return out + [f"Note: {note}" for note in p["notes"]]
