"""
``--against <run>``: the mutants of an earlier run, with the tests as they are now.

It is a new run with the earlier one's targets and command, so the earlier record stays as it was. Each mutant is paired
with its earlier row by what it changes and the text of its function (``judgments.key``), so a function that only moved
still compares. What cannot be paired, or has no clear result on both sides, is "not comparable" with the reason; it is
never counted as better or worse.

Nor is a mutant without a verdict (``--no-confirm``): one that only passed in memory may still be caught, so it is not
one that the tests missed. Those of the earlier run and those of this one have a count of their own. A cold run that
``--confirm`` made after the tests or the code changed speaks for the new ones, so it is no "before" either.

The mutants that the earlier run held out run too, but they have no "before", and a look at them would spoil them for
the next round. So ``part`` takes their rows out before anything is judged, probed or reported, and leaves four counts.
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import time
from pathlib import Path

from app.services.mutate import confirm, judgments, resume

CAUGHT = ("killed", "timeout")
UNCLEAR = {"not-run": "did not run", "not-a-kill": "gave no result", "crashed": "crashed for a reason srcly could not pin on the change"}
SHOW = 6  # changed files, functions and lost mutants named in the report; the receipt has them all


def digest(file: str, symbol: str, m, code: dict) -> str:
    """Names a held-out mutant in the run's record, wherever its function moves, and says nothing about it."""
    said = judgments.key({"file": file, "symbol": symbol, "kind": m.kind, "old": m.old, "new": m.new, "code": code})
    return hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]


def state(r: dict) -> str | None:
    """``caught``, ``survived``, or None when the row says neither."""
    if r["outcome"] in CAUGHT or (r["outcome"] == "crashed" and (r.get("crash") or {}).get("cause") == "mutant"):
        return "caught"
    return "survived" if r["outcome"] == "survived" else None


