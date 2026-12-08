"""``srcly fix``: apply the safe fixes that findings carry.

A fix is byte-offset text edits into one file, or the deletion of the file.
Edits are applied from the end of the file backwards; a fix whose edits
overlap an earlier fix in the same file is skipped and reported. Deleting a
file happens only when the caller asks for its rule by name.

Only ``high`` confidence findings are fixed: the rule and a second check
agree (``confidence.py``). The rest are counted and left, with why.
"""

from __future__ import annotations

import difflib
from collections import Counter
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from app.services.findings.model import Finding

# Rules whose findings can carry an edit. A finding of one with no edit needs a manual change.
EDIT_RULES = frozenset({"export-used-in-file-only", "solid-returned-cleanup"})
DELETE_RULES = frozenset({"unreachable-file"})
"""Rules whose fix deletes a file: only applied when named with ``--rule``."""


def fix_tools(root: Path):
    """The tools whose findings carry fixes."""
    from app.services.findings.reachability import ReachabilityTool
    from app.services.findings.solid import SolidTool

    return [ReachabilityTool(root), SolidTool(root)]


@dataclass
class FixPlan:
    """What ``srcly fix`` would do."""

    changed: dict[str, bytes] = field(default_factory=dict)
    """Path → new content."""
    original: dict[str, bytes] = field(default_factory=dict)
    """Path → the bytes the plan read: each changed file, and each deleted one."""
    deleted: list[str] = field(default_factory=list)
    applied: list[Finding] = field(default_factory=list)
    skipped: list[tuple[Finding, str]] = field(default_factory=list)
    held: list[Finding] = field(default_factory=list)
    """Delete fixes left out because their rule was not named."""
    unsure: list[Finding] = field(default_factory=list)
    """Fixes left out because their finding is not ``high`` confidence."""


def plan(findings: Iterable[Finding], rules: Optional[set[str]] = None) -> FixPlan:
    out = FixPlan()
    by_file: dict[str, list[Finding]] = {}
    for f in findings:
        if f.fix is None or (rules and f.rule not in rules):
            continue
        if f.confidence != "high":
            out.unsure.append(f)
            continue
        if f.fix.get("delete"):
            if not rules or f.rule not in rules or f.rule not in DELETE_RULES:
                out.held.append(f)
                continue
            try:
                out.original[f.path] = Path(f.path).read_bytes()
            except OSError as exc:
                out.skipped.append((f, f"could not read: {exc}"))
                continue
            out.deleted.append(f.path)
            out.applied.append(f)
            continue
        by_file.setdefault(f.path, []).append(f)

    for path, fs in sorted(by_file.items()):
        if path in out.deleted:
            continue
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            out.skipped.extend((f, f"could not read: {exc}") for f in fs)
            continue
        taken: list[tuple[int, int]] = []
        edits: dict[tuple[int, int, str], None] = {}
        for f in sorted(fs, key=lambda f: (f.line, f.column)):
            own = [(e["start"], e["end"], e["text"]) for e in f.fix["edits"] if (e["start"], e["end"], e["text"]) not in edits]
            # Same edit as an earlier fix (the shared import) is fine; any other touch is not.
            if any(s < te and ts < e or s == ts for s, e, _ in own for ts, te in taken):
                out.skipped.append((f, "overlaps another fix; run `srcly fix` again"))
                continue
            for s, e, text in own:
                edits[(s, e, text)] = None
                taken.append((s, e))
            out.applied.append(f)
        new = data
        for s, e, text in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True):
            new = new[:s] + text.encode("utf-8") + new[e:]
        if new != data:
            out.original[path] = data
            out.changed[path] = new
    return out


def diff(fix_plan: FixPlan, root: Path) -> str:
    chunks: list[str] = []

    def rel(p: str) -> str:
        try:
            return Path(p).relative_to(root).as_posix()
        except ValueError:
            return p

    for path, new in sorted(fix_plan.changed.items()):
        old = fix_plan.original[path].decode("utf-8", "replace").splitlines(keepends=True)
        chunks.extend(difflib.unified_diff(old, new.decode("utf-8", "replace").splitlines(keepends=True), f"a/{rel(path)}", f"b/{rel(path)}"))
    for path in sorted(fix_plan.deleted):
        try:
            old = Path(path).read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        except OSError:
            old = []
        chunks.extend(difflib.unified_diff(old, [], f"a/{rel(path)}", "/dev/null"))
    return "".join(c if c.endswith("\n") else c + "\n" for c in chunks)


def write(fix_plan: FixPlan) -> None:
    for path, new in fix_plan.changed.items():
        Path(path).write_bytes(new)
    for path in fix_plan.deleted:
        os.remove(path)


