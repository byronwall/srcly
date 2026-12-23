"""One findings projection per scan snapshot: what every view of a scan's findings reads.

The tree's counts, the Findings view, the Explorer's rule column, ``/findings/counts`` and the code viewer all
read a ``Projection``, so they cannot disagree. A cell's state comes from what each checker recorded as it ran
(``ToolRun.scopes``): which rules it ran on which files. It is never guessed afterwards. A cell is a number where
a checker that could report the rule read the file and ran the rule there, or where something was found; elsewhere
it is N/A with why. A run that did not say which rules it ran gives "coverage unknown", never 0.

States of one rule on one file: ``measured``; ``partial`` (the rule ran on part of what it covers, as TS6133 with
one of its two options on); ``off`` (the project's config turns it off there); ``unchecked`` (no checker of it read
the file, or one failed there); ``unknown`` (a checker did not say); ``pending`` (still running); ``none`` (no
checker of the rule reads this kind of file: N/A, but no gap in a folder's count).
"""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Optional

from app.services.dataflow.saved import DECLARATION, TS_SUFFIXES
from app.services.findings import stakes
from app.services.findings.model import Finding, FindingsResult, family

if TYPE_CHECKING:
    from app.services.dataflow.facts import FactsReport

RUNNING_REASON = "Checks are still running"
DATAFLOW_TOOL = "data flow"
# When checkers of a rule disagree on a file, the best state wins (a failure on the file wins outright first).
ORDER = ("measured", "partial", "unknown", "unchecked", "off")
COUNTED = ("measured", "partial")
STATUS = {"measured": "ran", "partial": "partial"}
"""A rule entry's ``status`` for a cell state: ``ran`` is a complete count; any other names its state."""

Cell = dict[str, Any]
"""``{"count": int | None, "errors": int | None, "state": str, "reason": str}``: ``count`` is None exactly when N/A."""


def every(result: FindingsResult, flow: "Optional[FactsReport]" = None) -> list[Finding]:
    """
    The checks' findings, then the saved data-flow faults for these very files (none when not ``ok``). Outside
    writes and I/O sites are facts, not faults: never rows.
    """
    from app.services.dataflow.facts import listed

    if flow is None or flow.status != "ok" or flow.result is None:
        return list(result.findings)
    on = listed(flow.root)
    return [
        *result.findings,
        *(
            Finding(path=os.path.join(flow.root, d.file), line=d.line, end_line=d.endLine, column=d.column,
                    rule=d.rule, message=d.message, severity="warning", tool=DATAFLOW_TOOL)
            for d in flow.result.findings
            if d.rule in on
        ),
    ]


def is_dataflow(rule: Optional[str]) -> bool:
    from app.services.dataflow.facts import LISTED

    return rule in LISTED


def rel(root: Path, path: str) -> Optional[str]:
    """``path`` relative to ``root`` (posix, ``""`` for the root itself), or ``None`` when it is outside it."""
    p = Path(path)
    if not p.is_relative_to(root):
        return None
    here = p.relative_to(root).as_posix()
    return "" if here == "." else here


def parents(here: str) -> list[str]:
    """The folders above a relative path, nearest first, ending with the root ``""``."""
    return [q.as_posix() if q.as_posix() != "." else "" for q in PurePosixPath(here).parents]


def places(root: Path, f: Finding, files: Optional[frozenset[str]] = None) -> list[tuple[Optional[str], int]]:
    """
    Every place a finding names, relative to ``root``: its own line, then each site. ``None`` for a place outside
    the root, or not among the scan's ``files`` (a git-ignored file a checker read): the tree has no node there.
    """
    def at(path: str) -> Optional[str]:
        return rel(root, path) if files is None or path in files else None

    return [(at(f.path), f.line), *((at(s["path"]), s["line"]) for s in f.sites)]


def holders(here: list[tuple[Optional[str], int]]) -> set[str]:
    """Every file a finding names inside the root and every folder above one (``""`` is the root), once each."""
    out: set[str] = set()
    for path, _ in here:
        if path is not None:
            out.update({path, *parents(path)})
    return out


def _summary(tally: Counter, what: str) -> str:
    """One reason for many files: the commonest, with how many share it and how many other reasons there are."""
    (top, n), *rest = tally.most_common()
    if not rest:
        return top
    return f"{what} in {sum(tally.values()):,} files. Most often ({n:,}): {top}" + (f" (and {len(rest)} other reason{'s' if len(rest) > 1 else ''})")


