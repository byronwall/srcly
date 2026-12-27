"""What a findings run produces: findings, and one ``ToolRun`` per tool."""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, Optional

Severity = Literal["error", "warning"]
Confidence = Literal["high", "medium", "low"]
Stakes = Literal["bug", "dead", "style"]
"""How much a finding costs when it is right (``stakes.py`` defines each level)."""
Source = Literal["project", "srcly defaults"]
Outcome = Literal["ran", "failed", "timed-out", "skipped"]
PROGRAM_TOOLS = frozenset({"tsc", "srcly-casts"})
"""Tools that build a TypeScript program, which checks imported files outside the config's folder."""
"""How one tool run ended. ``ran``: it finished (its rules may still be ``unchecked``, its files ``unread``).
``failed``: it crashed or gave no usable result. ``timed-out``: it passed its limit. ``skipped``: the plan kept
it but it cannot run here for a known reason (its package is not installed). Set where the run ends
(``tools.run``), never parsed from ``reason``."""
RuleStatus = Literal["ran", "partial", "not-applicable", "failed", "timed-out", "skipped", "incomplete", "unknown"]
"""How a rule's count came out (``listing.build``). Only ``ran`` is a complete number. ``partial``: some of
its checkers ran, so the number covers part of the code. ``not-applicable``: no checker had a file to check.
``failed``/``timed-out``/``skipped``: its checkers' ``Outcome``. ``incomplete``: its checker ran but could not
check the rule or some files (``unchecked``, ``unread``). ``unknown``: no finding, and srcly cannot tell whether
the project's tool has the rule switched on."""


