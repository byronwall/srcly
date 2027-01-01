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
import shlex
from collections import Counter
from pathlib import Path
from typing import Optional, Sequence

from app.services import srcly_config
from app.services.findings import boundaries, property_targets, rules as rule_switch, stakes
from app.services.findings.model import Finding, FindingsResult, RuleStatus, ToolRun, family
from app.services.findings.projection import Projection
from app.services.findings.runner import collect, plan_tools
from app.services.findings.tools import Tool, run as run_tool

TIERS = ("high", "medium", "low")


def _no_ts_code(rule: str) -> bool:
    """``TS23222``: a tsc-style code that srcly's TypeScript does not have, so a clean tsc says nothing about it."""
    from app.services.findings.typescript import diagnostic_codes

    codes = diagnostic_codes()
    return family(rule) == "tsc" and codes is not None and rule not in codes


def _unknown_code(rule: str, counted: bool) -> bool:
    """A wanted rule with no finding that no tool knows: a misspelling, unless its tool's count already says why.
    A tsc code is checked against TypeScript's own table when srcly has it."""
    from app.services.findings.typescript import diagnostic_codes

    fam = family(rule)
    if fam == "tsc" and diagnostic_codes() is not None:
        return _no_ts_code(rule)
    return fam == "eslint" or counted




Blocker = tuple[RuleStatus, str]
"""One reason a count is not complete, with the status it gives the rule."""


def _blockers(
    rule: Optional[str], tools: Sequence[Tool], runs: dict[str, ToolRun], reporters: set[str],
    view: Optional[Projection] = None,
) -> tuple[list[Blocker], bool]:
    """
    Why the count for ``rule`` (``None``: all rules) is not complete, empty
    when it is; and whether a checker that could report it ran and checked
    it, so the count is partial, not N/A. ``reporters``: the tools that found
    something for ``rule``.
    """
    if rule is None:
        checkers, name, owners, fam = list(tools), "checker", [], None
    else:
        owners = [t for t in tools if rule in t.rules]
        fam = None if owners else family(rule)
        if owners and all(t.tool == "ast-grep" for t in owners):
            # An ast-grep id is the project's choice: the tool that names rules this way (an id `F401` is also
            # ruff's) may report it too, so its failure blocks it.
            fam = family(rule)
        checkers = [t for t in tools if t in owners or t.tool == fam or t.id in reporters]
        name = " or ".join(t.label for t in owners) or f"{fam} run"
    why: list[Blocker] = [(runs[t.id].outcome, runs[t.id].reason) for t in checkers if not runs[t.id].ok]
    why += [
        ("incomplete", f"{runs[t.id].label}: {reason}")
        for t in checkers
        for name, reason in runs[t.id].unchecked.items()
        if rule in (None, name)
    ]
    why += [("incomplete", f"{runs[t.id].label}: {_unread(runs[t.id].unread)}") for t in checkers if runs[t.id].ok and runs[t.id].unread]
    counted = any(runs[t.id].ok and rule not in runs[t.id].unchecked for t in checkers)
    partial = bool(why) and counted
    # ``files`` is None when a tool does not say what it checked. An idle rule's checker checked other rules' files only.
    if not why and not any(runs[t.id].files != [] and rule not in runs[t.id].idle for t in checkers):
        reads = f" (it reads {property_targets.READS})" if rule == property_targets.RULE else ""
        why = [("not-applicable", f"no {name} checked a file{reads}")]
    if not why and rule is not None and not reporters and not owners and fam == "tsc" and _no_ts_code(rule):
        why = [("unknown", f"{rule} is not a TypeScript diagnostic code: check the spelling")]
    elif view is not None:
        # The projection's root cell decides, as the Findings view and the Explorer column show it: N/A where no
        # file here ran the rule (off by config, no checker, not run), partial where the count is a lower bound
        # (the rule did not run on every file, or a checker failed, was skipped or could not read one).
        cell = view.cell(rule or "")
        if cell["count"] is None:
            partial = False
            if not why:
                why = [("not-applicable" if cell["state"] in ("off", "none") else "unknown", cell["reason"])]
        elif cell["state"] == "partial":
            why, partial = why or [("incomplete", cell["reason"])], True
    return why, partial