def run(root: Path, rules: Optional[set[str]] = None, apply: bool = False, verify: bool = False) -> str:
    """Plan the fixes for ``root``, verify them when ``verify``, write them when ``apply``, and return what to print."""
    from app.services.findings.runner import run_tools

    root = root.resolve()
    result = run_tools(root, fix_tools(root))
    failed = [t.reason for t in result.tools if not t.ok]
    fix_plan = plan(result.findings, rules)
    checked = None
    if verify and fix_plan.applied:
        checked, fix_plan = verified_plan(root, fix_plan, rules)
    lines = [diff(fix_plan, root)] if not apply else []
    if apply:
        write(fix_plan)
    files = len(fix_plan.changed) + len(fix_plan.deleted)
    verb = "Applied" if apply else "Would apply"
    lines.append(f"{verb} {len(fix_plan.applied)} fixes in {files} files.")
    for f, why in fix_plan.skipped:
        lines.append(f"Skipped {f.rule} at {Path(f.path).relative_to(root).as_posix()}:{f.line}: {why}")
    # A finding of a rule that has fixes, with no fix of its own: say so, or the count reads as complete.
    manual = [f for f in result.findings if f.fix is None and f.rule in EDIT_RULES and (not rules or f.rule in rules)]
    if manual:
        lines.append(f"{len(manual)} findings of these rules have no safe automatic fix; edit them by hand:")
        lines += [f"  {Path(f.path).relative_to(root).as_posix()}:{f.line} {f.rule} {f.message}" for f in manual]
    if fix_plan.unsure:
        lines.append(f"Skipped {len(fix_plan.unsure)} fixes that are not high confidence (srcly fix acts only on high):")
        groups = Counter((f.rule, f.confidence) for f in fix_plan.unsure)
        for (rule, tier), n in sorted(groups.items()):
            first = next(f for f in fix_plan.unsure if (f.rule, f.confidence) == (rule, tier))
            lines.append(f"  {rule}: {n} {tier}, such as {Path(first.path).relative_to(root).as_posix()}:{first.line}: {first.why or 'no second check for this rule yet'}")
    if fix_plan.held:
        lines.append(
            f"{len(fix_plan.held)} unreachable files can be deleted: check them, then run "
            "`srcly fix --rule unreachable-file --write`."
        )
    if checked is not None:
        lines += verify_lines(checked, root)
    lines.extend(f"Not checked: {reason}" for reason in failed)
    if not apply and fix_plan.applied:
        lines.append("Run again with --write to apply.")
    if apply and fix_plan.applied:
        lines.append(
            "Run `srcly findings --refresh` again: a removed export or file can leave more dead code behind it. "
            "srcly does not reformat; run the project's formatter on the changed files."
        )
    return "\n".join(line for line in lines if line)


def verified_plan(root: Path, fix_plan: FixPlan, rules: Optional[set[str]]):
    """Run the repo's checks on ``fix_plan`` in a scratch copy; return the outcome and the plan of the fixes kept."""
    from app.services.findings import verify

    outcome = verify.run(root, fix_plan.applied, lambda fs: plan(fs, rules))
    kept = plan(outcome.kept, rules)
    kept.skipped, kept.held, kept.unsure = fix_plan.skipped, fix_plan.held, fix_plan.unsure
    # What --write writes must be what was verified: every file still holds the bytes verification started from.
    for path in [*kept.changed, *kept.deleted]:
        try:
            now = Path(path).read_bytes()
        except OSError:
            now = None
        # The plan's, the verified, the final plan's and the live bytes must all agree.
        if now is None or not now == outcome.original.get(path) == fix_plan.original.get(path) == kept.original.get(path):
            raise SystemExit(f"srcly fix: {path} changed while srcly verified the fixes; srcly wrote nothing. Run it again.")
    return outcome, kept


def verify_lines(outcome, root: Path) -> list[str]:
    def where(f: Finding) -> str:
        name = f.message.split("`")[1] if f.message.count("`") >= 2 else ""
        return f"{Path(f.path).relative_to(root).as_posix()}:{f.line} {f.rule}" + (f" `{name}`" if name else "")

    lines: list[str] = []
    tried = outcome.verified + len(outcome.dropped)
    if tried:
        lines.append(
            f"Verified {outcome.verified} of {tried} fixes with {', '.join(outcome.scripts)} "
            f"({outcome.rounds} rounds, {outcome.secs:.0f} s); dropped {len(outcome.dropped)}"
            + (":" if outcome.dropped else ".")
        )
        lines += [f"  {where(f)}: {why}" for f, why in outcome.dropped]
    for why, fs in outcome.unverified.items():
        shown = ", ".join(where(f) for f in fs[:5]) + (f" and {len(fs) - 5} more" if len(fs) > 5 else "")
        lines.append(f"Unverified {len(fs)} fixes, not applied: {why}: {shown}")
    lines += [f"Verify note: {n}" for n in outcome.notes]
    if outcome.unverified:
        lines.append("Run with --no-verify to apply the unverified fixes too.")
    return lines