@dataclass
class Finding:
    path: str
    """Absolute path of the file."""
    line: int
    end_line: int
    column: int
    rule: str
    message: str
    severity: Severity
    tool: str
    """The ``ToolRun.id`` that reported it."""
    fix: Optional[dict[str, Any]] = None
    """A safe mechanical fix for ``srcly fix``: ``{"title", "edits": [{"start",
    "end", "text"}]}`` with byte offsets into the file, or ``{"title",
    "delete": True}`` to delete the file. Both carry ``"sha256"``, the hash of the bytes the
    rule read: ``srcly fix`` applies the fix to those bytes only."""
    confidence: Confidence = "medium"
    """``high``: the rule and a second, independent check agree; ``srcly fix``
    acts only on these. ``low``: the second check found a reason to doubt the
    finding. ``medium``: the rule has no second check yet."""
    why: str = ""
    """What the second check found."""
    stakes: Optional[Stakes] = None
    """This finding's own stakes, when they differ from its rule's level in
    ``stakes.RULES``: an ``import-cycle`` that reads a ``const`` at load time is
    ``bug``, though the rule is ``style``. ``None``: the rule's level. Every
    ranked list (``srcly findings``, the report, ``explain``) reads it through
    ``stakes.of``. Set it where the rule builds the finding, nowhere else."""
    sites: list[dict[str, Any]] = field(default_factory=list)
    """The other ``file:line`` places the message names as part of this one
    finding, ``{"path": absolute, "line": n}``: a folded boundary's other
    importers, a duplicate helper's other copies, a cycle's loop imports. The
    finding counts once on each of their files too (``on``), so a file it names
    never reads as clean."""

    def files(self) -> set[str]:
        """Every file this finding counts on: its own and its sites'."""
        return {self.path, *(s["path"] for s in self.sites)}

    def lines(self, path: str) -> list[int]:
        """Every line of ``path`` this finding names (the line marks)."""
        own = [self.line] if path == self.path else []
        return sorted({*own, *(s["line"] for s in self.sites if s["path"] == path)})

    def on(self, path: str) -> Optional["Finding"]:
        """This finding as ``path`` shows it: itself on its own file, else placed on its first site there.
        Its message names every place by file, so it reads the same on each."""
        if path == self.path:
            return self
        lines = self.lines(path)
        return replace(self, path=path, line=lines[0], end_line=lines[0], column=1) if lines else None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ToolRun:
    """One tool invocation and how it went."""

    id: str
    """Unique within a result: ``tsc:client/tsconfig.app.json``, ``ruff``."""
    tool: str
    """``tsc`` | ``eslint`` | ``ruff`` | ``srcly-ts``."""
    label: str
    """What the UI shows: "tsc (client/tsconfig.app.json)", "ruff (srcly defaults)"."""
    source: Source
    """``project``: the repo's own tool or config ran. ``srcly defaults``: srcly's bundled rules."""
    root: str
    """Directory the run covers (absolute)."""
    extensions: list[str]
    """File extensions it checks."""
    status: Literal["ok", "na"] = "ok"
    """``ok`` exactly when ``outcome`` is ``ran``."""
    reason: str = ""
    """Why it is N/A: missing, failed, timed out."""
    outcome: Outcome = "ran"
    seconds: float = 0.0
    finding_count: int = 0
    error_count: int = 0
    levels: dict[str, int] = field(default_factory=dict)
    """Its findings per stakes level (``stakes.of``): what a count means, where severity only says how the tool reports it."""
    files: Optional[list[str]] = None
    """Files it checked, when the tool says. ``None``: every file with one of
    ``extensions`` under ``root``."""
    exclude_dirs: list[str] = field(default_factory=list)
    """Folders it leaves to other tools (srcly's TS rules skip tsc projects)."""
    home: Optional[str] = None
    """The folder it was meant to check (``None``: ``root``), less ``home_exclude`` (``Tool.home``): what it covers
    when it did not say which files it checked, because it failed, was skipped or does not list them."""
    home_exclude: list[str] = field(default_factory=list)
    unchecked: dict[str, str] = field(default_factory=dict)
    """Rules this run did not check although it ran, with why (``dead-nullish-fallback`` without strictNullChecks)."""
    unread: dict[str, str] = field(default_factory=dict)
    """Files this run meant to check but could not (absolute path → why: unreadable, a parse error). No rule
    of this run checked them, so their counts are N/A and every count of its rules is partial."""
    idle: list[str] = field(default_factory=list)
    """Rules this run had no file for, though it checked other files: their count is not-applicable, not 0."""
    notes: dict[str, str] = field(default_factory=dict)
    """Rules this run checked in full, with what the user should still know: the count stands
    (a ``boundary`` target that matches nothing checks nothing, but the rule's other targets ran)."""
    rules: Optional[list[str]] = None
    """The rules this run can report: srcly's own tools' ``Tool.rules``, the rules eslint or ruff has on in the
    project's config. ``None``: every rule its tool family names (tsc: every ``TS`` code)."""
    scopes: Optional[list[dict[str, Any]]] = None
    """Which rules the run ran on which of its files, recorded by the checker as it ran. A scope is
    ``{"files": [absolute] | None, "on": [rule] | None, "off": {rule: why}, "partial": {rule: why},
    "unknown": {rule: why}, "why": str}``: a file takes the first scope that lists it, else the scope whose
    ``files`` is ``None``. In its scope a rule is unknown when ``unknown`` names it, off when ``off`` names it or
    ``on`` is a list without it (``why`` says why), partial when ``partial`` gives a reason for it (its ``"*"`` is for
    the rules it does not name), else measured. ``None``:
    the run did not say, so no rule of it reads as measured (fail closed)."""

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def speaks(self, rule: str, reported: bool = False) -> bool:
        """Whether this run could report ``rule``: its ``rules`` hold it, its tool family names it, or it did (``reported``)."""
        if reported:
            return True
        if self.rules is not None:
            return rule in self.rules
        return self.tool in ("tsc", "eslint", "ruff") and family(rule) == self.tool

    def coverage(self, scope: Optional[int], rule: str) -> tuple[str, str]:
        """
        How this run, which ran and read the file, checked ``rule`` on a file in coverage scope ``scope``
        (``scope_index``): ``measured``, ``partial``, ``off``, ``unchecked`` or ``unknown``, with why (empty when
        measured).
        """
        if rule in self.unchecked:
            return "unchecked", f"{self.label}: {self.unchecked[rule]}"
        if rule in self.idle:
            return "off", f"{self.label} had no file in {rule}'s language"
        if scope is None:
            return "unknown", f"Coverage unknown: {self.label} did not say which rules it ran on this file"
        s = self.scopes[scope]
        if rule in (s.get("unknown") or {}):
            return "unknown", s["unknown"][rule]
        if rule in (s.get("off") or {}):
            return "off", s["off"][rule]
        if s.get("on") is not None and rule not in s["on"]:
            return "off", s.get("why") or f"{rule} is off for this file in {self.label}"
        partial = s.get("partial") or {}
        if why := partial.get(rule, partial.get("*")):
            return "partial", why
        return "measured", ""

    def scope_index(self, path: str) -> Optional[int]:
        """The coverage scope ``path`` falls in: the first that lists it, else the one whose ``files`` is None."""
        if self.scopes is None:
            return None
        index = self.__dict__.get("_scope_index")
        if index is None:
            index = {f: i for i in reversed(range(len(self.scopes))) for f in (self.scopes[i].get("files") or ())}
            index[None] = next((i for i, s in enumerate(self.scopes) if s.get("files") is None), None)
            self.__dict__["_scope_index"] = index
        return index.get(path, index[None])

    def reaches(self, path: str) -> bool:
        """Whether ``path`` is the kind of file this run checks, where it checks: its extension, under its root, not
        in a folder it leaves to others. A file it reaches but does not cover (a ``.ts`` file in no tsconfig) is a gap."""
        if os.path.splitext(path)[1].lower() not in self.extensions:
            return False
        return _under(path, self.root) and not any(_under(path, d) for d in self.exclude_dirs)

    def covers(self, path: str) -> bool:
        """Whether this run was meant to check ``path`` (a failed run still covers it)."""
        if not self.reaches(path):
            return False
        if self.ok and self.files is not None:
            return path in self._file_set
        if self.outcome in ("failed", "timed-out") and self.tool in PROGRAM_TOOLS:
            # The one place a run reaches past its planned home: a TypeScript program
            # also checks the files its sources import, wherever they are, and a run
            # that failed never said which those were. So it may have missed a finding
            # anywhere in the scan, and every file it reaches reads as a lower bound.
            # A skipped run keeps its home: planned over the limit, nothing says it
            # would have checked more, and the whole repo would read partial.
            return True
        return _under(path, self.home or self.root) and not any(_under(path, d) for d in self.home_exclude)

    @property
    def _file_set(self) -> frozenset[str]:
        cached = self.__dict__.get("_files_cache")
        if cached is None:
            cached = frozenset(self.files or ())
            self.__dict__["_files_cache"] = cached
        return cached

    def summary(self) -> dict[str, Any]:
        """The public view (no file list)."""
        return {
            "id": self.id,
            "tool": self.tool,
            "label": self.label,
            "source": self.source,
            "status": self.status,
            "reason": self.reason,
            "outcome": self.outcome,
            "unchecked": self.unchecked,
            "unread": len(self.unread),
            "seconds": round(self.seconds, 2),
            "finding_count": self.finding_count,
            "error_count": self.error_count,
            "levels": self.levels,
            "files_checked": len(self.files) if self.files is not None else None,
        }

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def family(rule: str) -> str:
    """The project tool that names rules this way: ``TS2322`` tsc, ``F401`` ruff, anything else eslint."""
    if re.fullmatch(r"TS\d+", rule):
        return "tsc"
    if re.fullmatch(r"[A-Z]+\d+", rule) or rule in ("syntax", "invalid-syntax"):
        return "ruff"
    return "eslint"


