"""
``untested-property-target``: a pure function whose shape implies a property a
test could check, with 3 or more decision points and no test that names it
(TASK-0115).

The TypeScript engine (``propertyTargets``) and the Python source analyzer
(``app.services.python.property_targets``) find pure functions with a shape:
a round trip (an inverse pair, scored as one target), a comparator passed to a
sort, a Python sort key, an idempotent cleanup, or a string parser. This module adds decision
points from the branch markers (``scope_evidence.branches``), the tests that
name the function (``scope_evidence.named_by``), and the file's class. The
finding names the property as a starting point; the value proof found that a
contract read off the shape alone is often too broad.

Only ``srcly findings`` runs it. Its last result per root is saved, and ``explain --at`` reads it for
a "Property" line while the file and srcly's own code are unchanged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Optional

from pydantic import BaseModel

from app.services import cache, scope_evidence
from app.services.dataflow import saved
from app.services.dataflow.models import PropertyTargetsResult
from app.services.file_classes import classify
from app.services.findings.model import Finding
from app.services.findings.tools import Tool, ToolFailed, timeout_for
from app.services.python import property_targets as python_targets

RULE = "untested-property-target"
MIN_POINTS = 3
KIND = "property-targets"
READS = "JavaScript, TypeScript and Python"
"""The languages the rule reads: ``srcly findings`` names them when it checked no file, so N/A is not read as "nothing to test"."""
JS_SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
SUFFIXES = (*JS_SUFFIXES, ".py")
_TEST_SKIP = {"node_modules", ".git", "dist", "build", "coverage", ".venv", "venv", "__pycache__"}

SHAPE_LABEL = {
    "round-trip": "round trip",
    "comparator": "comparator",
    "sort-key": "sort key",
    "idempotent": "idempotent cleanup",
    "parser": "string parser (fuzz target)",
}


@dataclass
class Assessed:
    """A target with what the scan adds."""

    target: python_targets.Target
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
        python = t.file.endswith(".py")
        if t.shape == "round-trip" and t.partner:
            # On a decoded value, so it runs as printed and holds for a parser that normalizes.
            some = " that is not None" if python and t.returns.endswith("| None") else ""
            return f"for p = {t.name}(s){some}, {t.name}({t.call or t.partner.name + '(p)'}) equals p"
        if t.shape == "comparator":
            nulls = ", nulls sort to one end" if t.nullable else ""
            return f"antisymmetric, transitive, {t.name}(a, a) is 0{nulls}"
        if t.shape == "sort-key":
            return f"for any a and b, {t.name}(a) and {t.name}(b) compare without raising"
        if t.shape == "idempotent":
            return f"{t.name}({t.name}(x)) equals {t.name}(x)"
        if python:
            if t.call:
                return f"for any string and any position in it, {t.name}(text, {t.call}) raises nothing but ValueError"
            given = "any list of strings" if re.match(r"\(\w+: [Ll]ist\[str\]", t.signature) else "any string"
            well = "" if t.returns in ("str", "bytes") else f", and every result is a well-formed {t.returns}"
            return f"on {given}, raises nothing but ValueError{well}"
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


class PropertyScan(BaseModel):
    """What both analyzers found, as it is saved."""

    files: list[str]
    targets: list[python_targets.Target]


def assess(
    root: Path, engine_root: Path, result: PropertyScan, test_files: Iterable[str], unused: Optional[set[tuple[str, str]]] = None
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
            wanted.extend((rel_of(place.file), part) for part in place.name.split("."))
        for c in t.callers:
            # `(module code)` and `a, b` holders are no name a test can import.
            if c.name.isidentifier():
                wanted.append((rel_of(c.file), c.name))
            else:
                rel_of(c.file)
    named = scope_evidence.named_by(root, test_files, wanted) if wanted else {}
    # Only a Python test can name Python code: a TypeScript test's `parse` is another function.
    named = {key: {p for p in found if not key[0].endswith(".py") or p.suffix == ".py"} for key, found in named.items()}
    out = []
    for t in result.targets:
        places = (t, t.partner) if t.partner else (t,)
        parts = [_points(engine_root / p.file, p.line, p.endLine) for p in places]
        counted = [p for p in parts if p is not None]
        # A Python method: a test that names its class and the method.
        sets = [named[(rels[p.file], part)] for p in places for part in p.name.split(".")]
        tests = sorted(set.intersection(*sets)) if sets else []
        rel = rels[t.file]
        cls = classify(rel, root)[0]
        python = t.file.endswith(".py")
        # A public Python function may be a library's entry point; a private one that no code uses is dead.
        uncalled = not t.callers and (not python or all(p.name.startswith("_") for p in places))

        def dead(c) -> bool:
            """Unused by srcly's dead-code findings, or (one hop up) used only by code that is."""
            if {(rels[c.file], c.name), (rels[c.file], "*")} & unused:
                return True
            users = [u for u in t.callers if u.via == f"{c.file}:{c.line}"]
            return c.depth == 1 and len(t.callers) < 40 and bool(users) and all(dead(u) for u in users)

        skip = (
            f"a {cls} file" if cls != "code"
            else "a script (CLI parsers throw on purpose)" if "scripts" in PurePosixPath(rel).parts
            else "no code in the program calls it" if uncalled
            else "srcly finds its file unreachable" if not python and unused and (rel, "*") in unused
            else "only unused code calls it" if unused and t.callers and all(dead(c) for c in t.callers if c.depth == 1)
            else ""
        )
        via = [
            (c.name, sorted(named[(rels[c.file], c.name)]))
            for c in t.callers
            if c.name.isidentifier() and c.depth == 1 and named[(rels[c.file], c.name)]
        ]
        # A comparator or sort key makes only an order, and a test of the code that sorts with it sees that order.
        # (For the other shapes a caller's test did not tell real hits from tested ones on the labels.)
        if not skip and t.shape in ("comparator", "sort-key") and via:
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
            if name.endswith(SUFFIXES) and classify(rel, root)[0] == "test":
                out.append(rel)
    return sorted(out)