def _unread(unread: dict[str, str]) -> str:
    """
    The files by reason, the largest group first:
    ``could not check 5 files: 4 outside every tsconfig (a.js, b.js, c.js, …), d.ts (permission denied)``.
    """
    groups: dict[str, list[str]] = {}
    for path, why in sorted(unread.items()):
        groups.setdefault(why, []).append(Path(path).name)
    ordered = sorted(groups.items(), key=lambda g: -len(g[1]))
    parts = [
        f"{names[0]} ({why})" if len(names) == 1 else f"{len(names)} {why} ({', '.join(names[:3])}{', …' if len(names) > 3 else ''})"
        for why, names in ordered[:3]
    ]
    rest = sum(len(names) for _, names in ordered[3:])
    more = f" and {rest} more" if rest else ""
    return f"could not check {len(unread)} file{'s' if len(unread) != 1 else ''}: {', '.join(parts)}{more}"


def _status(blocked: list[tuple[list[Blocker], bool]]) -> RuleStatus:
    """One status for a count from its rules' blockers: ``ran`` only when nothing blocked it."""
    reasons = [b for found, _ in blocked for b in found]
    # A rule with no file to check adds nothing to a total that other rules counted in full.
    if not reasons or (len(blocked) > 1 and all(k == "not-applicable" for k, _ in reasons) and any(not found for found, _ in blocked)):
        return "ran"
    if any(p or not found for found, p in blocked):
        return "partial"
    kinds = {kind for kind, _ in reasons}
    return kinds.pop() if len(kinds) == 1 else "incomplete"


def ranked(root: Path, findings: Sequence[Finding], wanted: Sequence[str] = ()) -> list[dict]:
    """
    One row per finding (of the ``wanted`` rules; every rule when empty), in
    rank order (``stakes.rank_key``). Paths are relative to ``root``; ``id`` is
    the finding's index in ``findings``. The report, ``srcly explain`` and the
    Findings view list these same rows.
    """
    rows = []
    for i, f in enumerate(findings):
        if wanted and f.rule not in wanted:
            continue
        path = Path(f.path)
        rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else f.path
        rows.append(
            {
                # The finding's place in ``findings``: two findings on one line stay two rows.
                "id": i,
                "path": rel,
                "line": f.line,
                "column": f.column,
                "rule": f.rule,
                "severity": f.severity,
                "tool": f.tool,
                "message": " ".join(f.message.split()),
                "confidence": f.confidence,
                "why": f.why,
                "stakes": stakes.of(f),
                "pushed_down": stakes.pushed_down(rel, root),
            }
        )
    rows.sort(key=stakes.rank_key)
    return rows


