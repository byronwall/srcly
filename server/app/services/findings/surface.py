"""The Findings view: every finding of one scan, ranked as ``srcly findings`` ranks them, scoped to a folder.

The rows are ``listing.ranked`` rows, so the view, the report and the CLI agree on the order. A row adds what
the view needs to act on it: its id in the scan's result, every other site, the place a click opens, and
whether ``srcly fix`` would fix it. The total is the findings found; a check that did not run, or ran without
some files or rules, is named beside it and never read as 0.

Data-flow findings (the data-flow check's file facts, which the app runs after a scan, or ``srcly report``) are rows of the same
list, ranked with the rest, with their own subtotal: the scan's checks total, which the tree and the tab show,
never moves when a data-flow run lands. Saved facts from older source are hidden and named, never mixed in. Outside writes and I/O sites are facts, not
faults: they are not rows (``facts.LISTED``).
"""

from __future__ import annotations

from collections import Counter
from pathlib import PurePosixPath
from typing import Any, Optional

from app.services.findings import listing, stakes
from app.services.findings.projection import STATUS, Projection, holders

def under(path: Optional[str], at: str) -> bool:
    """Whether the relative ``path`` is ``at`` or inside it, by path components: ``app-old`` is not under ``app``."""
    if path is None:
        return False
    return not at or PurePosixPath(path).is_relative_to(PurePosixPath(at))


def children(held: set[str], at: str) -> list[str]:
    """The entries directly inside ``at`` (folders or files) among ``held``, sorted."""
    depth = len(PurePosixPath(at).parts) if at else 0
    return sorted({PurePosixPath(h).parts[depth] for h in held if h != at and under(h, at)})


def rows(view: Projection, at: str = "") -> list[dict[str, Any]]:
    """
    The ranked rows of the findings in ``at`` (relative to the root; ``""`` is the whole scan). A row's ``id`` is
    its index in ``every(result, flow)``: the checks' findings first, so their ids do not move with data flow.
    """
    root, found = view.root, view.found
    picked = [i for i in range(len(found)) if not at or at in view.held[i]]
    out = []
    for row in listing.ranked(root, [found[i] for i in picked]):
        i = picked[row["id"]]
        f = found[i]
        here = view.places[i]
        # A click opens the finding's own line when it is in scope, else its first site that is.
        target = next(((p, line) for p, line in here if p is not None and under(p, at)), None)
        out.append(
            {
                **row,
                "id": i,
                "source": "checks" if i < len(view.result.findings) else "dataflow",
                # The message as the rule wrote it, line breaks kept (``ranked`` folds them for one-line output).
                "message": f.message,
                "sites": [{"path": p or s["path"], "line": line, "inside": p is not None} for (p, line), s in zip(here[1:], f.sites)],
                "open": {"path": target[0], "line": target[1]} if target else None,
                # Where it sits one level below ``at``: the view counts a rule per child folder from this, once each.
                "under": children(holders(here), at),
                "has_safe_fix": f.fix is not None and f.confidence == "high",
                # Names no scanned file (a git-ignored file a checker read, a file outside the root): listed at the
                # root only, in no folder of the tree and so in no total.
                "outside": not holders(here),
            }
        )
    return out


def payload(view: Projection, at: str = "") -> dict[str, Any]:
    """
    The Findings view's whole answer for one scan and folder: status, the checks that ran, the rules (one entry
    per rule and stakes level, its count and status the projection's cell for the rule at ``at``), the ranked
    rows, and the data-flow source's state (``ok`` with its subtotal, or N/A naming why). ``levels`` has one cell
    per stakes level. Every count and N/A here is a projection cell: the tree and the Explorer's column read the
    same ones.
    """
    from app.services.dataflow.facts import listed as flow_rules

    result, flow = view.result, view.flow
    checks = [t.summary() for t in result.tools]
    dataflow = {"status": flow.status if flow else "na", "reason": flow.reason if flow else "", "total": None, "here": "", "kinds": []}
    if result.status != "ok":
        return {"status": result.status, "reason": result.reason or "", "at": at, "total": None, "here": None, "complete": False,
                "outside": 0, "levels": {}, "checks": checks, "not_checked": [], "dataflow": dataflow, "rules": [], "rows": []}
    found = rows(view, at)
    here = view.cell(at=at)
    if dataflow["status"] == "ok":
        cells = {r: view.cell(r, at=at) for r in flow_rules(flow.root)}
        flowed = next((c for c in cells.values() if c["count"] is not None), next(iter(cells.values()), {"count": None, "reason": "srcly.toml turns every data-flow rule off"}))
        # Every kind data flow can report, with a 0 where it looked and found none, and N/A (null) where it could not.
        dataflow["kinds"] = [{"rule": r, "stakes": stakes.level(r), "count": c["count"], "status": STATUS.get(c["state"], c["state"]), "reason": c["reason"]}
                             for r, c in cells.items()]
        dataflow["total"] = sum(r["source"] == "dataflow" and not r["outside"] for r in found)
        # Data flow ran, but measured no rule in any file here: not a 0.
        dataflow["here"] = "" if flowed["count"] is not None else flowed["reason"]
    # A rule's rows on skipped files are listed beside its count, as ``outside``: in no cell.
    listed = Counter((r["rule"], r["stakes"], r["source"]) for r in found)
    skipped_here = Counter((r["rule"], r["stakes"], r["source"]) for r in found if r["outside"])
    rules = []
    for key, _ in sorted(listed.items(), key=lambda kv: (stakes.LEVELS.index(kv[0][1]), stakes.rule_key(kv[0][0]))):
        rule, level, source = key
        c = view.cell(rule, level, at)
        rules.append({"rule": rule, "stakes": level, "source": source, "count": c["count"], "outside": skipped_here[key],
                      "status": STATUS.get(c["state"], c["state"]), "reason": c["reason"]})
    levels = {level: view.cell(level=level, at=at) for level in stakes.LEVELS}
    gaps = view.gaps()
    return {
        "status": "ok",
        "reason": "",
        "at": at,
        # The checks' findings found here (the tree's cell); ``dataflow.total`` is beside it. ``here``: why the cell
        # is N/A (no checker read a file here), else null. ``partial``: why ``total`` is only a lower bound, else
        # null. ``complete``: every checker ran in full.
        "total": here["count"] or 0,
        "here": here["reason"] if here["count"] is None else None,
        "partial": here["reason"] if here["state"] == "partial" else None,
        "complete": not gaps,
        # The findings listed here, checks' and data flow's, that name no scanned file (a git-ignored file in a
        # tsconfig, a file outside the root): in no folder of the tree, so in no total; named beside it, never dropped.
        "outside": sum(r["outside"] for r in found),
        "levels": {level: {"count": c["count"], "status": STATUS.get(c["state"], c["state"]), "reason": c["reason"]} for level, c in levels.items()},
        "checks": checks,
        "not_checked": gaps,
        "dataflow": dataflow,
        "rules": rules,
        "rows": found,
    }
