"""
Evidence ``explain`` reads from source on demand, for one file or symbol.

- ``branches``: what a symbol's CCN is made of (statements vs short-circuit and
  ternary operators) and where it nests deepest, from the analyzer's markers.
  A route table of ``a || b`` checks and a tangle of nested ``if``s can share a
  CCN; this tells them apart without a new ranked metric.
- ``tests``: test files that import or mock a module (``affected.importers``),
  and the lines that name a symbol. A name match is a lead, not proof that the test
  exercises the code.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from app.services import markers

# Decision points that are expressions, not control flow statements.
OPERATORS = frozenset({"&&", "||", "??", "and", "or", "?:"})


def branches(file_path: str, start: int, end: int) -> dict[str, Any] | None:
    """Decision points and nesting markers in ``start..end``; None when the analyzer marks none."""
    found = markers.collect_markers(file_path)
    points = [m for m in found.get("complexity", []) if start <= m["line"] <= end]
    if not points:
        return None
    kinds = Counter(m["note"] for m in points)
    operators = sum(n for kind, n in kinds.items() if kind in OPERATORS)
    # The file's deepest blocks, as the whole-file Nesting overlay marks them.
    blocks = found.get("max_nesting_depth", [])
    cutoff = markers.nesting_cutoff(max((m["amount"] for m in blocks), default=0))
    nests = [(m["amount"], m["line"]) for m in blocks if start <= m["line"] <= end and m["amount"] >= cutoff]
    nests.sort(key=lambda d: (-d[0], d[1]))
    return {
        "decision_points": len(points),
        "operators": operators,
        "kinds": dict(kinds.most_common()),
        "deepest": [{"line": line, "depth": depth} for depth, line in nests[:3]],
        "by_depth": dict(sorted(Counter(depth for depth, _ in nests).items())),
    }


# Below this many decision points, a share of operators says nothing about shape.
SHAPE_MIN_POINTS = 10


def branches_line(b: dict[str, Any]) -> str:
    if "na" in b:
        return f"Branches: N/A ({b['na']})."
    total, ops = b["decision_points"], b["operators"]
    statements = ", ".join(f"{n} {kind}" for kind, n in b["kinds"].items() if kind not in OPERATORS)
    operators = ", ".join(f"{n} `{kind}`" for kind, n in b["kinds"].items() if kind in OPERATORS)
    parts = [p for p in (statements, operators) if p]
    noun = "decision point" if total == 1 else "decision points"
    nested = b.get("nested_symbols") or 0
    within = f", including {nested} nested {'function' if nested == 1 else 'functions'}" if nested else ""
    line = f"Branches: {total} {noun} ({'; '.join(parts)}{within})."
    if b["deepest"]:
        deepest = ", ".join(f"line {d['line']} (depth {d['depth']})" for d in b["deepest"])
        line += f" Deepest: {deepest}."
    if total >= SHAPE_MIN_POINTS and ops * 2 > total:
        line += " Most of the CCN is short-circuit and ternary operators, not nested control flow."
    return line


def tests(root: Path, test_files: Iterable[str], *, module: str, symbol: str | None = None) -> dict[str, Any]:
    """
    Every test file that imports or mocks ``module`` (``affected.importers``, from the Git root: the
    list ``refs`` gives), ranked by the lines that name ``symbol``. ``test_files`` are the scan's
    tests (``root``-relative), read only to count those that name ``symbol`` without importing it.
    """
    from app.services import affected

    top, [at] = affected.git_root(root, [module])
    found = affected.importers(top, [at])
    stem = PurePosixPath(module).stem
    if stem in ("index", "__init__"):
        stem = PurePosixPath(module).parent.name
    # The import or mock line of the module, where a file has no symbol to look for.
    mention = re.compile(rf"(?:\bimport\b|\bfrom\b|\brequire\(|\.(?:do)?[mM]ock\().*\b{re.escape(stem)}\b")
    word = re.compile(rf"\b{re.escape(symbol)}\b") if symbol else None
    hits = []
    for rel, reasons in found.items():
        lines = _lines(top / rel)
        named = [i for i, line in enumerate(lines, 1) if (word or mention).search(line)]
        hits.append({"path": rel, "line": named[0] if named else None, "lines": len(named), "reasons": reasons})
    # Most mentions first: the likeliest test for it.
    hits.sort(key=lambda h: (-h["lines"], h["path"]))
    importing = {(top / h["path"]).resolve() for h in hits}
    name_only = 0
    if word:
        for rel in test_files:
            if (root / rel).resolve() not in importing and any(word.search(line) for line in _lines(root / rel)):
                name_only += 1
    return {
        "by": "symbol" if symbol else "import",
        "module": stem,
        "name": symbol or stem,
        "files": hits,
        "name_only": name_only,
    }


def named_by(root: Path, test_files: Iterable[str], wanted: Iterable[tuple[str, str]]) -> dict[tuple[str, str], set[Path]]:
    """
    For each ``(module, symbol)``: the test files with a line that names ``symbol``, as absolute
    paths. The same tests ``tests`` reads (those that import or mock ``module``, and the scan's
    ``test_files``), for many symbols with one import graph.
    """
    from app.services import affected

    wanted = list(dict.fromkeys(wanted))
    modules = sorted({module for module, _ in wanted})
    top, at = affected.git_root(root, modules)
    found = affected.importers(top, at)
    importing: dict[str, set[Path]] = {}
    for rel, reasons in found.items():
        for reason in reasons:
            importing.setdefault(reason["file"], set()).add((top / rel).resolve())
    scan = {(root / rel).resolve() for rel in test_files}
    index = {module: i for i, module in enumerate(modules)}
    texts: dict[Path, str] = {}
    words: dict[Path, set[str]] = {}
    out: dict[tuple[str, str], set[Path]] = {}
    for module, symbol in wanted:
        candidates = importing.get(at[index[module]], set()) | scan
        for path in candidates - texts.keys():
            texts[path] = _text(path)
        if WORD.fullmatch(symbol):
            # `\bsymbol\b` on an all-word symbol matches exactly a whole run of word characters.
            for path in candidates - words.keys():
                words[path] = set(WORD.findall(texts[path]))
            out[(module, symbol)] = {path for path in candidates if symbol in words[path]}
        else:
            word = re.compile(rf"\b{re.escape(symbol)}\b")
            out[(module, symbol)] = {path for path in candidates if word.search(texts[path])}
    return out


WORD = re.compile(r"\w+")


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _lines(path: Path) -> list[str]:
    return _text(path).splitlines()


def tests_line(t: dict[str, Any]) -> str:
    module = f"`{t['module']}`"
    files = t["files"]
    mocks = any(r["by"] == "mocks" for f in files for r in f["reasons"])
    verb = "import or mock" if mocks else "import"
    if not files:
        others = f"; {_tests(t['name_only'], 'names')} `{t['name']}` without importing it" if t["name_only"] else ""
        return f"Tests: no test file imports or mocks {module}{others}."

    def row(h: dict[str, Any]) -> str:
        at = f"`{h['path']}:{h['line']}`" if h["line"] else f"`{h['path']}`"
        if t["by"] != "symbol":
            return at
        return f"{at} ({h['lines']} {'line names' if h['lines'] == 1 else 'lines name'} `{t['name']}`)" if h["lines"] else f"{at} (does not name `{t['name']}`)"

    line = f"Tests that {verb} {module} ({len(files)}): {', '.join(row(h) for h in files)}."
    return line + (" A name match, not proof the test runs it." if t["by"] == "symbol" else "")


def _tests(n: int, verb: str) -> str:
    """``1 test file imports`` / ``3 test files import``."""
    return f"{n} test file {verb}" if n == 1 else f"{n} test files {verb.removesuffix('s')}"