def build(
    root: Path, result: FindingsResult, tools: Sequence[Tool], rules: Sequence[str] = ()
) -> dict:
    """The payload both formats print. Paths are relative to ``root``."""
    runs = {r.id: r for r in result.tools}
    wanted = list(dict.fromkeys(rules))
    rows = ranked(root, result.findings, wanted)
    found = Counter(row["rule"] for row in rows)
    tiers: dict[str, Counter] = {}
    for row in rows:
        tiers.setdefault(row["rule"], Counter())[row["confidence"]] += 1

    reporters: dict[str, set[str]] = {}
    for row in rows:
        reporters.setdefault(row["rule"], set()).add(row["tool"])

    # The project checkers' files under the root: the projection the CLI's rule status reads.
    view = Projection(root, result, None, frozenset(f for t in result.tools if t.files for f in t.files if f.startswith(str(root))))

    def entry(of: Sequence[Optional[str]], n: int) -> dict:
        blocked = [_blockers(rule, tools, runs, reporters.get(rule, set()), view) for rule in of]
        why = list(dict.fromkeys(reason for reasons, _ in blocked for _, reason in reasons))
        status = _status(blocked)
        # A number only when the status is `ran`: every other status names why.
        return {"count": n if status == "ran" else None, "found": n, "status": status, "partial": status == "partial", "reason": "" if status == "ran" else "; ".join(why)}

    # A skipped srcly checker's rules are still known (its plan keeps them): their count is N/A, not a misspelling.
    known = sorted({r for t in tools for r in t.rules})
    per_rule = [
        {"rule": rule, **entry([rule], found[rule]), "confidence": {t: tiers.get(rule, Counter())[t] for t in TIERS}}
        for rule in wanted or sorted(found, key=stakes.rule_key)
    ]
    # A rule that is off is known: its row says why, and every full listing names it with the way to turn it on.
    turned_off = srcly_config.load(root).off
    off = {r: why for r, why in rule_switch.switched_off(root).items() if r in turned_off or r not in known}
    known = [r for r in known if r not in off]
    unconfigured = off.keys() & set(wanted)
    for e in per_rule:
        if e["rule"] in unconfigured:
            e.update(count=None, partial=False, status="not-applicable", reason=off[e["rule"]])
    counted = {e["rule"] for e in per_rule if e["count"] is not None}
    return {
        "root": str(root),
        "filter": wanted,
        # The total over the wanted rules (all rules without a filter).
        **entry(wanted or [None], len(rows)),
        "rules": per_rule,
        # A misspelled rule would otherwise read as a clean 0. A tsc or ruff code (F401) whose tool did not run
        # needs no note: its count already says why it is N/A.
        "unknown_rules": [r for r in wanted if r not in known and r not in unconfigured and not found[r] and _unknown_code(r, r in counted)],
        "known_rules": known,
        # Rules that check nothing here, with why and how to turn them on.
        "off": [{"rule": rule, "reason": why} for rule, why in off.items() if not wanted],
        "config_errors": [e for e in srcly_config.load(root).errors if "[rules]" in e or "valid TOML" in e],
        # Findings per stakes level. A finding's own stakes win over its rule's, so a rule may count in two levels.
        "levels": dict(Counter(row["stakes"] for row in rows)),
        # Ranked: stakes, confidence, the rule's place in stakes.RULES, file (``stakes.py``).
        "findings": rows,
        "shown": len(rows),
        "not_checked": [{"checker": r.label, "reason": r.reason} for r in result.tools if not r.ok]
        + [{"checker": r.label, "reason": _unchecked(rule, why)} for r in result.tools if r.ok for rule, why in r.unchecked.items()]
        + [{"checker": r.label, "reason": _unread(r.unread)} for r in result.tools if r.ok and r.unread],
        # Checked in full, with something to know: the count above stands.
        "notes": [{"rule": rule, "note": note} for r in result.tools if r.ok for rule, note in r.notes.items() if not wanted or rule in wanted],
    }


def cut(payload: dict, top: int) -> dict:
    """
    ``payload`` with only its first ``top`` findings to act on
    (``stakes.act_first``, at most ``stakes.per_rule(top)`` per rule unless one
    rule was asked for); ``shown`` says how many, ``more`` how many of each
    rule's findings are left out.
    """
    return {**payload, **pick(payload["findings"], top, top if len(payload["filter"]) == 1 else None)}


def pick(rows: list[dict], n: int, cap: Optional[int] = None) -> dict:
    """
    The first ``n`` of ranked ``rows`` to act on (``stakes.act_first``), at
    most ``cap`` per rule (default ``stakes.per_rule(n)``): ``findings``,
    ``shown``, ``cap``, and ``more``, the rows of each rule left out.
    """
    cap = stakes.per_rule(n) if cap is None else cap
    chosen = stakes.act_first(rows, n, cap)
    shown = Counter(r["rule"] for r in chosen)
    more = {rule: k - shown[rule] for rule, k in Counter(r["rule"] for r in rows).items() if k > shown[rule]}
    return {"findings": chosen, "shown": len(chosen), "cap": cap, "more": more}


def spread(rows: list[dict], n: int) -> list[dict]:
    """
    At least ``n`` of ranked ``rows``, in rank order: each rule's first row,
    then the next rows by rank. One file's list names every rule in it: on
    Visual Notes, 39 tsc errors hid the file's one import cycle.
    """
    firsts = {id(r) for r in {r["rule"]: r for r in reversed(rows)}.values()}
    rest = [r for r in rows if id(r) not in firsts][: max(0, n - len(firsts))]
    chosen = firsts | {id(r) for r in rest}
    return [r for r in rows if id(r) in chosen]


