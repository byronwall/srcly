"""
Can a ``--probe`` tell good code from bad? It runs on a few changes that the tests catch, each on a line it runs.

A probe that prints little gives every survivor the same output, and "the same output" then says nothing. The tests know
some changes that matter: a probe that notices none of those cannot be trusted to notice a survivor.
"""

from __future__ import annotations

import collections
import hashlib

MOST = 8  # caught changes the probe is tried on
NOTICED = ("proven", "crashed", "timeout")


def pick(targets, unreached, survivors: list) -> list[tuple]:
    """
    ``(target, mutant)`` for up to ``MOST`` changes the tests catch, for the ``survivors`` a run probes: by a test's own
    assertion when srcly knows how the test failed, on a line the probe runs (``unreached`` says why not, else ""), in the
    survivors' functions first, and of as many kinds as there are. The mutants' IDs decide the rest, so the same code gives
    the same ones.
    """
    near = {id(i.target) for i in survivors}
    found = {}
    for t in targets:
        for r in t.result.get("rows", []):
            m = t.by_id.get(r["id"])
            if r["kind"] == "control" or r["outcome"] != "killed" or m is None:
                continue
            clean = [e for e in r.get("evidence") or [] if not e.get("after_failure")]
            if "evidence" in r and not any(e["kind"] == "assert" for e in clean):
                continue
            if not unreached(t, m, r):
                found.setdefault((t.rel_top, r["id"]), (id(t) not in near, hashlib.sha256(r["id"].encode()).hexdigest(), r["kind"], t, m))
    nth: collections.Counter = collections.Counter()
    turns = []
    for far, sha, kind, t, m in sorted(found.values(), key=lambda f: f[:2]):
        turns.append((far, nth[far, kind], sha, t, m))
        nth[far, kind] += 1
    turns.sort(key=lambda f: f[:3])
    return [(t, m) for *_, t, m in turns[: min(MOST, len(survivors) + 2)]]


def result(items: list, known_lines: bool) -> dict:
    """The receipt's ``self_check`` from the probed items."""
    ran = [(i.target, i.mutant, i.rows[0]) for i in items if "probe" in i.rows[0]]
    return {"tried": len(ran), "noticed": sum(1 for _, _, r in ran if r["probe"]["verdict"] in NOTICED), "picked": len(items),
            "on_lines_it_runs": known_lines,
            "mutants": [{"id": r["id"], "file": t.shown, "line": m.line, "kind": m.kind, "verdict": r["probe"]["verdict"],
                         "why": r["probe"]["why"]} for t, m, r in ran]}


def line(check: dict | None) -> list[str]:
    """What the report says of it, right above the survivors."""
    if check is None:
        return []
    n, hit = check["tried"], check["noticed"]
    where = (", on a line it runs" if n == 1 else ", each on a line it runs") if check["on_lines_it_runs"] else ""
    changes = "1 change" if n == 1 else f"{n} changes"
    if not n:
        why = ("the run ended first" if check["picked"] else "no change that the tests catch by an assertion is on a line the probe runs"
               if check["on_lines_it_runs"] else "the tests catch no change by an assertion")
        return [f"Self-check not done: {why}. So nothing shows that this probe can tell good code from bad."]
    if not hit:
        return [f"WARNING: the probe noticed none of {changes} that the tests catch{where}. It cannot tell good code from bad here, so "
                '"same output" below says nothing. Make it print more of what the code returns.']
    return [f"Self-check: the probe noticed {hit} of {changes} that the tests catch{where}."]
