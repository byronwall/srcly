"""
What a ``srcly mutate`` run has finished so far, kept on disk as it comes.

A run over a whole file can take hours. ``Progress`` runs its mutants a few at a time (``run``), writes each finished
row to the run's record, and stops between two parts when the time budget is over or the disk is almost full. Ctrl+C,
SIGTERM and a stop (the file changed under the run) do not lose the rows that finished either: ``run`` keeps the
exception in ``stopped`` and returns what there is, so the same code judges and reports a whole run and a cut one, and
``command.run`` raises the exception again once the report is out. However a run ends, each mutant it did not run has a
row with the outcome ``not-run``, so the counts always add up to the mutants; no record keeps such a row.

The record is a folder, ``$SRCLY_CACHE_DIR/mutate-runs/<run id>/``: ``run.json`` (what was asked) and ``rows.jsonl``
(one finished row a line, the controls too). Only the newest ``KEEP`` folders stay.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import sys
import time
from pathlib import Path
from typing import Callable

from app.services.mutate import caller

KEEP = 50  # run records; a mutant's own --replay record is not one of them
PART_SECS = 20.0  # what one part of the mutants should take: what an interrupt can lose, and a budget overrun
SAY_EVERY = 60.0  # seconds between two progress lines on stderr
ROWS = "rows.jsonl"


def runs_dir() -> Path:
    return caller.cache_dir().parent / "mutate-runs"


class Progress:
    """One run's finished rows and its time budget."""

    def __init__(self, asked: dict, budget: float | None = None, started: float | None = None):
        self.asked, self.budget = asked, budget
        self.started = started or time.time()
        self.id = time.strftime("r%Y%m%d-%H%M%S-", time.localtime(self.started)) + secrets.token_hex(2)
        self.stopped: BaseException | None = None  # what ended the mutants early; raised again after the report
        self.over = False  # the time budget ended them
        self.full = ""  # the disk ended them: how little was free
        self.total = self.done = 0
        self.size: int | None = None  # how many mutants the next part holds: fitted to PART_SECS
        self._file = None
        self._said = time.time()

    @property
    def folder(self) -> Path:
        return runs_dir() / self.id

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
                "budget": f"the time budget ended (--budget {self.budget or 0:g})"}[self.cut]

    def run(self, todo: list[tuple], some: Callable[[list[tuple]], list[dict]], jobs: int, serial: bool) -> list[dict]:
        """
        The row of each (mutant, target) of ``todo``. ``some`` runs a part of them to their final rows.
        ``serial``: nothing is shared between two mutants, so each is a part of its own.
        """
        rows: list[dict | None] = [None] * len(todo)
        self.total += len(todo)
        i = 0
        try:
            while i < len(todo) and self.cut is None:
                if self.budget is not None and time.time() - self.started >= self.budget:
                    self.over = True
                    break
                part = list(range(i, min(len(todo), i + (1 if serial else self._part(jobs)))))
                t0 = time.time()
                for k, r in zip(part, some([todo[k] for k in part])):
                    rows[k] = r
                    self.keep(todo[k][1], r)
                i = part[-1] + 1
                self.done += len(part)
                self._fit(time.time() - t0, jobs)
                self._say()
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
        if row["outcome"] == "not-run" or (row.get("crash") or {}).get("cause") == "unchecked":
            return
        try:
            if self._file is None:
                self._open()
            line = {"file": target.rel_top, "symbol": target.plan.symbol, **row}
            self._file.write(json.dumps(line) + "\n")
            self._file.flush()
        except OSError:
            pass

    def _open(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "run.json").write_text(json.dumps({"id": self.id, "started": self.started, **self.asked}, indent=1))
        self._file = open(self.folder / ROWS, "a")
        for old in sorted(p for p in runs_dir().iterdir() if re.match(r"r\d{8}-", p.name))[:-KEEP]:
            shutil.rmtree(old, ignore_errors=True)

    def close(self) -> None:
        if self._file is not None:
            self._file.close()

    def _say(self) -> None:
        """A long run says on stderr how far it is, and where its rows are."""
        if time.time() - self._said < SAY_EVERY or self.done >= self.total:
            return
        self._said = time.time()
        print(f"srcly mutate: {self.done} of {self.total} mutants in {minutes(time.time() - self.started)}; finished rows are in "
              f"{self.folder / ROWS}", file=sys.stderr, flush=True)

    def end(self, result: dict) -> None:
        """The receipt's fields: the run's ID, and what did not run."""
        self.close()
        if self._file is not None:
            result["run"] = {"id": self.id, "rows": str(self.folder / ROWS)}
        if self.cut is None:
            return
        left = [n for f in result.get("functions", [result]) if (n := len(not_run(f, self.why)))]
        result["unfinished"] = {"reason": self.cut, "why": self.why, "mutants": sum(left), "functions": len(left),
                                "secs": round(time.time() - self.started, 1)}


def not_run(fn: dict, why: str) -> list[dict]:
    """The function's mutants that did not run because the run ended."""
    return [r for r in fn.get("rows", []) if r["kind"] != "control" and r["outcome"] == "not-run" and r["why"] == why]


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
        out.append(f"The finished rows are kept in {res['run']['rows']}")
    return out


SHOW = 12  # functions named in the "Not run" line; the receipt has every mutant