def line(f: dict) -> str:
    """One finding: ``path:line rule [stakes, confidence (why)] message``."""
    why = f" ({f['why']})" if f["why"] else ""
    last = f" (ranked last: {f['pushed_down']})" if f["pushed_down"] else ""
    return f"{f['path']}:{f['line']} {f['rule']} [{f['stakes']}, {f['confidence']}{why}]{last} {f['message']}"


def levels_text(rows: list[dict]) -> str:
    """``3 bug, 40 dead, 97 style``."""
    found = Counter(r["stakes"] for r in rows)
    return ", ".join(f"{found[s]:,} {s}" for s in stakes.LEVELS if found[s])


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

    def tiers(e: dict) -> str:
        return ", ".join(f"{t} {e['confidence'][t]}" for t in TIERS if e["confidence"][t])

    lines = [] if summary else [line(f) for f in payload["findings"]]
    if total is not None and total > len(lines) and not summary:
        shown = Counter(e["stakes"] for e in payload["findings"])
        found = payload["levels"]
        head = [
            f"Act first: {len(lines)} of {total:,} findings, by stakes, then confidence, then file, "
            f"at most {payload['cap']} per rule. Tests, docs and vendored folders rank last."
        ]
        head += [f"- {s} ({stakes.TITLES[s]}): {found[s]:,}, {shown[s]} shown" for s in stakes.LEVELS if found.get(s)]
        lines = head + [""] + lines + ["", *more_lines(payload, total)]
    if lines:
        lines.append("")
    # A rule with no second check has only medium findings: its count line stays as it was.
    lines += [f"{label(e['rule'], e)}: {count(e)}" + (f" ({tiers(e)})" if e["found"] > e["confidence"]["medium"] else "") for e in payload["rules"]]
    if len(payload["filter"]) != 1:
        lines.append(f"{label('Total', payload)}: {count(payload)}")
    lines += [f"Not checked: {t['checker']}: {t['reason']}" for t in payload["not_checked"]]
    lines += [f"Note on {n['rule']}: {n['note']}" for n in payload["notes"]]
    lines += [f"Off: {o['rule']}: {o['reason']}" for o in payload["off"]]
    lines += payload["config_errors"]
    if not payload["filter"]:
        lines.append(f"Turn a rule off: `{rule_switch.command('off', '<rule>', payload['root'])}`. `srcly rules` lists every rule.")
    if payload["unknown_rules"]:
        lines.append(
            f"No finding and not a known rule: {', '.join(payload['unknown_rules'])}. Check the spelling. "
            f"Known rules: {', '.join(payload['known_rules'])}."
        )
    return "\n".join(lines)


def more_lines(payload: dict, total: int) -> list[str]:
    """What a cut list left out: the rules it capped, with their counts, then how to see the rest."""
    shown = Counter(r["rule"] for r in payload["findings"])
    more = payload["more"]
    capped = sorted((rule for rule in more if shown[rule] >= payload["cap"]), key=stakes.rule_key)
    counts = ", ".join(f"{rule} {shown[rule]} of {shown[rule] + more[rule]:,}" for rule in capped)
    lines = [f"Capped at {payload['cap']} per rule: {counts}."] if capped else []
    more = total - len(payload["findings"])
    return lines + [f"{more:,} more: `{_again(payload.get('root'))} --all` lists every finding, `--rule <rule>` one rule, `--top N` the first N."]


def _again(root: Optional[str]) -> str:
    """The command that lists this root again, from any folder: ``srcly findings '/abs/root'``."""
    return f"srcly findings {shlex.quote(root)}" if root else "srcly findings"


REPORT_TOP = 20
"""Rule findings ``report.md`` and ``findings.top.json`` list, as ``srcly findings`` lists them."""


NOT_IN_REPORT = f"{property_targets.RULE}: not run by `srcly report` (it needs the data-flow engine); `srcly findings` runs it"


def _unchecked(rule: str, why: str) -> str:
    """``rule: why``; a boundary reason starts with its own rule's quoted name, so "boundary:" would say it twice."""
    return why if rule == boundaries.RULE else f"{rule}: {why}"


