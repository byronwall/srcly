"""
What a ``srcly mutate`` run has finished so far, kept on disk as it comes.

A run over a whole file can take hours. ``Progress`` runs its mutants a few at a time (``run``), writes each finished
row to the run's record, and stops between two parts when the time budget is over or the disk is almost full. Ctrl+C,
SIGTERM and a stop (the file changed under the run) do not lose the rows that finished either: ``run`` keeps the
exception in ``stopped`` and returns what there is, so the same code judges and reports a whole run and a cut one, and
``command.run`` raises the exception again once the report is out. However a run ends, each mutant it did not run has a
row with the outcome ``not-run``, so the counts always add up to the mutants; no record keeps such a row.

The record is a folder, ``$SRCLY_CACHE_DIR/mutate-runs/<run id>/``: ``run.json`` (what was asked), ``rows.jsonl`` (one
finished row a line, the controls too) and, per session, ``state-<n>.json`` (what its tests could read: ``inputs.py``;
``resume.py`` keeps its rows only when that is the same). A resumed run adds a session to the same folder; a row written
later counts over an earlier one. Only the newest ``KEEP`` folders stay.
"""

from __future__ import annotations

import collections
import heapq
import json
import os
import re
import secrets
import shutil
import sys
import time
from pathlib import Path
from typing import Callable

from app.services.mutate import caller, confirm, holdout, inputs, judgments

KEEP = 50  # run records; a mutant's own --replay record is not one of them
PART_SECS = 20.0  # what one part of the mutants should take: what an interrupt can lose, and a budget overrun
SAY_EVERY = 60.0  # seconds between two progress lines on stderr
ROWS = "rows.jsonl"


def runs_dir() -> Path:
    return caller.cache_dir().parent / "mutate-runs"


def newest() -> list[Path]:
    """The run records, the one written last first."""
    def when(folder: Path) -> float:
        try:
            return (folder / ROWS).stat().st_mtime
        except OSError:
            return 0.0

    found = [p for p in runs_dir().iterdir() if re.match(r"r\d{8}-", p.name)] if runs_dir().is_dir() else []
    return sorted(found, key=lambda p: (when(p), p.name), reverse=True)


