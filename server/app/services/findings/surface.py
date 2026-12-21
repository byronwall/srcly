"""The Findings view: every finding of one scan, ranked as ``srcly findings`` ranks them, scoped to a folder.

The rows are ``listing.ranked`` rows, so the view, the report and the CLI agree on the order. A row adds what
the view needs to act on it: its id in the scan's result, every other site, the place a click opens, and
whether ``srcly fix`` would fix it. The total is the findings found; a check that did not run, or ran without
some files or rules, is named beside it and never read as 0.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any, Optional, Sequence

from app.services.findings import listing, stakes
from app.services.findings.model import Finding, FindingsResult
from app.services.findings.tools import Tool

Skipped = Sequence[tuple[str, str, str]]


def rel(root: Path, path: str) -> Optional[str]:
    """``path`` relative to ``root`` (posix), or ``None`` when it is outside it."""
    p = Path(path)
    return p.relative_to(root).as_posix() if p.is_relative_to(root) else None


def under(path: Optional[str], at: str) -> bool:
    """Whether the relative ``path`` is ``at`` or inside it, by path components: ``app-old`` is not under ``app``."""
    if path is None:
        return False
    return not at or PurePosixPath(path).is_relative_to(PurePosixPath(at))


def places(root: Path, f: Finding) -> list[tuple[Optional[str], int]]:
    """Every place a finding names, relative to ``root`` (``None`` outside it): its own line, then each site."""
    return [(rel(root, f.path), f.line), *((rel(root, s["path"]), s["line"]) for s in f.sites)]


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


def in_scope(root: Path, f: Finding, at: str) -> bool:
    """A finding is in a folder when its own file or any of its sites is. At the root every finding is."""
    return not at or at in holders(places(root, f))


def children(held: set[str], at: str) -> list[str]:
    """The entries directly inside ``at`` (folders or files) among ``held``, sorted."""
    depth = len(PurePosixPath(at).parts) if at else 0
    return sorted({PurePosixPath(h).parts[depth] for h in held if h != at and under(h, at)})


def counts(root: Path, result: FindingsResult, rule: str = "", level: str = "") -> dict[str, int]:
    """How many findings (of ``rule`` and ``level`` when given) each file and folder holds, each counted once."""
    out: Counter[str] = Counter()
    for f in result.findings:
        if (rule and f.rule != rule) or (level and stakes.of(f) != level):
            continue
        out.update(holders(places(root, f)) | {""})
    return dict(out)


def rows(root: Path, result: FindingsResult, at: str = "") -> list[dict[str, Any]]:
    """The ranked rows of the findings in ``at`` (relative to ``root``; ``""`` is the whole scan)."""
    picked = [i for i, f in enumerate(result.findings) if in_scope(root, f, at)]
    out = []
    for row in listing.ranked(root, [result.findings[i] for i in picked]):
        i = picked[row["id"]]
        f = result.findings[i]
        here = places(root, f)
        # A click opens the finding's own line when it is in scope, else its first site that is.
        target = next(((p, line) for p, line in here if p is not None and under(p, at)), None)
        out.append(
            {
                **row,
                "id": i,
                "source": "checks",
                # The message as the rule wrote it, line breaks kept (``ranked`` folds them for one-line output).
                "message": f.message,
                "sites": [{"path": p or s["path"], "line": line, "inside": p is not None} for (p, line), s in zip(here[1:], f.sites)],
                "open": {"path": target[0], "line": target[1]} if target else None,
                # Where it sits one level below ``at``: the view counts a rule per child folder from this, once each.
                "under": children(holders(here), at),
                "has_safe_fix": f.fix is not None and f.confidence == "high",
            }
        )
    return out


def payload(root: Path, result: FindingsResult, tools: Sequence[Tool], skipped: Skipped = (), at: str = "") -> dict[str, Any]:
    """
    The Findings view's whole answer for one scan and folder: status, the checks that ran, the rules (one
    entry per rule and stakes level, with ``listing.build``'s status for the rule), and the ranked rows.
    """
    checks = [t.summary() for t in result.tools]
    if result.status != "ok":
        return {"status": result.status, "reason": result.reason or "", "at": at, "total": None, "complete": False,
                "levels": {}, "checks": checks, "not_checked": [], "rules": [], "rows": []}
    found = rows(root, result, at)
    built = listing.build(root, result, tools, (), skipped)
    by_rule = {e["rule"]: e for e in built["rules"]}
    counts = Counter((r["rule"], r["stakes"]) for r in found)
    rules = []
    for (rule, level), n in sorted(counts.items(), key=lambda kv: (stakes.LEVELS.index(kv[0][1]), stakes.rule_key(kv[0][0]))):
        e = by_rule.get(rule, {})
        rules.append({"rule": rule, "stakes": level, "count": n, "status": e.get("status", "ran"), "reason": e.get("reason", "")})
    return {
        "status": "ok",
        "reason": "",
        "at": at,
        # The findings found here. ``complete`` says whether every checker that could report one ran in full.
        "total": len(found),
        "complete": built["status"] == "ran",
        "levels": dict(Counter(r["stakes"] for r in found)),
        "checks": checks,
        "not_checked": built["not_checked"],
        "rules": rules,
        "rows": found,
    }
