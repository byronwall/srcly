"""
``--no-confirm``: a run that tries each mutant in memory and leaves its cold runs out. ``--confirm``: those cold runs later.

A cold run (a new process, the mutant on disk, every listed test) gives the verdict on each mutant that did not die in
memory. It takes most of the time of a long run. Without it there is no verdict, and two outcomes say so:

- ``unconfirmed``: the tests that reach the mutant passed in memory. A cold run may still kill it, so it is not a
  survivor yet.
- ``needs-cold``: nothing in memory counts. The session could not run the mutant, or it timed out, crashed, or had a
  kill that did not hold up; the row's ``why`` says which, and ``warm`` what the session saw.

Neither is in ``counts.survived`` or ``leads``. ``survived`` keeps its meaning; in such a run it is left to the mutants
that no test reaches. Controls are still confirmed cold: every other answer leans on them.

``--confirm <run>`` is a session of that run's record (as ``--resume``'s is) which plans only the chosen mutants
(``Chosen``), starts no warm session and gives each a cold run. It has a baseline and a control per function of its own,
so its verdicts are for the code as it is now, whatever changed since the run.
"""

from __future__ import annotations

from app.services.mutate import holdout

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


def _rows(result: dict) -> list[tuple[str, dict]]:
    """(function, row) of each mutant of a run."""
    return [(f["symbol"], r) for f in result.get("functions", [result]) for r in f.get("rows", []) if r["kind"] != "control"]


def by_statement(rows: list[tuple[dict, dict]]) -> dict[tuple, list[tuple[dict, dict]]]:
    """
    (function, row) pairs grouped by (file, statement) as the report lists them: the statement of the best lead first,
    what a person said matters before the others, what they judged away after them, and among leads what a probe proved.
    """
    from app.services.mutate import judgments, probe  # they import this module through ``progress``

    groups: dict[tuple, list[tuple[dict, dict]]] = {}
    for _, (f, r) in sorted(enumerate(rows), key=lambda x: (judgments.sunk(x[1][1]), judgments.order(x[1][1]), not x[1][1].get("lead", True), probe.order(x[1][1]), x[1][1].get("rank", 0), x[0])):
        groups.setdefault((f["file"], r.get("statement") or r["line"]), []).append((f, r))
    return groups


def order(result: dict) -> list[list[str]]:
    """The mutants without a verdict, [ID, function] each, as the report lists them: for ``--confirm --top``."""
    rows = [(f, r) for f in result.get("functions", [result]) for r in f.get("rows", []) if r["kind"] != "control"]
    return [[r["id"], f["symbol"]] for outcome in PUT_OFF
            for hits in by_statement([x for x in rows if x[1]["outcome"] == outcome]).values() for f, r in hits]


def finished(result: dict) -> bool:
    """Whether the run got to every mutant it planned. Its record has no row for one that did not run."""
    return not any(r["outcome"] == "not-run" for _, r in _rows(result))


class Chosen(holdout.Holdout):
    """The mutants a ``--confirm`` run plans: of the recorded ones without a verdict, the ones asked for."""

    def __init__(self, old, top: int | None, ids: list[str] | None, needs_cold: bool):
        self.old, self.run = old, old.folder.name
        rows = {k: r["outcome"] for k, r in old.rows.items()}
        left = [k for k, outcome in rows.items() if outcome in PUT_OFF]
        place = {tuple(k): i for i, k in enumerate(old.asked.get("order") or [])}
        left.sort(key=lambda k: (rows[k] != UNCONFIRMED, place.get(k, len(place))))
        if ids:
            known = {i for i, _ in rows}
            if unknown := [i for i in ids if i not in known]:
                raise SystemExit(f"srcly mutate: --id {', '.join(unknown)}: {self.run} has no result for {'it' if len(unknown) == 1 else 'them'}")
            done = [i for i in ids if not any(k[0] == i for k in left)]
            if len(done) == len(ids):
                raise SystemExit("srcly mutate: nothing to confirm: " + "; ".join(
                    f"{i} has its verdict ({next(o for k, o in rows.items() if k[0] == i)})" for i in done))
            left = [k for k in left if k[0] in ids]
        if needs_cold:
            left = [k for k in left if rows[k] == NEEDS_COLD]
        elif top and not ids:
            left = [k for k in left if rows[k] == UNCONFIRMED]
        if not left:
            raise SystemExit(f"srcly mutate: nothing to confirm: {self.run} has no mutant {'in need of a cold run' if needs_cold else 'without a verdict'}"
                             + (" (--needs-cold runs the ones that nothing in memory judged)" if top and not needs_cold
                                and NEEDS_COLD in rows.values() else ""))
        self.keys = left[:top] if top else left
        super().__init__(None, [])
        self.only = set(self.keys)  # (ID, function): two functions may read one constant, and share its mutants
        self.kept: set[tuple[str, str]] = set()  # whose verdict is in the run's record now
        self.ids = set(old.asked.get("held") or [])  # what the run set aside stays recorded
        self.digests = set(old.asked.get("held_digests") or [])

    def key(self, mid: str, symbol: str) -> tuple[str, str]:
        return mid, symbol

    def end(self, result: dict) -> None:
        """The receipt's ``confirmed``: what this session settled, and what the run still has no verdict on."""
        now = {(r["id"], s): r["outcome"] for s, r in _rows(result)}
        ran = [k for k in self.keys if now.get(k, "not-run") != "not-run"]
        settled = [k for k in ran if k in self.kept]
        left = [r["outcome"] for k, r in self.old.rows.items() if r["outcome"] in PUT_OFF and k not in settled]
        result["confirmed"] = {"run": self.run, "chosen": len(self.keys), "settled": len(settled),
                               "unsaved": len(ran) - len(settled), "finished": bool(self.old.asked.get("finished")),
                               "gone": len(self.only - self.found), "changed": self.old.counts["changed"],
                               "left": {UNCONFIRMED: left.count(UNCONFIRMED), "needs_cold": left.count(NEEDS_COLD)}}