@dataclass
class FindingsResult:
    root: str
    status: Literal["running", "ok", "na"]
    """``ok`` once every planned tool finished (each may still be N/A)."""
    reason: str = ""
    tools: list[ToolRun] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def info(self) -> dict[str, Any]:
        """What the tree root carries (``models.FindingsInfo``)."""
        return {
            "status": self.status,
            "reason": self.reason,
            "tools": [t.summary() for t in self.tools],
            "finding_count": sum(t.finding_count for t in self.tools if t.ok),
        }

    def by_file(self) -> dict[str, list[Finding]]:
        out: dict[str, list[Finding]] = {}
        for f in self.findings:
            out.setdefault(f.path, []).append(f)
        return out

    def covering(self, path: str) -> list[ToolRun]:
        return [t for t in self.tools if t.covers(path)]

    def as_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "status": self.status,
            "reason": self.reason,
            "tools": [t.as_dict() for t in self.tools],
            "findings": [f.as_dict() for f in self.findings],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FindingsResult":
        return cls(
            root=data["root"],
            status=data["status"],
            reason=data.get("reason", ""),
            tools=[ToolRun(**t) for t in data.get("tools", [])],
            findings=[Finding(**f) for f in data.get("findings", [])],
        )


def _under(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def rel_label(path: Path, base: Path) -> str:
    """``path`` relative to ``base`` for labels, falling back to its name."""
    try:
        rel = path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.name
    return rel or path.name