class Against:
    def __init__(self, name: str, here: Path):
        """``name``: a run's ID, or ``last``. The run may be another checkout's: only its record is read."""
        self.old = resume.load(name, here, flag="--against")
        ran = self.old.asked
        self.id = ran["id"]
        self.ids, self.digests = set(ran.get("held") or []), set(ran.get("held_digests") or [])
        self.old.receipts.add(judgments.SHARED)
        # Why no list of files stands for all that the tests read. What srcly does compare still says what changed.
        self.unsure = next((s["unsure"] for s in self.old.states.values() if s.get("unsure")), "")
        self.old.states = {n: {**s, "unsure": ""} for n, s in self.old.states.items()}
        rows = [r for r in self.old.rows.values() if "code" in r]  # none that a later cold run gave (``since``)
        if self.old.rows and not rows:
            raise SystemExit(f"srcly mutate: --against {self.id}: its record does not say which code each mutant was made on (an "
                             "older srcly made it, or --undo); run it again first")
        if not rows:
            raise SystemExit(f"srcly mutate: --against {self.id}: no mutant of that run finished")
        self.rows = rows
        self.proven = self._proven()
        self.found: dict | None = None
        self.unnamed: set[str] = set()  # this run's IDs of the mutants that the earlier one held out

    def asked(self, here: Path) -> tuple[dict, Path]:
        """What the earlier run was asked, and its folder in this checkout."""
        from app.services.mutate.command import git_top

        ran = self.old.asked
        folder = git_top(here) / os.path.relpath(ran["cwd"], ran["top"])
        if not folder.is_dir():
            raise SystemExit(f"srcly mutate: --against {self.id}: that run was made in {os.path.relpath(ran['cwd'], ran['top'])}, which this "
                             "checkout does not have")
        asked = dict(ran["asked"])
        if asked.get("tests"):  # as given, or absolute when that run had them from a flag of its own
            asked["tests"] = [str(folder / os.path.relpath(Path(ran["cwd"]) / t, ran["cwd"])) for t in asked["tests"]]
        return asked, folder

    def _proven(self) -> set[str]:
        try:
            said = [json.loads(line) for line in (self.old.folder / "probes.jsonl").read_text().splitlines()]
        except (OSError, ValueError):
            return set()
        return {p["id"] for p in said if p.get("verdict") in ("proven", "crashed")}

    def hides(self, target, r: dict) -> bool:
        """A mutant that the earlier run held out: nothing but its number and its result's may be said."""
        if r["kind"] == "control" or "code" not in r or not self.ids:
            return False
        hidden = r["id"] in self.ids if not self.digests else _digest(target, r) in self.digests
        if hidden:
            self.unnamed.add(r["id"])
        return hidden

    def part(self, targets, result: dict, state_now: dict, again) -> None:
        """Take the held-out rows out, and pair every other row with its earlier one. ``again`` counts a function's rows anew."""
        held: collections.Counter = collections.Counter()
        before: dict[tuple, list[dict]] = collections.defaultdict(list)
        for r in self.rows:
            before[judgments.key(r)].append(r)
        tally: collections.Counter = collections.Counter()
        unclear: collections.Counter = collections.Counter()
        lost = []
        texts, there = collections.defaultdict(set), {}
        for t in targets:
            at = (t.rel_top, judgments.plain(t.plan.symbol))
            there[at] = there.get(at, True) and "na" in t.result
            texts[at] |= {judgments.place(t.plan, m)["text"] for m in t.ms if m.kind != "control"}
            kept = []
            for r in t.result.get("rows", []):
                if self.hides(t, r):
                    held[state(r) or ("no_verdict" if r["outcome"] in confirm.PUT_OFF else "unclear")] += 1
                    held["weak"] += r.get("strength") == "weak"
                    continue
                kept.append(r)
                if r["kind"] == "control" or "code" not in r:
                    continue
                was = before.get(judgments.key({**r, "file": t.rel_top, "symbol": t.plan.symbol}))
                if not was:
                    tally["new"] += 1
                    continue
                was = was.pop(0)
                r["before"] = was["outcome"]
                then, now = state(was), state(r)
                if r["outcome"] in confirm.PUT_OFF:
                    tally["no_verdict_now"] += 1
                    continue
                if was["outcome"] in confirm.PUT_OFF:
                    tally["no_verdict_then"] += 1
                    tally["no_verdict_then_caught"] += now == "caught"
                    tally["no_verdict_then_survived"] += now == "survived"
                    continue
                if not then or not now:
                    unclear[f"{UNCLEAR.get((r if then else was)['outcome'], 'gave no result')} {'now' if then else 'then'}"] += 1
                    continue
                proven = was["id"] in self.proven
                if then == "survived":
                    kind = "newly_caught" if now == "caught" else "still_survive"
                    tally[kind + "_proven"] += proven
                    if now == "caught":
                        tally["newly_caught_weak"] += r.get("strength") == "weak"
                        tally["newly_caught_no_failure"] += r["outcome"] != "killed"
                else:
                    kind = "caught_both" if now == "caught" else "no_longer_caught"
                    if now == "survived":
                        lost.append({"id": r["id"], "file": t.rel_top, "line": r["line"], "kind": r["kind"], "old": r["old"], "new": r["new"]})
                tally[kind] += 1
            if len(kept) < len(t.result.get("rows", [])):
                t.result["rows"] = kept
                again(t.result)
        changed: collections.Counter = collections.Counter()
        for left in before.values():
            for r in left:
                at = (r["file"], judgments.plain(r["symbol"]))
                if at not in there:
                    unclear["the function is not in this run: it is gone, renamed, or has no result"] += 1
                elif there[at]:
                    unclear["the function is N/A now"] += 1
                elif r["code"]["text"] not in texts[at]:
                    unclear["the code changed since"] += 1
                    changed[f"{at[0]}:{at[1]}"] += 1
                else:
                    unclear["srcly does not make that change now"] += 1
        self.found = {"mutants": len(self.rows),
                      **{k: tally[k] for k in ("newly_caught", "newly_caught_proven", "newly_caught_weak", "newly_caught_no_failure",
                                               "still_survive", "still_survive_proven", "no_longer_caught", "caught_both", "new", "no_verdict_now",
                                               "no_verdict_then", "no_verdict_then_caught", "no_verdict_then_survived")},
                      "not_comparable": dict(unclear), "changed_code": dict(changed), "lost": lost}
        if self.ids:
            self.found["held_out"] = {"set_aside": len(self.ids), **{k: held[k] for k in ("caught", "weak", "survived", "no_verdict", "unclear")}}
        self.found["inputs"] = self._changed(state_now)
        self.found["inputs_unknown"] = self.unsure

    def _changed(self, now: dict) -> list[str] | None:
        """What the tests can read that is not as it was when the earlier verdicts were made."""
        if not self.old.states or not now:
            return None
        self.unsure = self.unsure or now.get("unsure", "")
        now = {**now, "unsure": ""}
        ran = sorted({(r["session"], r.get("runner") == "cold") for r in self.rows})
        return list(dict.fromkeys(x for session, cold in ran for x in self.old._since(session, now, cold)))

    def end(self, result: dict) -> None:
        """The receipt's ``against``. Without a comparison the run ended before it had one."""
        since = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.old.asked["started"]))
        result["against"] = {"run": self.id, "started": since, **(self.found or {"none": "this run has no results to compare"})}


