"""
Where the tests of a run over several functions are weakest: a table by function, then the kinds of change that
survive most. Counts only: a share would read as a score, and how many mutants a function has says nothing about it.

A survivor that somebody judged harmless or noise has its own column and does not move a function up the table.
So has a mutant without a verdict (``--no-confirm``): it is no survivor, but its function is not one without survivors.
A function that srcly could not judge (N/A) is not in it: its line above the table says why.
"""

from __future__ import annotations

import collections

from app.services.mutate import confirm, judgments

SHOW = 15  # functions in the report's table; the receipt has them all
KINDS = 6


def table(res: dict) -> dict:
    """
    The receipt's ``weakest``: each function with a survivor or a mutant without a verdict, the weakest first, and each
    kind of change that survived.
    """
    found = []
    ran: dict[str, set] = collections.defaultdict(set)
    survived: dict[str, set] = collections.defaultdict(set)
    clean = 0
    probed = "probe" in res
    for f in res.get("functions", []):
        rows = [r for r in f.get("rows", []) if r["kind"] != "control" and r["outcome"] != "not-run"]
        if "na" in f or not rows:
            continue
        left = [r for r in rows if r["outcome"] == "survived"]
        unsaid = [r for r in rows if r["outcome"] in confirm.PUT_OFF]
        for r in rows:
            ran[r["kind"]].add((f["file"], r["id"]))  # two functions may read one constant, and share its mutants
        for r in left:
            survived[r["kind"]].add((f["file"], r["id"]))
        if not left and not unsaid:
            clean += 1
            continue
        # Only the warm pytest session knows which lines the tests run.
        mapped = f.get("selection", res.get("selection")) == "covering tests" and f["file"].endswith(".py")
        found.append({"file": f["file"], "symbol": f["symbol"], "mutants": len(rows), "survivors": len(left), "no_verdict": len(unsaid),
                      "proven": sum(r.get("probe", {}).get("verdict") in ("proven", "crashed") for r in left + unsaid) if probed else None,
                      "no_test_runs_it": sum(r.get("coverage") == "none" for r in left) if mapped else None,
                      "judged_away": sum(judgments.sunk(r) for r in left + unsaid)})
    found.sort(key=lambda f: (-(f["proven"] or 0), -(f["survivors"] + f["no_verdict"] - f["judged_away"]), f["file"]))
    kinds = [{"kind": k, "survivors": len(survived[k]), "mutants": len(ran[k])} for k in survived]
    return {"functions": found, "without_survivor": clean, "kinds": sorted(kinds, key=lambda k: (-k["survivors"], k["kind"]))}


def lines(res: dict) -> list[str]:
    w = res.get("weakest")
    if not w or not w["functions"]:
        return []
    fns = w["functions"]
    columns = [("mutants run", "mutants"), ("survived", "survivors")]
    if any(f["no_verdict"] for f in fns):
        columns.append(("no verdict yet", "no_verdict"))
    if any(f["proven"] is not None for f in fns):
        columns.append(("proven", "proven"))
    if any(f["no_test_runs_it"] is not None for f in fns):
        columns.append(("no test runs the line", "no_test_runs_it"))
    if any(f["judged_away"] for f in fns):
        columns.append(("judged harmless or noise", "judged_away"))
    grid = [["function", *(title for title, _ in columns)]]
    same = collections.Counter((f["file"], judgments.plain(f["symbol"])) for f in fns)
    for f in fns[:SHOW]:
        name = f["symbol"] if same[f["file"], judgments.plain(f["symbol"])] > 1 else judgments.plain(f["symbol"])
        grid.append([f"{f['file']}:{name}", *("not known" if f[k] is None else str(f[k]) for _, k in columns)])
    wide = [max(len(row[i]) for row in grid) for i in range(len(grid[0]))]
    out = ["", "Where the tests are weakest:"]
    out += ["  " + "  ".join([row[0].ljust(wide[0]), *(cell.rjust(n) for cell, n in zip(row[1:], wide[1:]))]) for row in grid]
    rest = []
    if more := len(fns) - SHOW:
        if more > 0:
            rest.append(f"{more} more (weakest in the receipt)")
    if n := w["without_survivor"]:
        rest.append(f"{n} function{'' if n == 1 else 's'} with no survivor")
    if rest:
        out.append(f"  and {', '.join(rest)}")
    kinds = w["kinds"]
    said = [f"{k['kind']} {k['survivors']} (of {k['mutants']} run)" for k in kinds[:KINDS]]
    if kinds:
        out.append("Kinds of change that survived: " + ", ".join(said) + (f" and {len(kinds) - KINDS} more kinds" if len(kinds) > KINDS else "") + ".")
    return out
