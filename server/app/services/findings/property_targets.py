"""
``untested-property-target``: a pure function whose shape implies a property a
test could check, with 3 or more decision points and no test that names it
(TASK-0115).

The engine's ``propertyTargets`` op finds the shapes from the checker's types
and keeps only pure functions (``functionEffects``): a round trip (an inverse
pair, scored as one target), a comparator passed to a sort, an idempotent
cleanup, and a string parser. This module adds what the scan knows: decision
points from the branch markers (``scope_evidence.branches``), the tests that
name the function (``scope_evidence.named_by``), and the file's class. The
finding names the property as a starting point; the value proof found that a
contract read off the shape alone is often too broad.

Only ``srcly findings`` runs it: it starts the data-flow engine, which a scan
does not. Its last result per root is saved, and ``explain --at`` reads it for
a "Property" line while the file and srcly's own code are unchanged.
"""

from __future__ import annotations

import time
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Optional

from app.services import cache, inputs, scope_evidence
from app.services.dataflow import saved
from app.services.dataflow.models import PropertyTarget, PropertyTargetsResult
from app.services.file_classes import classify
from app.services.findings.model import Finding
from app.services.findings.tools import Tool, ToolFailed, timeout_for

RULE = "untested-property-target"
MIN_POINTS = 3
KIND = "property-targets"
SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
_TEST_SKIP = {"node_modules", ".git", "dist", "build", "coverage", ".venv", "venv", "__pycache__"}

SHAPE_LABEL = {
    "round-trip": "round trip",
    "comparator": "comparator",
    "idempotent": "idempotent cleanup",
    "parser": "string parser (fuzz target)",
}


@dataclass
class Assessed:
    """A target with what the scan adds."""

    target: PropertyTarget
    path: Path
    """The decoder's (or the function's) absolute path."""
    points: Optional[int]
    """Decision points, summed over a pair; None when the file has no markers."""
    parts: list[int]
    tests: list[Path]
    """Test files that name the function (a pair: that name both)."""
    via: list[tuple[str, list[Path]]] = field(default_factory=list)
    """Callers (up to 2 hops) that a test names, with those tests. On 49 labelled hits this did not
    tell real hits from tested ones (8 of 9 real hits are reached this way), so it only adds a lead."""
    skip: str = ""
    """Why it is no finding although untested and branchy: its file is not code, or a script."""

    @property
    def names(self) -> str:
        t = self.target
        return f"{t.name} / {t.partner.name}" if t.partner else t.name

    def law(self) -> str:
        t = self.target
        if t.shape == "round-trip" and t.partner:
            # On a decoded value, so it runs as printed and holds for a parser that normalizes.
            return f"for p = {t.name}(s), {t.name}({t.call or t.partner.name + '(p)'}) equals p"
        if t.shape == "comparator":
            nulls = ", nulls sort to one end" if t.nullable else ""
            return f"antisymmetric, transitive, {t.name}(a, a) is 0{nulls}"
        if t.shape == "idempotent":
            return f"{t.name}({t.name}(x)) equals {t.name}(x)"
        return f"never throws on any string, and every result is a well-formed {t.returns}"

    def points_text(self) -> str:
        if self.points is None:
            return "no decision markers"
        noun = "decision point" if self.points == 1 else "decision points"
        sum_ = f" ({' + '.join(map(str, self.parts))})" if len(self.parts) > 1 else ""
        return f"{self.points} {noun}{sum_}"

    @property
    def finding(self) -> bool:
        return not self.skip and not self.tests and (self.points or 0) >= MIN_POINTS

    def reach(self) -> str:
        """Where a test may already check the property: a test of a caller."""
        if not self.via:
            return ""
        caller, tests = self.via[0]
        more = f" and {len(self.via) - 1} more" if len(self.via) > 1 else ""
        return f" Tests reach it through `{caller}`{more} ({tests[0].name}): check whether they cover it."

    def message(self) -> str:
        names = "both" if self.target.partner else "it"
        read = "both functions" if self.target.partner else "the function"
        return (
            f"{self.names}: {SHAPE_LABEL[self.target.shape]} with {self.points_text()}; no test names {names}. "
            f"Property: {self.law()}. Read {read} before writing the test.{self.reach()}"
        )


