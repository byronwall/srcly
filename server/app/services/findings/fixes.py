"""``srcly fix``: apply the safe fixes that findings carry.

A fix is byte-offset text edits into one file. No fix deletes a file: a
framework can load a file with no import, so ``unreachable-file`` is only listed.
Edits are applied from the end of the file backwards; a fix whose edits
overlap an earlier fix in the same file is skipped and reported.

Only ``high`` confidence findings are fixed: the rule and a second check
agree (``confidence.py``). The rest are counted and left, with why.

A fix applies only to the bytes its rule read (``fix["sha256"]``), and the
write changes a file only while it still holds the bytes the plan read: a
save at any point after the findings read a file is never overwritten. The fixes of a run go together, so ``--write`` writes all of them
or, when one file cannot be written, none.
"""

from __future__ import annotations

import difflib
import hashlib
import os
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from app.services import srcly_config
from app.services.findings.model import Finding

# Rules whose findings can carry an edit. A finding of one with no edit needs a manual change.
EDIT_RULES = frozenset({"export-used-in-file-only", "solid-returned-cleanup"})
LISTED_ONLY = "unreachable-file"
LISTED_ONLY_NOTE = (
    "srcly only lists unreachable files, because a framework can load a file with no import: "
    "run `srcly findings --rule unreachable-file` to list them."
)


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
    """Path → the bytes the plan read, for each changed file."""
    applied: list[Finding] = field(default_factory=list)
    skipped: list[tuple[Finding, str]] = field(default_factory=list)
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
        by_file.setdefault(f.path, []).append(f)

    for path, fs in sorted(by_file.items()):
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            out.skipped.extend((f, f"could not read: {exc}") for f in fs)
            continue
        taken: list[tuple[int, int]] = []
        edits: dict[tuple[int, int, str], None] = {}
        for f in sorted(fs, key=lambda f: (f.line, f.column)):
            # The offsets point into the bytes the rule read: in any other bytes they cut the wrong text.
            if not _read_by(f, data):
                out.skipped.append((f, CHANGED))
                continue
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
    return "".join(c if c.endswith("\n") else c + "\n" for c in chunks)


CHANGED = "the file changed after srcly read it; run `srcly fix` again"


def digest(data: bytes) -> str:
    """The ``fix["sha256"]`` of ``data``."""
    return hashlib.sha256(data).hexdigest()


def _read_by(f: Finding, data: bytes) -> bool:
    """Whether ``data`` are the bytes ``f``'s rule read."""
    return f.fix is not None and f.fix.get("sha256") == digest(data)


def write(fix_plan: FixPlan) -> tuple[bool, dict[str, str]]:
    """
    Write the whole plan or none of it: its fixes were planned (and verified) as a set. Return whether it wrote,
    and each file that stopped it or that it left, with why.

    Each file is moved aside and checked first, so a save by name from then on makes a new file, which this never
    touches. An edit is written into the file it moved aside (the same inode), so a write through a handle that
    was open before srcly ran still lands in the file at the path.
    """
    old, new = fix_plan.original, fix_plan.changed
    left: dict[str, str] = {}
    held: dict[str, Path] = {}  # path → its name while srcly holds it
    put: list[str] = []  # edits whose held file srcly wrote, whole or cut short
    wrote = False
    p = ""
    try:
        for p in new:
            if why := _hold(Path(p), old[p], held):
                left[p] = why
        if left:
            return False, left
        for p in new:
            if held[p].read_bytes() != old[p]:  # a write through a handle opened before the move
                left[p] = CHANGED
                return False, left
            put.append(p)
            held[p].write_bytes(new[p])
        # The last check, with nothing visible changed yet: no save by name.
        left.update((p, CHANGED) for p in new if os.path.lexists(p))
        if left:
            return False, left
        wrote = True
        for p in new:
            if _put_back(held[p], Path(p)):
                del held[p]
    except OSError as exc:
        left[p] = f"could not write it: {exc.strerror or exc}"
    finally:
        # Nothing here raises: every held file goes back to its path even when one cannot be restored (#769).
        for q in put if not wrote else ():
            try:
                data = held[q].read_bytes()
                # srcly's bytes, whole or cut short (a full volume); else a handle wrote after srcly did: keep that.
                if data == new[q] or (q in left and data != old[q]):
                    held[q].write_bytes(old[q])
            except OSError as exc:
                left[q] = f"could not write it: {exc.strerror or exc}; {_keep(q, old[q])}"
        for q, aside in held.items():
            try:
                back = _put_back(aside, Path(q))
            except OSError as exc:
                left[q] = f"could not move it back from {aside.name}: {exc.strerror or exc}"
                continue
            if not back:
                # Nothing is lost: the save is at the path, and what srcly held is beside it.
                left[q] = f"a file was saved at its path while srcly held it: srcly left the save as it is and what it held in {aside.name}"
    return wrote, left


def _keep(path: str, data: bytes) -> str:
    """Save ``data``, the bytes srcly could not write back to ``path``, where srcly can; say where."""
    for folder in (None, tempfile.gettempdir()):
        try:
            fd, name = tempfile.mkstemp(prefix=f".{Path(path).name}.srcly-fix-", suffix=".orig", dir=folder or Path(path).parent)
            with os.fdopen(fd, "wb") as out:
                out.write(data)
            return f"its old bytes are in {name}."
        except OSError:
            continue
    return "srcly could not save its old bytes anywhere: restore it with git."


