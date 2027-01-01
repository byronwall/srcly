"""
``--hold-out <percent>`` and ``--held-out <run>``: mutants set aside while tests are written.

Tests written from a list of survivors can fit the list and nothing else. ``--hold-out`` leaves a sample of the mutants
out of the run: they do not run, and the report and the receipt give only their number. ``--held-out`` later runs just
those. When the new tests stop the listed survivors but not these, they match the list.

The sample is a function of each mutant's ID, so the same code gives the same one on any machine, and a larger percent
holds all of a smaller one's. The run's record keeps the IDs, and nothing else about them.
"""

from __future__ import annotations

import hashlib
from typing import Callable


class Holdout:
    """Which mutants a run leaves out (``percent``), or the only ones it runs (``only``: the IDs another run set aside)."""

    def __init__(self, percent: float | None = None, only: list[str] | None = None):
        if percent is not None and not 0 < percent < 100:
            raise SystemExit("srcly mutate: --hold-out takes a percent above 0 and below 100")
        self.percent, self.only = percent, None if only is None else set(only)
        self.ids: set[str] = set()  # set aside by this run
        self.digests: set[str] = set()  # the same ones, by a name that a moved line does not change (against.digest)
        self.found: set[str] = set()  # of ``only``, the ones the code still has

    def split(self, mutants: list, id_of: Callable, symbol: str, digest_of: Callable) -> tuple[list, int]:
        """Of the mutants of function ``symbol``, the ones that run, the control always, and how many were set aside."""
        kept = []
        aside = 0
        for m in mutants:
            mid = id_of(m)
            if m.kind == "control":
                kept.append(m)
            elif self.only is not None:
                if (key := self.key(mid, symbol)) in self.only:
                    self.found.add(key)
                    kept.append(m)
            elif self.percent is not None and held(mid, self.percent):
                self.ids.add(mid)
                self.digests.add(digest_of(m))
                aside += 1
            else:
                kept.append(m)
        return kept, aside

    def key(self, mid: str, symbol: str):
        return mid

    def end(self, result: dict) -> None:
        if self.ids:
            result["held_out"] = {"percent": self.percent, "mutants": len(self.ids)}
        if self.only is not None:
            result["only_held_out"] = {"mutants": len(self.found), "gone": len(self.only - self.found)}


def held(mid: str, percent: float) -> bool:
    return int(hashlib.sha256(f"hold out {mid}".encode()).hexdigest()[:8], 16) / 2**32 * 100 < percent


def lines(res: dict) -> list[str]:
    out = []
    if h := res.get("held_out"):
        one = h["mutants"] == 1
        out.append(f"Held out: {h['mutants']} mutant{'' if one else 's'} ({h['percent']:g}%) did not run, and nothing else is said "
                   f"about {'it' if one else 'them'}." + (f" Once the new tests are written: srcly mutate --held-out {res['run']['id']}"
                                                         if "run" in res else ""))
    if h := res.get("only_held_out"):
        gone = f"; {h['gone']} more are no longer in the code" if h["gone"] else ""
        out.append(f"Only the {h['mutants']} mutants that --hold-out set aside{gone}. Compare with the listed ones: when those are "
                   "killed now and these still survive, the new tests fit the list, not the code.")
    return out