def _picked(rule: Optional[str], level: str) -> str:
    """The pick as a reason names it: the rule, else the level's rules."""
    return rule or (f"{level}-level rules" if level else "")


class Projection:
    """
    A scan snapshot's findings, laid out once: each finding's places, each file's checkers, and each pick's cells.
    ``files``: the scan tree's files (absolute); a finding counts only where the tree has its file.
    """

    def __init__(
        self, root: Path, result: FindingsResult, flow: "Optional[FactsReport]" = None, files: Optional[frozenset[str]] = None,
        flow_running: bool = False,
    ) -> None:
        from app.services.dataflow.facts import COUNTED, listed

        self.root, self.result, self.flow, self.flow_running = root, result, flow, flow_running
        self.files = files or frozenset()
        self.found = every(result, flow)
        self.places = [places(root, f, files) for f in self.found]
        self.held = [holders(p) for p in self.places]
        self.reported = frozenset((f.tool, f.rule) for f in result.findings)
        # srcly's own rules: a project tool claims rules by family, never these.
        # An ast-grep id is the project's own name, which eslint or ruff may use too, so it stays claimable (#491),
        # as ``listing._blockers`` has it.
        self.owned = frozenset(
            r for t in result.tools if t.rules is not None and t.tool not in ("tsc", "eslint", "ruff", "ast-grep") for r in t.rules
        )
        # The data-flow rules each file was measured for: the facts metric column's own numbers, so the two agree
        # (repeated forks need JSX, impossible defenses a null proof). A rule the facts count in no metric (the
        # relay rules) is measured wherever the check read the file.
        flow_on = listed(flow.root) if flow is not None else ()
        flow_rules = {
            path: frozenset(r for r in flow_on if r not in COUNTED or values.get(COUNTED[r]) is not None)
            for path, values in (flow.per_file() if flow is not None and flow.status == "ok" else {}).items()
        }
        # Each file's signature: its extension, the data-flow rules measured in it (None: not read), and for each run that reaches it (its
        # folder and extension) whether the run covers it, the coverage scope it falls in and whether it read it.
        # Files with one signature have one state for any rule, so a rule costs one state per signature.
        self.sig: dict[str, tuple] = {}
        self.below: dict[str, Counter] = {}
        for path in self.files:
            here = rel(root, path)
            if here is None:
                continue
            ext = os.path.splitext(path)[1].lower()
            runs = tuple(
                (i, t.covers(path), t.scope_index(path), t.unread.get(path))
                for i, t in enumerate(result.tools) if t.reaches(path)
            )
            # A declaration file holds no code: N/A for data flow, as the facts metric column has it.
            sig = (ext, DECLARATION if path.endswith(".d.ts") else flow_rules.get(path), runs)
            self.sig[here] = sig
            for d in parents(here):
                self.below.setdefault(d, Counter())[sig] += 1
        self._state: dict[tuple, tuple[str, str]] = {}
        self._counts: dict[tuple[str, str], tuple[Counter, Counter]] = {}

    # -- one file ---------------------------------------------------------------------------------------------

    def _speaks(self, i: int, rule: Optional[str]) -> bool:
        t = self.result.tools[i]
        if rule is None or (t.id, rule) in self.reported:
            return True
        if t.tool in ("tsc", "eslint", "ruff"):
            # A project checker claims its family's names (never srcly's own rules); its coverage scopes then say
            # whether its config turns the rule on for each file, so a rule its config leaves off reads off, not
            # "no checker".
            return family(rule) == t.tool and rule not in self.owned
        return t.speaks(rule)

    def _reports_level(self, i: int, level: str) -> bool:
        """Whether run ``i`` can report a finding of ``level``. ESLint, Ruff and ast-grep run rules of every level."""
        t = self.result.tools[i]
        if t.tool == "tsc":
            return level == "bug"
        if t.tool in ("eslint", "ruff", "ast-grep") or t.rules is None:
            return True
        return any(stakes.can_be(r, level) for r in t.rules)

    def state(self, sig: tuple, rule: Optional[str] = None, level: str = "") -> tuple[str, str]:
        """How a file with signature ``sig`` was checked for ``rule``, else for rules of ``level`` (every rule when neither),
        with why when not measured."""
        key = (sig, rule, "" if rule else level)
        hit = self._state.get(key)
        if hit is None:
            hit = self._state[key] = self._file_state(*key)
        return hit

    def _file_state(self, sig: tuple, rule: Optional[str], level: str) -> tuple[str, str]:
        ext, in_flow, runs = sig
        if self.result.status == "running":
            return "pending", RUNNING_REASON
        if self.result.status != "ok":
            return "unchecked", self.result.reason or "Checks did not run"
        if is_dataflow(rule):
            # The facts metric column's domain: TypeScript files, a declaration file N/A. The check may read a .js
            # file too, but the column has no value there, so neither does a rule cell.
            if ext not in TS_SUFFIXES:
                return "none", f"No data-flow metric for {ext or 'extensionless'} files"
            if in_flow == DECLARATION:
                return "none", DECLARATION
            from app.services.dataflow import facts

            flow = self.flow
            if flow is None or flow.status != "ok":
                if self.flow_running:
                    return "pending", facts.RUNNING
                return "unchecked", (flow.reason if flow is not None and flow.reason else facts.NOT_RUN)
            if in_flow is None:
                return "unchecked", facts.NOT_IN_PROGRAM
            if rule not in in_flow:
                return "unchecked", facts.NO_JSX if facts.COUNTED[rule] == facts.FORKS else facts.NO_NULL_PROOF
            return "measured", ""
        tools = self.result.tools
        speaking = [(i, covers, scope, unread) for i, covers, scope, unread in runs
                    if self._speaks(i, rule) and (not level or self._reports_level(i, level))]
        if level and in_flow and in_flow != DECLARATION and not any(covers for _, covers, _, _ in speaking) \
                and any(stakes.can_be(r, level) for r in in_flow):
            return "measured", ""  # the data-flow check read the file for its rules of this level
        if not speaking:
            what = f"No checker of {_picked(rule, level)}" if rule or level else "No checker"
            return "none", f"{what} for {ext or 'extensionless'} files"
        # A run that tried a file and could not read it says why, whether or not it lists the file as checked.
        for i, _, _, unread in speaking:
            if unread:
                return "unchecked", f"{tools[i].label} could not check this file: {unread}"
        covering = [(i, scope, unread) for i, covers, scope, unread in speaking if covers]
        if not covering:
            if ext in (".ts", ".tsx", ".mts", ".cts") and any(tools[i].tool == "tsc" for i, *_ in speaking):
                return "unchecked", "Not part of any checked tsconfig project"
            labels = " or ".join(dict.fromkeys(tools[i].label for i, *_ in speaking))
            return "unchecked", f"{labels} did not check this file"
        # A checker of the rule that failed, or could not read the file, leaves its count unknown, whatever the others found.
        for i, _, _ in covering:
            if not tools[i].ok:
                return "unchecked", tools[i].reason
        if rule is None:
            return "measured", ""
        got = [tools[i].coverage(scope, rule) for i, scope, _ in covering]
        return min(got, key=lambda g: ORDER.index(g[0]))

    # -- counts -----------------------------------------------------------------------------------------------

    def counts(self, rule: str = "", level: str = "") -> tuple[Counter, Counter]:
        """(findings, errors) of ``rule`` and ``level`` held at each relative path, each finding once per folder. With
        no pick at all, the checks' findings only, as the tree counts them (data flow has its own subtotal)."""
        key = (rule, level)
        hit = self._counts.get(key)
        if hit is None:
            found: Counter = Counter()
            errors: Counter = Counter()
            checks = len(self.result.findings)
            for i, f in enumerate(self.found):
                if (rule and f.rule != rule) or (level and stakes.of(f) != level) or (not rule and not level and i >= checks):
                    continue
                found.update(self.held[i])
                if f.severity == "error":
                    errors.update(self.held[i])
            hit = self._counts[key] = (found, errors)
        return hit

    # -- cells ------------------------------------------------------------------------------------------------

    def cell(self, rule: str = "", level: str = "", at: str = "") -> Cell:
        """
        The cell at ``at`` (a file or folder relative to the root; ``""`` is the root) for findings of ``rule`` and
        ``level`` (every rule when empty). A number where something below was measured or found; N/A with why
        elsewhere. With a rule picked, a count over files the rule did not run on in full is ``partial``, with why.
        """
        found, errors = self.counts(rule, level)
        n = found.get(at, 0)
        if at in self.sig:
            kind, why = self.state(self.sig[at], rule or None, level)
        elif at in self.below:
            kind, why = self._folder(rule or None, level, at, n)
        else:
            running = self.result.status == "running"
            kind, why = ("pending", RUNNING_REASON) if running else ("unchecked", "No file below was checked")
        if kind == "pending":
            return {"count": None, "errors": None, "state": kind, "reason": why}
        if kind in COUNTED or n:
            # Something was found, or the rule ran: a number. Without a full run it is partial: a lower bound, with
            # why. With every rule, the config is not consulted (``_file_state``), so only a checker that failed,
            # was skipped or could not read a file here makes it partial.
            if kind != "measured":
                kind = "partial"
            return {"count": n, "errors": errors.get(at, 0), "state": kind, "reason": why}
        return {"count": None, "errors": None, "state": kind, "reason": why}

    def _folder(self, rule: Optional[str], level: str, at: str, n: int) -> tuple[str, str]:
        """A folder's state from the files below it, by signature: measured, partial, or N/A with the reason they share."""
        counted = False
        pick = _picked(rule, level)
        gaps: Counter = Counter()
        nones: Counter = Counter()
        for sig, k in self.below[at].items():
            kind, why = self.state(sig, rule, level)
            if kind == "pending":
                return "pending", why
            if kind in COUNTED:
                counted = True
            if kind == "none":
                nones[why] += k
            elif kind != "measured":
                gaps[f"{kind}: {why}" if kind != "partial" else f"partly checked: {why}"] += k
        if counted or n:
            if not gaps:
                return "measured", ""
            what = f"Not every file here was checked for {pick}" if pick else "Not every file here was checked"
            return "partial", _summary(gaps, what)
        if not gaps:
            what = f"No checker of {pick}" if pick else "No checker"
            return "none", next(iter(nones)) if len(nones) == 1 else f"{what} for the files here"
        states = {g.split(":", 1)[0] for g in gaps}
        kind = states.pop() if len(states) == 1 else "unchecked"
        raw = Counter({g.split(": ", 1)[1]: k for g, k in gaps.items()})
        what = f"No file here was checked for {pick}" if pick else "No file here was checked"
        return kind, _summary(raw, what)

    def cells(self, rule: str = "", level: str = "") -> dict[str, Any]:
        """
        Every file's and folder's cell for a pick, by relative path, as ``/findings/counts`` returns it:
        ``{"counts", "errors", "na", "partial"}``. A path in ``na`` is N/A with why; ``partial`` names why its number
        is only a lower bound.
        """
        counts: dict[str, int] = {}
        errors: dict[str, int] = {}
        na: dict[str, str] = {}
        partial: dict[str, str] = {}
        for at in (*self.sig, *self.below):
            c = self.cell(rule, level, at)
            if c["count"] is None:
                na[at] = c["reason"]
                continue
            if c["count"]:
                counts[at] = c["count"]
            if c["errors"]:
                errors[at] = c["errors"]
            if c["state"] == "partial":
                partial[at] = c["reason"]
        return {"counts": counts, "errors": errors, "na": na, "partial": partial}

    def gaps(self) -> list[dict[str, str]]:
        """What did not run in full, checker by checker: the view's "N not checked" (tool outcomes, not files)."""
        from app.services.findings.listing import _unchecked, _unread

        tools = self.result.tools
        return (
            [{"checker": t.label, "reason": t.reason} for t in tools if not t.ok]
            + [{"checker": t.label, "reason": _unchecked(rule, why)} for t in tools if t.ok for rule, why in t.unchecked.items()]
            + [{"checker": t.label, "reason": _unread(t.unread)} for t in tools if t.ok and t.unread]
            + [{"checker": t.label, "reason": "did not say which rules it ran on which files: its rules read N/A (coverage unknown)"}
               for t in tools if t.ok and t.scopes is None]
        )


def for_tree(result: FindingsResult, files: frozenset[str], flow: "Optional[FactsReport]" = None) -> Projection:
    """A projection over a tree's own files (the report and compare build theirs this way)."""
    return Projection(Path(result.root), result, flow, files)