def assess(
    root: Path, engine_root: Path, result: PropertyTargetsResult, test_files: Iterable[str], unused: Optional[set[tuple[str, str]]] = None
) -> list[Assessed]:
    """Every target with its decision points, the tests that name it, and whether it is a finding.
    ``root``: the scan root that classes and tests are read from; target paths are relative to ``engine_root``."""
    test_files = list(test_files)
    wanted: list[tuple[str, str]] = []
    rels: dict[str, str] = {}

    def rel_of(file: str) -> str:
        if file not in rels:
            path = (engine_root / file).resolve()
            try:
                rels[file] = path.relative_to(root).as_posix()
            except ValueError:
                rels[file] = path.as_posix()
        return rels[file]

    for t in result.targets:
        for place in (t, t.partner) if t.partner else (t,):
            wanted.append((rel_of(place.file), place.name))
        for c in t.callers:
            # `(module code)` and `a, b` holders are no name a test can import.
            if c.name.isidentifier():
                wanted.append((rel_of(c.file), c.name))
            else:
                rel_of(c.file)
    named = scope_evidence.named_by(root, test_files, wanted) if wanted else {}
    out = []
    for t in result.targets:
        places = (t, t.partner) if t.partner else (t,)
        parts = [_points(engine_root / p.file, p.line, p.endLine) for p in places]
        counted = [p for p in parts if p is not None]
        sets = [named[(rels[p.file], p.name)] for p in places]
        tests = sorted(set.intersection(*sets)) if sets else []
        rel = rels[t.file]
        cls = classify(rel, root)[0]

        def dead(c) -> bool:
            """Unused by srcly's dead-code findings, or (one hop up) used only by code that is."""
            if {(rels[c.file], c.name), (rels[c.file], "*")} & unused:
                return True
            users = [u for u in t.callers if u.via == f"{c.file}:{c.line}"]
            return c.depth == 1 and len(t.callers) < 40 and bool(users) and all(dead(u) for u in users)

        skip = (
            f"a {cls} file" if cls != "code"
            else "a script (CLI parsers throw on purpose)" if "scripts" in PurePosixPath(rel).parts
            else "no code in the program calls it" if not t.callers
            else "srcly finds its file unreachable" if unused and (rel, "*") in unused
            else "only unused code calls it" if unused and all(dead(c) for c in t.callers if c.depth == 1)
            else ""
        )
        via = [
            (c.name, sorted(named[(rels[c.file], c.name)]))
            for c in t.callers
            if c.name.isidentifier() and c.depth == 1 and named[(rels[c.file], c.name)]
        ]
        # A comparator makes only an order, and a test of the code that sorts with it sees that order.
        # (For the other shapes a caller's test did not tell real hits from tested ones on the labels.)
        if not skip and t.shape == "comparator" and via:
            skip = f"a test of `{via[0][0]}`, which uses it, sees the order"
        out.append(
            Assessed(
                target=t,
                path=(engine_root / t.file).resolve(),
                points=sum(counted) if counted else None,
                parts=[p or 0 for p in parts],
                tests=tests,
                via=via,
                skip=skip,
            )
        )
    return out


def _points(path: Path, start: int, end: int) -> Optional[int]:
    found = scope_evidence.branches(str(path), start, end)
    if found is not None:
        return found["decision_points"]
    return 0 if path.suffix in SUFFIXES else None


def scan_tests(root: Path) -> list[str]:
    """The scan's test files, relative to ``root``."""
    import os

    out = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _TEST_SKIP and not d.startswith(".")]
        for name in files:
            rel = (Path(folder) / name).relative_to(root).as_posix()
            if name.endswith((*SUFFIXES, ".py")) and classify(rel, root)[0] == "test":
                out.append(rel)
    return sorted(out)


class PropertyTargetTool(Tool):
    """Starts an engine over the whole root, asks ``propertyTargets``, closes it, and assesses each target.
    ``start`` asks on a thread, so the engine can work beside the other checks."""

    rules = (RULE,)

    def __init__(self, root: Path, registry: Any = None, unused: Optional[set[tuple[str, str]]] = None) -> None:
        super().__init__(
            id="srcly-props",
            tool="srcly-props",
            label="srcly property targets",
            source="srcly defaults",
            root=root,
            extensions=SUFFIXES,
            timeout=timeout_for("srcly-props"),
        )
        self.registry = registry
        self.unused = unused
        """(path relative to the root, name) of code srcly found unused: an unused export, or ``*`` for an unreachable file."""
        self.asked: Optional[Future] = None
        self.started = 0

    def start(self) -> None:
        """The engine is a process of its own, and the request needs nothing from the other checks. ``check`` takes
        the answer, or raises what stopped it. Nothing waits for the engine when the caller stops first."""
        from app.services.symbols.index import _on_thread

        self.asked = _on_thread(self._ask)

    def _ask(self) -> Optional[PropertyTargetsResult]:
        """The engine's targets, or None where the rule does not apply."""
        from app.services.dataflow import availability
        from app.services.dataflow import engine as dataflow_engine
        from app.services.dataflow.engine import EngineError

        registry = self.registry or dataflow_engine.registry
        root = self.root.resolve()
        # A root with no TypeScript or JavaScript, or a Python root (a stray JS file in a Python backend): the rule
        # does not apply, whether or not Node is there. It checked no file, so its own count is N/A and the total is not.
        if availability.count_source_files(root, limit=1) == 0 or availability.provider(root) != "typescript":
            return None
        found = registry.probe(root)
        if not found.available:
            raise ToolFailed(found.message or found.reason or "the data-flow engine is unavailable")
        self.started = time.time_ns()
        try:
            raw = registry.run_once(root, "propertyTargets")
        except EngineError as exc:
            raise ToolFailed(f"data flow not analyzed: {exc.message}") from exc
        return PropertyTargetsResult.model_validate(raw)

    def check(self):
        root = self.root.resolve()
        result = self.asked.result() if self.asked else self._ask()
        if result is None:
            return [], []
        # The engine read its files while the checkers ran. An edit since then moves the lines ``assess`` reads: ask again.
        if self.asked and _changed(root, result.files, self.started):
            result = self._ask()
        # Only a run that got this far saves. Dated when the engine began to read: ``explain`` drops it for a file written since.
        data = {"root": str(root), "code": cache.code_stamp(), "result": result.model_dump()}
        saved.save(KIND, root, data, at_ns=self.started)
        findings = [
            Finding(
                path=str(a.path),
                line=a.target.line,
                end_line=a.target.endLine,
                column=1,
                rule=RULE,
                message=a.message(),
                severity="warning",
                tool=self.id,
            )
            for a in assess(root, root, result, scan_tests(root), self.unused)
            if a.finding
        ]
        checked = [str((root / f).resolve()) for f in result.files]
        # Code no tsconfig names (a browser extension's JS) was not checked: say so, so the count is partial, not a clean number.
        self.unread = {path: "outside every tsconfig" for path in _code_files(root) if path not in set(checked)}
        return findings, checked