def end(result: dict) -> None:
    """The receipt's ``confirmation``: what has no verdict yet. Only for a run that has such mutants."""
    rows = [r for _, r in _rows(result)]
    n = {o: sum(1 for r in rows if r["outcome"] == o) for o in PUT_OFF}
    if any(n.values()):
        result["confirmation"] = {UNCONFIRMED: n[UNCONFIRMED], "needs_cold": n[NEEDS_COLD],
                                  "unconfirmed_leads": sum(1 for r in rows if r["outcome"] == UNCONFIRMED and r.get("lead", True))}


SHOW = 6  # changed inputs named in the report; the receipt has them all


def _left(n: dict) -> str:
    return " and ".join([f"{n[UNCONFIRMED]} unconfirmed"] * bool(n[UNCONFIRMED]) + [f"{n['needs_cold']} in need of a cold run"] * bool(n["needs_cold"]))


def count(c: dict) -> str:
    """The end of the report's count line."""
    return ((f", {c[UNCONFIRMED]} unconfirmed (passed in memory)" if c.get(UNCONFIRMED) else "")
            + (f", {c[NEEDS_COLD]} in need of a cold run" if c.get(NEEDS_COLD) else ""))


def lines(res: dict) -> list[str]:
    """What the report says of the mutants with no verdict, under its counts."""
    if c := res.get("confirmed"):
        out = [f"Cold runs for {c['settled'] + c['unsaved']} of {c['chosen']} chosen mutant{'' if c['chosen'] == 1 else 's'} of {c['run']}; only they are in this report."]
        if c["unsaved"]:
            out.append(f"{c['unsaved']} of these results could not be saved with that run, which still has no verdict there.")
        if c["gone"]:
            out.append(f"{c['gone']} of them {'is' if c['gone'] == 1 else 'are'} no longer in the code where that run had them.")
        if c["changed"]:
            out.append(f"Since that run: {', '.join(c['changed'][:SHOW])}"
                       + (f" and {len(c['changed']) - SHOW} more" if len(c["changed"]) > SHOW else "")
                       + ". These verdicts are for the code and the tests as they are now, not as that run had them.")
        if sum(c["left"].values()):
            out.append(f"Still without a verdict there: {_left(c['left'])}. Next: srcly mutate --confirm {c['run']}")
        elif not c["finished"]:
            out.append(f"Every result of that run has its verdict now, but it stopped before all its mutants ran. Next: srcly mutate --resume {c['run']}")
        else:
            out.append(f"Every mutant of that run has its verdict now: srcly mutate --resume {c['run']} prints them all.")
        return out
    c = res.get("confirmation")
    if not c:
        return []
    n = c[UNCONFIRMED] + c["needs_cold"]
    return [f"No verdict yet on {n} mutant{'' if n == 1 else 's'}: the cold runs were left out (--no-confirm). "
            f"{'It is' if n == 1 else 'They are'} not counted as survived."
            + (f" Confirm the first ones with: srcly mutate --confirm {res['run']['id']}{' --top 20' if c[UNCONFIRMED] else ''}" if "run" in res else "")]
