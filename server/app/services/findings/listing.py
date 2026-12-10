"""``srcly findings``: every finding, one per line, filtered by rule, with a count per rule.

A count is complete only when every checker that could report the rule ran.
When some of them ran and others did not, the count is partial: the number
the checkers that ran found, with the part that did not run named
(``"count": null, "partial": true`` in JSON, so a before/after check never
reads it as complete). When none ran it is N/A with the reason. A ruff or
eslint rule with no finding is N/A too: srcly cannot tell whether the
project's settings switch it on.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Optional, Sequence

from app.services.findings import copied_type_casts, property_targets, stakes, typescript
from app.services.findings.model import FindingsResult, ToolRun
from app.services.findings.runner import collect, plan_tools
from app.services.findings.tools import Tool, run as run_tool

Skipped = Sequence[tuple[str, str, str]]
"""Configured checks that were not planned: (tool, label, reason)."""

TIERS = ("high", "medium", "low")
SKIPPED_RULES = {"srcly-casts": copied_type_casts.RULES}
"""The rules a skipped srcly checker would have reported."""


def _family(rule: str) -> str:
    """The project tool that names rules this way."""
    if re.fullmatch(r"TS\d+", rule):
        return "tsc"
    if re.fullmatch(r"[A-Z]+\d+", rule) or rule in ("syntax", "invalid-syntax"):
        return "ruff"
    return "eslint"


def _blockers(
    rule: Optional[str], tools: Sequence[Tool], runs: dict[str, ToolRun], skipped: Skipped, reporters: set[str]
) -> tuple[list[str], bool]:
    """
    Why the count for ``rule`` (``None``: all rules) is not complete, empty
    when it is; and whether a checker that could report it ran and checked
    it, so the count is partial, not N/A. ``reporters``: the tools that found
    something for ``rule``.
    """
    checkers, left_out, name = list(tools), list(skipped), "checker"
    if rule is not None:
        owners = [t for t in tools if rule in t.rules]
        skipped_owners = [s for s in skipped if rule in SKIPPED_RULES.get(s[0], ())]
        # An ast-grep id is the project's choice, so it may also be an eslint rule's name.
        shared = all(t.tool == "ast-grep" for t in owners)
        family = None if owners or skipped_owners else _family(rule)
        if owners and shared:
            family = "eslint"
        checkers = [t for t in tools if t in owners or t.tool == family or t.id in reporters]
        left_out = [s for s in skipped if s[0] == family or s in skipped_owners]
        name = " or ".join(t.label for t in owners) or f"{family} run"
    why = [runs[t.id].reason for t in checkers if not runs[t.id].ok]
    why += [
        f"{runs[t.id].label}: {reason}"
        for t in checkers
        for name, reason in runs[t.id].unchecked.items()
        if rule in (None, name)
    ]
    why += [f"{label} not run: {reason}" for _, label, reason in left_out]
    counted = any(runs[t.id].ok and rule not in runs[t.id].unchecked for t in checkers)
    partial = bool(why) and counted
    # ``files`` is None when a tool does not say what it checked.
    if not why and not any(runs[t.id].files != [] for t in checkers):
        why = [f"no {name} checked a file"]
    if not why and rule is not None and not reporters and not owners and family != "tsc":
        why = [f"no finding, and srcly cannot tell whether {family} has this rule switched on"]
    return why, partial


def build(
    root: Path, result: FindingsResult, tools: Sequence[Tool], rules: Sequence[str] = (), skipped: Skipped = ()
) -> dict:
    """The payload both formats print. Paths are relative to ``root``."""
    runs = {r.id: r for r in result.tools}
    wanted = list(dict.fromkeys(rules))
    rows = []
    for f in result.findings:
        if wanted and f.rule not in wanted:
            continue
        path = Path(f.path)
        rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else f.path
        rows.append(
            {
                "path": rel,
                "line": f.line,
                "column": f.column,
                "rule": f.rule,
                "severity": f.severity,
                "tool": f.tool,
                "message": " ".join(f.message.split()),
                "confidence": f.confidence,
                "why": f.why,
                "stakes": stakes.level(f.rule),
                "pushed_down": stakes.pushed_down(rel, root),
            }
        )
    rows.sort(key=stakes.rank_key)
    found = Counter(row["rule"] for row in rows)
    tiers: dict[str, Counter] = {}
    for row in rows:
        tiers.setdefault(row["rule"], Counter())[row["confidence"]] += 1

    reporters: dict[str, set[str]] = {}
    for row in rows:
        reporters.setdefault(row["rule"], set()).add(row["tool"])

    def entry(of: Sequence[Optional[str]], n: int) -> dict:
        blocked = [_blockers(rule, tools, runs, skipped, reporters.get(rule, set())) for rule in of]
        why = list(dict.fromkeys(reason for reasons, _ in blocked for reason in reasons))
        # Partial when a checker counted some rule; N/A when none of them counted anything.
        partial = bool(why) and any(p or not reasons for reasons, p in blocked)
        return {"count": None if why else n, "found": n, "partial": partial, "reason": "; ".join(why)}

    # A skipped srcly checker's rules are still known: their count is N/A, not a misspelling.
    known = sorted({r for t in tools for r in t.rules} | {r for s in skipped for r in SKIPPED_RULES.get(s[0], ())})
    per_rule = [
        {"rule": rule, **entry([rule], found[rule]), "confidence": {t: tiers.get(rule, Counter())[t] for t in TIERS}}
        for rule in wanted or sorted(found, key=stakes.rule_key)
    ]
    counted = {e["rule"] for e in per_rule if e["count"] is not None}
    return {
        "root": str(root),
        "filter": wanted,
        # The total over the wanted rules (all rules without a filter).
        **entry(wanted or [None], len(rows)),
        "rules": per_rule,
        # A misspelled rule would otherwise read as a clean 0. A tsc or ruff code (F401) whose tool did not run
        # needs no note: its count already says why it is N/A.
        "unknown_rules": [r for r in wanted if r not in known and not found[r] and (_family(r) == "eslint" or r in counted)],
        "known_rules": known,
        # Ranked: stakes, confidence, the rule's place in stakes.RULES, file (``stakes.py``).
        "findings": rows,
        "shown": len(rows),
        "not_checked": [{"checker": r.label, "reason": r.reason} for r in result.tools if not r.ok]
        + [{"checker": label, "reason": reason} for _, label, reason in skipped]
        + [{"checker": r.label, "reason": f"{rule}: {why}"} for r in result.tools if r.ok for rule, why in r.unchecked.items()],
    }


def cut(payload: dict, top: int) -> dict:
    """``payload`` with only its first ``top`` findings to act on (``stakes.act_first``); ``shown`` says how many."""
    rows = stakes.act_first(payload["findings"], top)
    return {**payload, "findings": rows, "shown": len(rows)}


def render(payload: dict, summary: bool = False, total: Optional[int] = None) -> str:
    """
    One line per finding, then the count per rule. ``summary``: the counts
    only. ``total``: the findings a cut list was taken from; the list then
    opens with the count per stakes level and closes with how to see the rest.
    """
    def count(e: dict) -> str:
        if e["count"] is not None:
            return str(e["count"])
        if e["partial"]:
            return f"{e['found']} (from the checkers that ran; not counted: {e['reason']})"
        return f"N/A ({e['reason']}; {e['found']} found by the checkers that ran)"

    def label(name: str, e: dict) -> str:
        # A partial count is a number too: `Total (partial): N`, so a match on `Total: <number>` cannot read it as complete.
        return f"{name} (partial)" if e["count"] is None and e["partial"] else name

    def finding(f: dict) -> str:
        why = f" ({f['why']})" if f["why"] else ""
        last = f" (ranked last: {f['pushed_down']})" if f["pushed_down"] else ""
        return f"{f['path']}:{f['line']} {f['rule']} [{f['stakes']}, {f['confidence']}{why}]{last} {f['message']}"

    def tiers(e: dict) -> str:
        return ", ".join(f"{t} {e['confidence'][t]}" for t in TIERS if e["confidence"][t])

    lines = [] if summary else [finding(f) for f in payload["findings"]]
    if total is not None and total > len(lines) and not summary:
        levels = Counter(e["stakes"] for e in payload["findings"])
        found: Counter = Counter()
        for e in payload["rules"]:
            found[stakes.level(e["rule"])] += e["found"]
        head = [f"Act first: {len(lines)} of {total:,} findings, by stakes, then confidence, then file. Tests, docs and vendored folders rank last."]
        head += [f"- {s} ({stakes.TITLES[s]}): {found[s]:,}, {levels[s]} shown" for s in stakes.LEVELS if found[s]]
        more = total - len(lines)
        lines = head + [""] + lines + ["", f"{more:,} more: `--all` lists every finding, `--rule <rule>` one rule, `--top N` the first N."]
    if lines:
        lines.append("")
    # A rule with no second check has only medium findings: its count line stays as it was.
    lines += [f"{label(e['rule'], e)}: {count(e)}" + (f" ({tiers(e)})" if e["found"] > e["confidence"]["medium"] else "") for e in payload["rules"]]
    if len(payload["filter"]) != 1:
        lines.append(f"{label('Total', payload)}: {count(payload)}")
    lines += [f"Not checked: {t['checker']}: {t['reason']}" for t in payload["not_checked"]]
    if payload["unknown_rules"]:
        lines.append(
            f"No finding and not a known rule: {', '.join(payload['unknown_rules'])}. Check the spelling. "
            f"Known rules: {', '.join(payload['known_rules'])}."
        )
    return "\n".join(lines)


TEXT_TOP = 20
"""``srcly findings`` text lists this many unless asked for a rule or ``--all``: explorEDA had 1,131 findings."""


def run(
    root: Path,
    rules: Sequence[str] = (),
    fmt: str = "md",
    refresh: bool = False,
    summary: bool = False,
    top: Optional[int] = None,
    every: bool = False,
) -> str:
    """The findings for ``root`` (from the cache ``report`` fills while files are unchanged)."""
    from app.services import cache
    from app.services.analysis import find_repo_root

    root = root.resolve()
    stop = find_repo_root(root if root.is_dir() else root.parent)
    tools = plan_tools(root, stop=stop)
    result = collect(root, fingerprint=cache.fingerprint(root), tools=tools, use_cache=not refresh)
    # Only `srcly findings` starts the data-flow engine for this rule, and only when asked for it or for every rule.
    if not rules or property_targets.RULE in rules:
        # The scan's own dead-code findings: a target only unused code calls is no finding.
        unused = {
            (Path(f.path).relative_to(root).as_posix(), m.group(1) if f.rule == "unused-export" else "*")
            for f in result.findings
            if f.rule in ("unused-export", "unreachable-file") and Path(f.path).is_relative_to(root)
            and (m := re.match(r"`([^`]+)`", f.message) if f.rule == "unused-export" else True)
        }
        props = property_targets.PropertyTargetTool(root, unused=unused)
        props_run, found = run_tool(props)
        findings = sorted([*result.findings, *found], key=lambda f: (f.path, f.line, f.column, f.tool, f.rule))
        result = FindingsResult(root=result.root, status=result.status, reason=result.reason, tools=[*result.tools, props_run], findings=findings)
        tools = [*tools, props]
    skipped = typescript.unscheduled(root, stop) + copied_type_casts.unscheduled(root, stop)
    payload = build(root, result, tools, rules, skipped)
    if summary:
        payload["findings"] = []
    total = len(payload["findings"])
    # JSON keeps every finding unless --top; text shows the first 20 unless --all or --rule.
    if top is None and fmt != "json" and not every and not rules:
        top = TEXT_TOP
    if top is not None and not every and not summary:
        payload = cut(payload, top)
    if fmt == "json":
        return json.dumps(payload, indent=2)
    return render(payload, summary, total if payload["shown"] < total else None)
