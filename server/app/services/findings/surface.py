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
from pathlib import Path, PurePosixPath
import os
from typing import TYPE_CHECKING, Any, Optional, Sequence

from app.services.findings import listing, stakes
from app.services.findings.model import Finding, FindingsResult
from app.services.findings.tools import Tool

if TYPE_CHECKING:
    from app.services.dataflow.facts import FactsReport

Skipped = Sequence[tuple[str, str, str]]
# The scan tree's files (absolute paths), when known: a finding counts only on these, as the tree counts it.
Files = Optional[frozenset[str]]
DATAFLOW_TOOL = "data flow"


def every(result: FindingsResult, flow: "Optional[FactsReport]" = None) -> list[Finding]:
    """The checks' findings, then the saved data-flow findings for these very files (none when not ``ok``)."""
    from app.services.dataflow.facts import LISTED

    if flow is None or flow.status != "ok" or flow.result is None:
        return list(result.findings)
    return [
        *result.findings,
        *(
            Finding(path=os.path.join(flow.root, d.file), line=d.line, end_line=d.endLine, column=d.column,
                    rule=d.rule, message=d.message, severity="warning", tool=DATAFLOW_TOOL)
            for d in flow.result.findings
            if d.rule in LISTED
        ),
    ]


def rel(root: Path, path: str) -> Optional[str]:
    """``path`` relative to ``root`` (posix), or ``None`` when it is outside it."""
    p = Path(path)
    return p.relative_to(root).as_posix() if p.is_relative_to(root) else None


def under(path: Optional[str], at: str) -> bool:
    """Whether the relative ``path`` is ``at`` or inside it, by path components: ``app-old`` is not under ``app``."""
    if path is None:
        return False
    return not at or PurePosixPath(path).is_relative_to(PurePosixPath(at))


def places(root: Path, f: Finding, files: Files = None) -> list[tuple[Optional[str], int]]:
    """
    Every place a finding names, relative to ``root``: its own line, then each site. ``None`` for a place outside
    the root, or not among the scan's ``files`` (a git-ignored file a checker read): the tree has no node there.
    """
    def at(path: str) -> Optional[str]:
        return rel(root, path) if files is None or path in files else None

    return [(at(f.path), f.line), *((at(s["path"]), s["line"]) for s in f.sites)]


def holders(here: list[tuple[Optional[str], int]]) -> set[str]:
    """
    Every file a finding names inside the root and every folder above one (``""`` is the root): the places it
    counts in, once each. The view's scope, its per-folder counts and the Explorer's rule column all read this.
    """
    out: set[str] = set()
    for path, _ in here:
        if path is not None:
            p = PurePosixPath(path)
            out.update({path, "", *(q.as_posix() for q in p.parents if q.as_posix() != ".")})
    return out


def in_scope(root: Path, f: Finding, at: str, files: Files = None) -> bool:
    """
    A finding is in a folder when its own file or any of its sites is a scanned file there: the folders the tree
    counts it in. At the root every finding is listed; one that names no scanned file is ``outside``.
    """
    return not at or at in holders(places(root, f, files))


def children(held: set[str], at: str) -> list[str]:
    """The entries directly inside ``at`` (folders or files) among ``held``, sorted."""
    depth = len(PurePosixPath(at).parts) if at else 0
    return sorted({PurePosixPath(h).parts[depth] for h in held if h != at and under(h, at)})


def counts(
    root: Path, result: FindingsResult, rule: str = "", level: str = "", flow: "Optional[FactsReport]" = None, files: Files = None
) -> dict[str, int]:
    """
    How many of the rows the view lists (of ``rule`` and ``level`` when given) each file and folder holds, each
    finding once per folder.
    """
    out: Counter[str] = Counter()
    for f in every(result, flow):
        if (rule and f.rule != rule) or (level and stakes.of(f) != level):
            continue
        out.update(holders(places(root, f, files)))
    return dict(out)


def rows(root: Path, result: FindingsResult, at: str = "", flow: "Optional[FactsReport]" = None, files: Files = None) -> list[dict[str, Any]]:
    """
    The ranked rows of the findings in ``at`` (relative to ``root``; ``""`` is the whole scan). A row's ``id`` is
    its index in ``every(result, flow)``: the checks' findings first, so their ids do not move with data flow.
    """
    found = every(result, flow)
    picked = [i for i, f in enumerate(found) if in_scope(root, f, at, files)]
    out = []
    for row in listing.ranked(root, [found[i] for i in picked]):
        i = picked[row["id"]]
        f = found[i]
        here = places(root, f, files)
        # A click opens the finding's own line when it is in scope, else its first site that is.
        target = next(((p, line) for p, line in here if p is not None and under(p, at)), None)
        out.append(
            {
                **row,
                "id": i,
                "source": "checks" if i < len(result.findings) else "dataflow",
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


def payload(
    root: Path,
    result: FindingsResult,
    tools: Sequence[Tool],
    skipped: Skipped = (),
    at: str = "",
    flow: "Optional[FactsReport]" = None,
    files: Files = None,
) -> dict[str, Any]:
    """
    The Findings view's whole answer for one scan and folder: status, the checks that ran, the rules (one
    entry per rule and stakes level, with ``listing.build``'s status for the rule), the ranked rows, and the
    data-flow source's state (``ok`` with its subtotal, or N/A naming why: never run, or older source).
    """
    checks = [t.summary() for t in result.tools]
    dataflow = {"status": flow.status if flow else "na", "reason": flow.reason if flow else "", "total": None}
    if result.status != "ok":
        return {"status": result.status, "reason": result.reason or "", "at": at, "total": None, "complete": False,
                "outside": 0, "levels": {}, "checks": checks, "not_checked": [], "dataflow": dataflow, "rules": [], "rows": []}
    found = rows(root, result, at, flow, files)
    if dataflow["status"] == "ok":
        dataflow["total"] = sum(r["source"] == "dataflow" and not r["outside"] for r in found)
    built = listing.build(root, result, tools, (), skipped)
    by_rule = {e["rule"]: e for e in built["rules"]}
    counts = Counter((r["rule"], r["stakes"], r["source"]) for r in found)
    rules = []
    for (rule, level, source), n in sorted(counts.items(), key=lambda kv: (stakes.LEVELS.index(kv[0][1]), stakes.rule_key(kv[0][0]))):
        e = by_rule.get(rule, {})
        rules.append({"rule": rule, "stakes": level, "source": source, "count": n, "status": e.get("status", "ran"), "reason": e.get("reason", "")})
    return {
        "status": "ok",
        "reason": "",
        "at": at,
        # The checks' findings found here (the tree's count); ``dataflow.total`` is beside it. ``complete`` says
        # whether every checker that could report one ran in full.
        "total": sum(r["source"] == "checks" and not r["outside"] for r in found),
        "complete": built["status"] == "ran",
        # The checks' findings listed here that name no scanned file (a git-ignored file in a tsconfig, a file
        # outside the root): in no folder of the tree, so not in ``total``; named beside it, never dropped.
        "outside": sum(r["source"] == "checks" and r["outside"] for r in found),
        "levels": dict(Counter(r["stakes"] for r in found)),
        "checks": checks,
        "not_checked": built["not_checked"],
        "dataflow": dataflow,
        "rules": rules,
        "rows": found,
    }