def _hold(path: Path, old: bytes, held: dict[str, Path]) -> Optional[str]:
    """Move ``path`` aside into ``held`` and check that it still holds ``old``; else return why not."""
    aside = path.with_name(f".{path.name}.srcly-fix-{os.getpid()}.held")
    try:
        os.rename(path, aside)
    except OSError as exc:
        return f"could not move it aside to check it: {exc.strerror or exc}"
    held[str(path)] = aside
    try:
        return None if aside.read_bytes() == old else CHANGED
    except OSError as exc:
        return f"could not read it: {exc.strerror or exc}"


def _put_back(src: Path, path: Path) -> bool:
    """Move ``src`` to ``path`` unless a file is there again; whether it moved."""
    try:
        # follow_symlinks=False: on macOS link() follows a symlink, which would leave a hard link to its target.
        os.link(src, path, follow_symlinks=False)
    except FileExistsError:
        return False
    except OSError:
        if os.path.lexists(path):  # a file system with no hard links
            return False
        os.rename(src, path)
        return True
    os.remove(src)
    return True


def on_disk(path: Path) -> Path:
    """``path`` with every name spelled as on disk (``CLIENT`` is ``client`` on a case-insensitive volume)."""
    from app.services.findings.reachability import _as_on_disk

    return _as_on_disk(path, Path(path.anchor)) if path.exists() else path


def run(root: Path, rules: Optional[set[str]] = None, apply: bool = False, verify: bool = False) -> str:
    """Plan the fixes for ``root``, verify them when ``verify``, write them when ``apply``, and return what to print."""
    from app.services.findings.runner import run_tools

    if rules == {LISTED_ONLY}:
        return LISTED_ONLY_NOTE
    # The reachability filter spells paths as on disk; `CLIENT` on macOS is `client` there, and `relative_to` needs one spelling.
    root = on_disk(root.resolve())
    result = run_tools(root, fix_tools(root))
    failed = [t.reason for t in result.tools if not t.ok]
    fix_plan = plan(result.findings, rules)
    checked = None
    if verify and fix_plan.applied:
        checked, fix_plan = verified_plan(root, fix_plan, rules)
    lines = [diff(fix_plan, root)] if not apply else []
    wrote, left = write(fix_plan) if apply else (False, {})
    files = len(fix_plan.changed)
    rel = lambda p: Path(p).relative_to(root).as_posix()  # noqa: E731
    if apply and not wrote:
        lines.append(f"Applied 0 fixes: srcly writes all {files} files of a run or none, and {len(left)} could not be written. Run `srcly fix` again.")
        lines += [f"Stopped by: {rel(p)}: {why}" for p, why in sorted(left.items())]
    else:
        verb = "Applied" if apply else "Would apply"
        lines.append(f"{verb} {sum(f.path not in left for f in fix_plan.applied)} fixes in {files - len(left)} files.")
        lines += [f"Not written: {rel(p)}: {why}" for p, why in sorted(left.items())]
        if left and len(left) < files:
            lines.append("srcly wrote only part of this run, whose fixes go together: run the project's checks.")
    for f, why in fix_plan.skipped:
        lines.append(f"Skipped {f.rule} at {Path(f.path).relative_to(root).as_posix()}:{f.line}: {why}")
    # A finding of a rule that has fixes, with no fix of its own: say so, or the count reads as complete.
    manual = [f for f in result.findings if f.fix is None and f.rule in EDIT_RULES and (not rules or f.rule in rules)]
    if off := [r for r in srcly_config.load(root).off if r in EDIT_RULES and (not rules or r in rules)]:
        lines.append(f"Off in srcly.toml, so not fixed: {', '.join(off)}.")
    if manual:
        lines.append(f"{len(manual)} findings of these rules have no safe automatic fix; edit them by hand:")
        lines += [f"  {Path(f.path).relative_to(root).as_posix()}:{f.line} {f.rule} {f.message}" for f in manual]
    if fix_plan.unsure:
        lines.append(f"Skipped {len(fix_plan.unsure)} fixes that are not high confidence (srcly fix acts only on high):")
        groups = Counter((f.rule, f.confidence) for f in fix_plan.unsure)
        for (rule, tier), n in sorted(groups.items()):
            first = next(f for f in fix_plan.unsure if (f.rule, f.confidence) == (rule, tier))
            lines.append(f"  {rule}: {n} {tier}, such as {Path(first.path).relative_to(root).as_posix()}:{first.line}: {first.why or 'no second check for this rule yet'}")
    if rules and LISTED_ONLY in rules:
        lines.append(LISTED_ONLY_NOTE)
    if checked is not None:
        lines += verify_lines(checked, root)
    lines.extend(f"Not checked: {reason}" for reason in failed)
    if not apply and fix_plan.applied:
        lines.append("Run again with --write to apply.")
    if wrote and fix_plan.applied:
        lines.append(
            "Run `srcly findings --refresh` again: a removed export can leave more dead code behind it. "
            "srcly does not reformat; run the project's formatter on the changed files."
        )
    return "\n".join(line for line in lines if line)


def verified_plan(root: Path, fix_plan: FixPlan, rules: Optional[set[str]]):
    """Run the repo's checks on ``fix_plan`` in a scratch copy; return the outcome and the plan of the fixes kept."""
    from app.services.findings import verify

    outcome = verify.run(root, fix_plan.applied, lambda fs: plan(fs, rules))
    kept = plan(outcome.kept, rules)
    kept.skipped, kept.unsure = fix_plan.skipped, fix_plan.unsure
    # What --write writes must be what was verified: every file still holds the bytes verification started from.
    for path in kept.changed:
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