def _changed(root: Path, files: Iterable[str], since_ns: int) -> bool:
    """Whether one of ``files`` was written at or after ``since_ns``, or is gone."""
    with inputs.recording() as reads:
        for f in files:
            inputs.note(root / f)
        inputs.stamp_changed_since(since_ns)
    return any(st is None or st == inputs.CHANGED_DURING_BUILD for st in reads.values())


def _code_files(root: Path) -> list[str]:
    """The root's TypeScript and JavaScript code files (no declarations, tests or generated files), as absolute paths."""
    from app.services.analysis import discover_files

    out = []
    for path in discover_files(root).files:
        if not path.endswith(SUFFIXES) or path.endswith((".d.ts", ".d.mts", ".d.cts")):
            continue
        resolved = str(Path(path).resolve())
        if classify(Path(resolved).relative_to(root).as_posix(), root)[0] == "code":
            out.append(resolved)
    return out


def for_symbol(root: Path, file: str, name: str, tests: Iterable[str]) -> Optional[Assessed]:
    """The saved target that ``name`` in ``file`` (relative to ``root``) is, or a part of, while the file is unchanged."""
    found = _newest_saved((root / file).resolve())
    if found is None:
        return None
    engine_root, rel, result = found
    mine = [
        t
        for t in result.targets
        if (t.file == rel and t.name == name) or (t.partner and t.partner.file == rel and t.partner.name == name)
    ]
    if not mine:
        return None
    one = result.model_copy(update={"targets": mine[:1]})
    return assess(root, engine_root, one, tests)[0]


def _newest_saved(path: Path) -> Optional[tuple[Path, str, PropertyTargetsResult]]:
    """
    The newest saved run that checked ``path`` and is not older than it: (its root, the file relative to it, the result).
    Not the nearest: a later run from a parent root may have dropped the target (its sort call moved). A run that did
    not check the file, or was saved in an older shape or by other srcly code, does not count.
    """
    best: Optional[tuple[float, Path, str, PropertyTargetsResult]] = None
    for folder in path.parents:
        hit = saved.load(KIND, folder, lambda d: d)
        if hit is None or hit.get("code") != cache.code_stamp():
            continue
        try:
            written = saved.cache_file(KIND, folder).stat().st_mtime
            result = PropertyTargetsResult.model_validate(hit["result"])
            engine_root = Path(hit["root"])
            rel = path.relative_to(engine_root).as_posix()
            if path.stat().st_mtime > written or rel not in result.files:
                continue
        except (OSError, KeyError, ValueError):
            continue
        if best is None or written > best[0]:
            best = (written, engine_root, rel, result)
    return best[1:] if best else None


def explain_line(a: Assessed) -> str:
    """The "Property" line of ``explain --at``; the same words the finding uses."""
    line = f"Property: {a.names} is a {SHAPE_LABEL[a.target.shape]} with {a.points_text()} ({a.target.evidence}). {a.law()[0].upper()}{a.law()[1:]}."
    if a.tests:
        return line + f" Named by {len(a.tests)} test {'file' if len(a.tests) == 1 else 'files'}: is that property tested?"
    if a.skip:
        return line + f" No finding: {a.skip}."
    if (a.points or 0) < MIN_POINTS:
        return line + f" No finding: under {MIN_POINTS} decision points."
    return line + f" No test names {'both' if a.target.partner else 'it'}: `{RULE}`. Read {'both functions' if a.target.partner else 'the function'} before writing the test.{a.reach()}"