class PropertyTargetTool(Tool):
    """Read Python source and ask the TypeScript engine for JavaScript and TypeScript targets."""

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
        self.result: Optional[PropertyScan] = None
        """The last run's targets, for ``srcly findings --starter``."""

    def check(self):
        from app.services.dataflow import availability

        root = self.root.resolve()
        code = _code_files(root)
        found = python_targets.read(root, [p for p in code if p.suffix == ".py"])
        targets, files, self.unread = found.targets, found.files, found.unread
        js_files = [p for p in code if p.suffix in JS_SUFFIXES]
        # The provider is chosen from the files, with or without Node: a Python project's stray JS is not analyzed.
        if availability.provider(root) != "typescript":
            self.unread.update({str(p): "JavaScript in a Python project" for p in js_files})
        elif availability.count_source_files(root, limit=1):
            try:
                ts = self._typescript(root)
            except ToolFailed as exc:
                if not files:
                    raise
                self.unread.update({str(p): str(exc) for p in js_files})
            else:
                files.extend(ts.files)
                targets.extend(python_targets.Target.model_validate(t.model_dump()) for t in ts.targets)
                # Code no tsconfig names (a browser extension's JS) was not checked: say so, so the count is partial.
                checked = {str((root / f).resolve()) for f in ts.files}
                self.unread.update({str(p): "outside every tsconfig" for p in js_files if str(p) not in checked})
        if not files:
            # Nothing was read: a count of 0 would not be true, and N/A with the reason is.
            if self.unread:
                path, reason = next(iter(self.unread.items()))
                raise ToolFailed(f"could not check {Path(path).name}: {reason}")
            return [], []
        if found.unannotated:
            one = found.unannotated == 1
            self.notes = {RULE: f"{found.unannotated} Python {'function has' if one else 'functions have'} a parameter or result with no annotation: no shape was looked for in {'it' if one else 'them'}."}
        tests = scan_tests(root)
        result = self.result = PropertyScan(files=files, targets=targets)
        saved.save(KIND, root, {"root": str(root), "code": cache.code_stamp(), "result": result.model_dump()})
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
            for a in assess(root, root, result, tests, self.unused)
            if a.finding
        ]
        # Test files are read for the names in them: left out, they would read as files the rule missed.
        return findings, [str((root / f).resolve()) for f in [*result.files, *(t for t in tests if t.endswith(SUFFIXES))]]

    def _typescript(self, root: Path) -> PropertyTargetsResult:
        from app.services.dataflow import engine as dataflow_engine
        from app.services.dataflow.engine import EngineError

        registry = self.registry or dataflow_engine.registry
        found = registry.probe(root)
        if not found.available:
            raise ToolFailed(found.message or found.reason or "the data-flow engine is unavailable")
        try:
            return PropertyTargetsResult.model_validate(registry.run_once(root, "propertyTargets"))
        except EngineError as exc:
            raise ToolFailed(f"data flow not analyzed: {exc.message}") from exc


def _code_files(root: Path) -> list[Path]:
    """Code files for the rule (excluding declarations, tests and generated files)."""
    from app.services.analysis import discover_files

    out = []
    for path in discover_files(root).files:
        if not path.endswith(SUFFIXES) or path.endswith((".d.ts", ".d.mts", ".d.cts")):
            continue
        resolved = Path(path).resolve()
        if resolved.is_relative_to(root) and classify(resolved.relative_to(root).as_posix(), root)[0] == "code":
            out.append(resolved)
    return out


def for_symbol(root: Path, file: str, name: str, tests: Iterable[str]) -> Optional[Assessed]:
    """The saved target that ``name`` in ``file`` (relative to ``root``) is, or a part of, while the file is unchanged."""
    found = _newest_saved((root / file).resolve())
    if found is None:
        return None
    engine_root, rel, result = found

    def named(match) -> list:
        return [t for t in result.targets if any(p.file == rel and match(p.name) for p in (t, t.partner) if p)]

    # A method is saved as ``Class.method`` and asked for by its own name: two classes with one would be a guess.
    mine = named(lambda n: n == name)
    if not mine and len(methods := named(lambda n: n.endswith(f".{name}"))) == 1:
        mine = methods
    if not mine:
        return None
    one = result.model_copy(update={"targets": mine[:1]})
    return assess(root, engine_root, one, tests)[0]


def _newest_saved(path: Path) -> Optional[tuple[Path, str, PropertyScan]]:
    """
    The newest saved run that checked ``path`` and is not older than it: (its root, the file relative to it, the result).
    Not the nearest: a later run from a parent root may have dropped the target (its sort call moved). A run that did
    not check the file, or was saved in an older shape or by other srcly code, does not count.
    """
    best: Optional[tuple[float, Path, str, PropertyScan]] = None
    for folder in path.parents:
        hit = saved.load(KIND, folder, lambda d: d)
        if hit is None or hit.get("code") != cache.code_stamp():
            continue
        try:
            written = saved.cache_file(KIND, folder).stat().st_mtime
            result = PropertyScan.model_validate(hit["result"])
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