def not_checked(result: FindingsResult) -> list[str]:
    """
    What the report's rule findings lack, ``label: reason``: each checker that
    did not run or ran without checking a rule, and the rule only ``srcly
    findings`` runs. An empty list never reads as "every checker passed" when
    no checker read a file.
    """
    gaps = [f"{t.label}: {t.reason}" for t in result.tools if not t.ok] + [
        f"{t.label}: {_unchecked(rule, why)}" for t in result.tools if t.ok for rule, why in t.unchecked.items()
    ] + [f"{t.label}: {_unread(t.unread)}" for t in result.tools if t.ok and t.unread]
    # ``files`` is None when a tool does not say what it checked.
    if not any(t.files != [] for t in result.tools if t.ok):
        gaps.append("no checker read a file here")
    return gaps + [NOT_IN_REPORT]


def report_section(rows: list[dict], result: Optional[FindingsResult], n: int = REPORT_TOP) -> str:
    """``report.md``'s rule findings: the first ``n`` to act on, by line, what was not checked, and how to see the rest."""
    head = ["## Rule findings", ""]
    if result is None or result.status != "ok":
        reason = result.reason or result.status if result else "checks did not run"
        return "\n".join([*head, f"Not checked: {reason}.", ""])
    missing = not_checked(result)[:-1]
    # A note (a boundary target that matches nothing) leaves the count whole, but a reader of the report must see it too.
    off = srcly_config.load(Path(result.root)).off
    gaps = [f"Not checked: {why}" for why in [*missing, *([] if property_targets.RULE in off else [NOT_IN_REPORT])]] + [
        f"Off in srcly.toml: {', '.join(off)}." for _ in off[:1]
    ] + [
        f"Note on {rule}: {note}" for t in result.tools if t.ok for rule, note in t.notes.items()
    ]
    if not rows:
        found = "No rule findings from the checkers that ran." if missing else "No rule findings: every checker that ran passed."
        return "\n".join([*head, found, "", *gaps, ""])
    chosen = pick(rows, n)
    rules = len({r["rule"] for r in rows})
    partial = f" from the checkers that ran ({len(missing)} not checked, below)" if missing else ""
    lines = head + [
        f"{len(rows):,} findings{partial} from {rules} {'rule' if rules == 1 else 'rules'} ({levels_text(rows)}). "
        f"The first {chosen['shown']} to act on, ranked as `srcly findings` ranks them: stakes, then confidence, "
        f"then file, at most {chosen['cap']} per rule. Tests, docs and vendored folders rank last.",
        "",
        "| Rule | Where | Stakes | Finding |",
        "| --- | --- | --- | --- |",
    ]
    for f in chosen["findings"]:
        last = f"; ranked last: {f['pushed_down']}" if f["pushed_down"] else ""
        message = f["message"].replace("|", "\\|")
        lines.append(f"| {f['rule']} | `{f['path']}:{f['line']}` | {f['stakes']}, {f['confidence']}{last} | {message} |")
    if chosen["shown"] < len(rows):
        lines += ["", *more_lines({**chosen, "root": result.root}, len(rows))[:-1]]
        lines.append(f"`{_again(result.root)} --all` lists every finding, `--rule <rule>` one rule.")
    return "\n".join([*lines, "", *gaps, ""])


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
    if (not rules or property_targets.RULE in rules) and property_targets.RULE not in srcly_config.load(root).off:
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
    payload = build(root, result, tools, rules)
    # Setup advice beside the findings: never a finding, so no count, rank or exit code.
    from app.services import packages as pkgs

    payload["advisories"] = pkgs.formatter_advisories([p for p in pkgs.find_packages(root, stop) if Path(stop, p.path).resolve().is_relative_to(root) or root.is_relative_to(Path(stop, p.path).resolve())])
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
    text = render(payload, summary, total if payload["shown"] < total else None)
    if payload["advisories"]:
        text = text.rstrip("\n") + "\n\nSetup advice (not counted):\n" + "".join(f"- {a}\n" for a in payload["advisories"])
    return text