def _digest(target, r: dict) -> str:
    said = judgments.key({**r, "file": target.rel_top, "symbol": target.plan.symbol})
    return hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]


def lines(res: dict, edit) -> list[str]:
    a = res.get("against")
    if not a:
        return []
    out = ["", f"Against {a['run']} ({a['started']}):"]
    if "none" in a:
        return [*out, f"  {a['none']}"]
    what = a["inputs"]
    if what is not None:
        out.append("  Since then: " + (f"{', '.join(what[:SHOW])}{f' and {len(what) - SHOW} more' if len(what) > SHOW else ''}." if what else
                                       "no file that srcly compares has changed." if a["inputs_unknown"] else
                                       "nothing that the tests read has changed."))
    if a["inputs_unknown"]:
        out.append(f"  Something else may have changed too: {a['inputs_unknown']}.")

    def some(n: int, text: str, *more: tuple[int, str]) -> str:
        said = [t.format(n=k) for k, t in more if k]
        return f"  {n} {text}" + (f" ({'; '.join(said)})" if said else "")

    out.append(some(a["newly_caught"], "newly caught", (a["newly_caught_proven"], "{n} had been proven by a probe"),
                    (a["newly_caught_weak"], "{n} weakly: no test checked the result"),
                    (a["newly_caught_no_failure"], "{n} by a timeout or a crash, not by a failing test")))
    out.append(some(a["still_survive"], "still survives" if a["still_survive"] == 1 else "still survive", (a["still_survive_proven"], "{n} had been proven by a probe")))
    lost = a["lost"]
    out.append(some(a["no_longer_caught"], "no longer caught") + (":" if lost else ""))
    out += [f"    {r['file']}:{r['line']} {edit(r)}" for r in lost[:SHOW]]
    if len(lost) > SHOW:
        out.append(f"    and {len(lost) - SHOW} more (against.lost in the receipt)")
    out.append(some(a["caught_both"], "caught both times"))
    if n := a["no_verdict_now"]:
        out.append(f"  {n} {'has' if n == 1 else 'have'} no verdict yet (--no-confirm), so nothing is compared. For "
                   f"{'its cold run' if n == 1 else 'their cold runs'} and a new comparison: srcly mutate --resume {res['run']['id'] if 'run' in res else 'last'}")
    if n := a["no_verdict_then"]:
        out.append(f"  {n} had no verdict in that run (--no-confirm), so nothing is compared: {a['no_verdict_then_caught']} caught now, "
                   f"{a['no_verdict_then_survived']} surviv{'es' if a['no_verdict_then_survived'] == 1 else 'e'}")
    if gone := a["not_comparable"]:
        out.append(f"  {sum(gone.values())} not comparable: " + "; ".join(
            f"{n}, {why}" + (f" ({', '.join(list(a['changed_code'])[:SHOW])})" if why.startswith("the code changed") else "")
            for why, n in sorted(gone.items(), key=lambda x: -x[1])))
    if a["new"]:
        out.append(f"  {a['new']} had no result in that run, so nothing is compared")
    if h := a.get("held_out"):
        ran = h["caught"] + h["survived"] + h["no_verdict"] + h["unclear"]
        out.append(f"  Held out then, and not listed here either: {ran} ran, {h['caught']} caught"
                   + (f" ({h['weak']} weakly)" if h["weak"] else "") + f", {h['survived']} survived"
                   + (f", {h['no_verdict']} without a verdict yet" if h["no_verdict"] else "")
                   + (f", {h['unclear']} gave no clear result" if h["unclear"] else "")
                   + (f"; {h['set_aside'] - ran} did not run or are no longer in the code" if h["set_aside"] > ran else "")
                   + ". When the listed ones are caught now and these are not, the new tests fit the list.")
    return out