class Progress:
    """One run's finished rows and its time budget. ``asked`` is None for a run that keeps no record (``--replay``)."""

    def __init__(self, asked: dict | None, budget: float | None = None, started: float | None = None, old=None, hold=None,
                 put_off: bool = False, against=None):
        self.asked, self.budget = asked, budget
        self.hold = hold or holdout.Holdout()
        self.against = against  # the earlier run it is compared with (against.Against)
        self.old = old  # the record a resumed run carries on (resume.Old)
        self.put_off = put_off  # --no-confirm: the mutants' cold runs are left out (confirm.py)
        if old is not None:
            old.put_off = put_off
        self.started = started or time.time()
        self.id = old.folder.name if old else (
            time.strftime("r%Y%m%d-%H%M%S-", time.localtime(self.started)) + secrets.token_hex(2))
        # Past every session that the record names: one whose list of inputs is lost must not get another's.
        self.session = max([*old.states, *(r["session"] for r in old.rows.values())], default=-1) + 1 if old else 0
        self.top: Path | None = None  # the checkout, once it is copied
        self.files: dict[str, str] = {}  # the copy's files and hashes, read before anything ran in it
        self.state: dict = {}  # what this session's tests can read (inputs.py)
        self.unsure = ""  # why no row of this session may be kept by a later one
        self.stopped: BaseException | None = None  # what ended the mutants early; raised again after the report
        self.over = False  # the time budget ended them
        self.early = ""  # where it did, when no mutant had its turn yet
        self.full = ""  # the disk ended them: how little was free
        self.total = self.done = 0
        self.size: int | None = None  # how many mutants the next part holds: fitted to PART_SECS
        self._file = None
        self._said = time.time()

    @property
    def folder(self) -> Path:
        return runs_dir() / self.id

    def until(self) -> float | None:
        """
        When, on the monotonic clock, the budget ends the tests that run with nothing changed. None without a budget, and
        for a run that carries on an older one: they passed there, and its rows are worth nothing until they do again.
        """
        return None if self.budget is None or self.old is not None else time.monotonic() + self.started + self.budget - time.time()

    def over_early(self) -> None:
        """The budget ended the baseline: every mutant and control is "not run"."""
        self.over, self.early = True, " before the tests had passed once with nothing changed"

    @property
    def cut(self) -> str | None:
        """What ended the mutants early: ``interrupted``, ``stopped`` (with a message), ``disk``, ``budget``, or None."""
        if self.stopped is not None:
            return "interrupted" if interrupt(self.stopped) else "stopped"
        return "disk" if self.full else "budget" if self.over else None

    @property
    def why(self) -> str:
        """``cut`` in words: the ``why`` of each row that did not run, and what the report says."""
        return {None: "", "interrupted": "the run was interrupted", "stopped": "the run stopped", "disk": self.full,
                "budget": f"the time budget ended (--budget {self.budget or 0:g}){self.early}"}[self.cut]

    def copied(self, top: Path, copy: Path, env: dict) -> None:
        """The copy is made and nothing has run in it: hash what it holds. ``env`` is the tests' environment."""
        self.top = top
        if self.asked is None:
            return
        self.hash = inputs.Hasher()
        self.copy = copy
        self.files, self.links = inputs.files(copy, self.hash)
        self.paths = copy.parent / "python-paths.jsonl"
        env["SRCLY_PATHS"] = str(self.paths)  # where the tests' Python says what it can import (srcly_ran)

    def copied_again(self, other: Path) -> None:
        """A later copy, for parallel runs, holds what the first one did; else no row of this session is ever kept."""
        if self.asked is None or self.unsure:
            return
        now, _ = inputs.files(other, self.hash)
        if hit := sorted(f for f in self.files.keys() | now.keys() if self.files.get(f) != now.get(f)):
            self.unsure = f"{hit[0]} changed while that run ran"
            self.state["unsure"] = self.unsure
            if self._file is not None:
                self._save()

    def ready(self, tests: list[str], env: dict, kind: str, left_out: list[dict]) -> None:
        """The baseline passed: what the rows depend on is known. ``tests`` are Git-root-relative; ``left_out`` is the receipt's."""
        if self.asked is None:
            return
        env.pop("SRCLY_PATHS", None)
        said = inputs.pythons(self.paths)
        out = inputs.outside(self.top, self.copy, self.links, said, self.started, self.hash)
        if kind == "pytest" and not any("path" in x for x in said):
            out.unsure = "srcly could not read which packages the tests' Python imports"
        out.unsure = self.unsure or out.unsure or inputs.unknown(said, out)
        if self.old is not None:
            self.old.receipts = {os.path.relpath(r, self.top) for r in self.asked["receipts"]} | {judgments.SHARED}
        self.state = inputs.state(self.hash, self.files, out, self.asked["asked"]["cmd"], tests, self.asked["asked"]["timeout"],
                                  left_out)

    def run(self, todo: list[tuple], some: Callable[[list[tuple]], list[dict]], jobs: int, serial: Callable[[], bool],
            last: Callable[[], list[tuple]] | None = None) -> list[dict]:
        """
        The row of each (mutant, target) of ``todo``. ``some`` runs a part of them to their final rows.
        While ``serial()``, nothing is shared between two mutants, so each is a part of its own. ``last`` looks back once
        they ran, and gives the (target, row) of each row that it changed.
        """
        rows: list[dict | None] = [None] * len(todo)
        self.total += len(todo)
        if self.old is not None:
            for k, (m, t) in enumerate(todo):
                if m.kind != "control" and not isinstance(self.hold, confirm.Chosen):
                    rows[k] = self.old.take(t.row(m), t.plan.symbol, self.state)
            self.done += sum(r is not None for r in rows)
        left = [k for k, r in enumerate(rows) if r is None]
        share = Share(left, todo) if self.budget is not None else None
        try:
            while left and self.cut is None:
                if self.budget is not None and time.time() - self.started >= self.budget:
                    self.over = True
                    break
                n = 1 if serial() else self._part(jobs)
                part = share.next(n) if share else left[:n]
                t0 = time.time()
                for k, r in zip(part, some([todo[k] for k in part])):
                    rows[k] = r
                    self.keep(todo[k][1], r)
                    if share:
                        share.spent(todo[k][1], r)
                left = [k for k in left if rows[k] is None]
                self.done += len(part)
                self._fit(time.time() - t0, jobs)
                self._say()
            if last and self.cut in (None, "budget"):
                for t, r in last():
                    self.keep(t, r)
        except (KeyboardInterrupt, SystemExit) as e:
            self.stopped = e
        return [r or t.row(m) | {"outcome": "not-run", "why": self.why, "failed": []} for r, (m, t) in zip(rows, todo)]

    def _part(self, jobs: int) -> int:
        if self.size is None:
            self.size = max(8, jobs * 4)
        return self.size

    def _fit(self, secs: float, jobs: int) -> None:
        if self.size is not None and secs < PART_SECS / 2:
            self.size = min(self.size * 2, 512)
        elif self.size is not None and secs > PART_SECS * 2:
            self.size = max(self.size // 2, jobs)

    def keep(self, target, row: dict) -> None:
        """
        Write one finished row. A disk that cannot take it never ends the run: the report still has the row. A mutant
        that did not run is not finished, nor is a crash whose cause srcly had no room to look for.
        """
        if self.asked is None or (self.against and self.against.hides(target, row)) or row["outcome"] == "not-run" or (row.get("crash") or {}).get("cause") == "unchecked":
            return
        try:
            if self._file is None:
                self._open()
            line = {"file": target.rel_top, "symbol": target.plan.symbol, "session": self.session, **row}
            if isinstance(self.hold, confirm.Chosen) and (moved := self.old.moved(row["id"], target.plan.symbol, self.state)):
                line["since"] = moved  # a verdict of other tests or other code than the rest of this run's
            self._file.write(json.dumps(line) + "\n")
            self._file.flush()
            if isinstance(self.hold, confirm.Chosen):
                self.hold.kept.add((row["id"], target.plan.symbol))
        except OSError:
            pass

    def _open(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self._about(pid=os.getpid())
        self._save()
        whole = not (self.folder / ROWS).exists() or (self.folder / ROWS).read_bytes()[-1:] in (b"", b"\n")
        self._file = open(self.folder / ROWS, "a")
        if not whole:
            self._file.write("\n")  # a crash cut the last line
        for old in newest()[KEEP:]:
            shutil.rmtree(old, ignore_errors=True)

    def _save(self) -> None:
        (self.folder / f"state-{self.session}.json").write_text(json.dumps(self.state))

    def _about(self, **more) -> None:
        text = json.dumps({"id": self.id, "started": self.started, "top": str(self.top),
                           "held": sorted(self.hold.ids | (self.against.unnamed if self.against else set())),
                           "held_digests": sorted(self.hold.digests | (self.against.digests if self.against else set())),
                           **self.asked, **more}, indent=1)
        (self.folder / "run.json").write_text(text)

    def close(self) -> None:
        if self._file is not None:
            self._file.close()

    def _say(self) -> None:
        """A long run says on stderr how far it is, and where its rows are."""
        if time.time() - self._said < SAY_EVERY or self.done >= self.total:
            return
        self._said = time.time()
        print(f"srcly mutate: {self.done} of {self.total} mutants and controls in {minutes(time.time() - self.started)}; finished rows are in "
              f"{self.folder / ROWS}", file=sys.stderr, flush=True)

    def end(self, result: dict) -> None:
        """The receipt's fields: the run's ID, and what did not run."""
        self.close()
        confirming = isinstance(self.hold, confirm.Chosen)
        if confirming and self.state:
            self.old.since(self.state)
        self.hold.end(result)
        if self.asked is not None and not confirming:
            self.asked["finished"] = self.cut is None and confirm.finished(result)
            if left := confirm.order(result):
                self.asked["order"] = left
        if self.against:
            self.against.end(result)
        if self.old is not None and self.state and not confirming:
            result["resumed"] = {"run": self.id, **self.old.counts}
        if self._file is not None or (self.old is not None and self.state):
            try:
                self._about()
            except OSError:
                pass
            result["run"] = {"id": self.id, "rows": str(self.folder / ROWS)}
        if self.cut is None:
            return
        left = [n for f in result.get("functions", [result]) if (n := len(not_run(f, self.why)))]
        result["unfinished"] = {"reason": self.cut, "why": self.why, "mutants": sum(left), "functions": len(left),
                                "secs": round(time.time() - self.started, 1)}


def not_run(fn: dict, why: str) -> list[dict]:
    """The function's mutants that did not run because the run ended."""
    return [r for r in fn.get("rows", []) if r["kind"] != "control" and r["outcome"] == "not-run" and r["why"] == why]


class Share:
    """
    With a time budget, which mutants run next: always from the function that has had the least time so far, so a slow
    function or the first one in the file cannot use it all. Within a function they keep their order.
    """

    def __init__(self, left: list[int], todo: list[tuple]):
        self.queues: dict[int, collections.deque[int]] = {}
        for k in left:
            self.queues.setdefault(id(todo[k][1]), collections.deque()).append(k)
        self.todo = todo
        self.secs = dict.fromkeys(self.queues, 0.0)
        self.ran = dict.fromkeys(self.queues, 0)

    def next(self, n: int) -> list[int]:
        """The next ``n`` mutants. One that has not run yet counts as its function's average, or the run's."""
        mean = sum(self.secs.values()) / sum(self.ran.values()) if any(self.ran.values()) else 1.0
        each = {t: self.secs[t] / self.ran[t] if self.ran[t] else mean for t in self.queues}
        heap = [(self.secs[t], i, t) for i, t in enumerate(self.queues) if self.queues[t]]
        heapq.heapify(heap)
        part = []
        while heap and len(part) < n:
            secs, i, t = heapq.heappop(heap)
            part.append(self.queues[t].popleft())
            if self.queues[t]:
                heapq.heappush(heap, (secs + each[t], i, t))
        return part

    def spent(self, target, row: dict) -> None:
        self.secs[id(target)] += max(row.get("secs") or 0.0, 0.01)
        self.ran[id(target)] += 1


def interrupt(e: BaseException) -> bool:
    return isinstance(e, KeyboardInterrupt) or (isinstance(e, SystemExit) and isinstance(e.code, int))


def minutes(secs: float) -> str:
    return f"{secs:.0f} s" if secs < 90 else f"{secs / 60:.0f} min" if secs < 5400 else f"{secs / 3600:.1f} h"


def ran_cold(notes: list[str], why: str, n: int) -> None:
    """The note that counts the mutants that ran cold for one reason: one line for the run, however many parts it had."""
    for i, note in enumerate(notes):
        if m := re.fullmatch(rf"(\d+) mutants? ran cold: {re.escape(why)}", note):
            n += int(m.group(1))
            notes[i] = f"{n} mutants ran cold: {why}"
            return
    notes.append(f"{n} mutant{'' if n == 1 else 's'} ran cold: {why}")


def lines(res: dict, fns: list[dict]) -> list[str]:
    """What the report says of a run that did not finish: why, how many, and in which functions."""
    u = res.get("unfinished")
    if not u:
        return []
    left = []
    for f in fns:
        if n := len(not_run(f, u["why"])):
            of = sum(1 for r in f["rows"] if r["kind"] != "control")
            left.append(f"{f['file']}:{f['symbol']} ({f'all {n}' if n == of else f'{n} of {of}'})")
    if not left:
        return []
    out = [f"Not run: {u['mutants']} mutant{'' if u['mutants'] == 1 else 's'}, because {u['why']} after {minutes(u['secs'])}. Nothing is "
           f"known about them: {', '.join(left[:SHOW])}" + (f" and {len(left) - SHOW} more functions" if len(left) > SHOW else "") + "."]
    if u["reason"] == "disk":
        out.append("SRCLY_MUTATE_MIN_FREE_MB sets how much must stay free.")
    if "run" in res:
        out.append(f"Carry on with: srcly mutate --resume {res['run']['id']} (the finished rows are in {res['run']['rows']})")
    return out


SHOW = 12  # functions named in the "Not run" line; the receipt has every mutant
