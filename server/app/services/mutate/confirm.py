"""
``--no-confirm``: a run that tries each mutant in memory and leaves its cold runs out.

A cold run (a new process, the mutant on disk, every listed test) gives the verdict on each mutant that did not die in
memory. It takes most of the time of a long run. Without it there is no verdict, and two outcomes say so:

- ``unconfirmed``: the tests that reach the mutant passed in memory. A cold run may still kill it, so it is not a
  survivor yet.
- ``needs-cold``: nothing in memory counts. The session could not run the mutant, or it timed out, crashed, or had a
  kill that did not hold up; the row's ``why`` says which, and ``warm`` what the session saw.

Neither is in ``counts.survived`` or ``leads``. ``survived`` keeps its meaning; in such a run it is left to the mutants
that no test reaches. Controls are still confirmed cold: every other answer leans on them.
"""

from __future__ import annotations

UNCONFIRMED = "unconfirmed"
NEEDS_COLD = "needs-cold"
PUT_OFF = (UNCONFIRMED, NEEDS_COLD)

WARM = {"timeout": "it timed out in memory", "crashed": "it crashed the test process in memory",
        "killed": "it failed a test in memory, but that kill did not hold up"}


TITLE = ("Passed in memory, not confirmed, in {n}: the tests that reach these lines passed. A new process that runs every listed "
         "test may still kill them.")


def put_off(row: dict) -> None:
    """``row`` would run cold now; leave it with what the memory run saw."""
    why = row.pop("went_cold", None)
    if row.get("warm") == "survived":
        row.update(outcome=UNCONFIRMED, why="the tests that reach it passed in memory; no cold run confirmed it")
    else:
        seen = f"it may hang: in memory it was stopped in {row['hung']}" if row.get("hung") else WARM.get(row.get("warm"))
        row.update(outcome=NEEDS_COLD, why=f"{seen}: {why}" if seen and why else seen or why or "no warm runner")
    row.update(failed=[], runner=None)
    row.setdefault("secs", 0.0)
    for k in ("evidence", "strength", "alone"):
        row.pop(k, None)


def end(result: dict) -> None:
    """The receipt's ``confirmation``: what has no verdict yet. Only for a run that has such mutants."""
    rows = [r for f in result.get("functions", [result]) for r in f.get("rows", []) if r["kind"] != "control"]
    n = {o: sum(1 for r in rows if r["outcome"] == o) for o in PUT_OFF}
    if any(n.values()):
        result["confirmation"] = {UNCONFIRMED: n[UNCONFIRMED], "needs_cold": n[NEEDS_COLD],
                                  "unconfirmed_leads": sum(1 for r in rows if r["outcome"] == UNCONFIRMED and r.get("lead", True))}


def count(c: dict) -> str:
    """The end of the report's count line."""
    return ((f", {c[UNCONFIRMED]} unconfirmed (passed in memory)" if c.get(UNCONFIRMED) else "")
            + (f", {c[NEEDS_COLD]} in need of a cold run" if c.get(NEEDS_COLD) else ""))


def lines(res: dict) -> list[str]:
    """What the report says of the mutants with no verdict, under its counts."""
    c = res.get("confirmation")
    if not c:
        return []
    n = c[UNCONFIRMED] + c["needs_cold"]
    return [f"No verdict yet on {n} mutant{'' if n == 1 else 's'}: the cold runs were left out (--no-confirm). "
            f"{'It is' if n == 1 else 'They are'} not counted as survived. srcly mutate --replay <id> runs one cold; the same run without "
            "--no-confirm runs all of them."]
