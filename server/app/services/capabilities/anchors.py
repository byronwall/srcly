"""
What an ``only:`` name can point at inside one file: a declaration from the symbol index's own
extractors, or (for a test reference) a static test title.

A declaration name is its qualified name in the file: ``groupRows`` for a top-level function,
``Store.bump`` for a member. TypeScript's type and value of one name (``A`` and ``A@type``) are one
declaration here, because a person writing ``only: [A]`` means the name.

A test title is the literal first argument of ``describe``, ``it``, ``test``, ``suite`` or
``context`` (with modifiers such as ``.only``, ``.each`` or Playwright's ``test.describe``). A
template literal with ``${...}`` is not static and never matches. Python test functions and classes
are declarations already.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List

from app.services.capabilities import summaries
from app.services.deps.typescript_deps import TS_EXTENSIONS

_TEST_CALLS = {"describe", "it", "test", "suite", "context"}
# Members that still register a test or suite (`it.only`, Playwright's `test.describe.serial`).
# Anything else (`test.step`, `test.describe.configure`, `test.use`) is a helper, never a test.
# `test.fail("title", fn)` is a test; `test.fail()` with no title is an annotation and has no static title.
_TEST_MODIFIERS = {"only", "skip", "todo", "fixme", "fail", "fails", "concurrent", "sequential", "shuffle", "serial", "parallel", "describe", "failing"}
# Factories called with options first, then the title: `test.each(rows)("title")`, `it.skipIf(x)("title")`.
_TEST_FACTORIES = {"each", "for", "skipIf", "runIf"}
_UNESCAPE_RE = re.compile(r"\\(.)")


@dataclass(frozen=True)
class Anchor:
    kind: str  # "declaration" or "test"
    name: str
    line: int
    end_line: int
    detail: str  # symbol kind, or "title"

    def to_json(self) -> Dict[str, object]:
        return {"kind": self.kind, "name": self.name, "line": self.line, "end_line": self.end_line, "detail": self.detail}


def supported(rel: str) -> bool:
    suffix = Path(rel).suffix
    return suffix in TS_EXTENSIONS or suffix == ".py"


def declarations(root: Path, rels: Iterable[str]) -> Dict[str, Dict[str, List[Anchor]]]:
    """``{rel: {qualified name: [Anchor]}}`` for the TS and Python files among ``rels`` under ``root``."""
    rels = list(dict.fromkeys(rels))
    # A path that resolves outside the repo is never handed to a parser: it has no declarations.
    inside = [r for r in rels if summaries.read_bytes(root, r) is not None]
    ts = [root / r for r in inside if Path(r).suffix in TS_EXTENSIONS]
    py = [root / r for r in inside if Path(r).suffix == ".py"]
    parts = []
    if ts:
        from app.services.symbols.typescript import extract_ts

        parts.extend(extract_ts(root, ts)[0])
    if py:
        from app.services.symbols.python import extract_py

        parts.extend(extract_py(root, py)[0])
    out: Dict[str, Dict[str, List[Anchor]]] = {r: {} for r in rels if supported(r)}
    for part in parts:
        grouped: Dict[str, list] = {}
        for s in part.symbols:
            if s.kind != "module" and s.qualified:
                grouped.setdefault(s.qualified.removesuffix("@type"), []).append(s)
        table = out.setdefault(part.file, {})
        for name, syms in grouped.items():
            # One name's type (``A@type``) and value (``A``) are one declaration: keep the value.
            if len(syms) == 2 and sum(s.qualified.endswith("@type") for s in syms) == 1:
                syms = [s for s in syms if not s.qualified.endswith("@type")]
            table[name] = [Anchor("declaration", name, s.line, s.end_line, s.kind) for s in syms]
    return out


def test_titles(text: str, rel: str = "x.ts") -> Dict[str, List[Anchor]]:
    """``{title: [Anchor]}`` for every static test suite or case title in a TS/JS test file.

    Parsed with tree-sitter, so a commented-out test or a title inside a string never counts. The
    callee is ``describe``/``it``/``test``/``suite``/``context``, a member chain on one of them
    (``test.describe``, ``it.only``), or a parameterized factory (``test.each(rows)("title")``).
    The first argument must be a plain string or a template literal with no ``${...}``.
    """
    from tree_sitter import Parser

    from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE

    # TypeScript files parse as TS (``<T>x`` casts); every other file allows JSX, as the symbol extractor does.
    lang = TYPESCRIPT_LANGUAGE if rel.endswith((".ts", ".mts", ".cts")) else TSX_LANGUAGE
    tree = Parser(lang).parse(text.encode("utf-8"))
    out: Dict[str, List[Anchor]] = {}
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        if node.type != "call_expression" or not _is_test_callee(node.child_by_field_name("function")):
            continue
        args = node.child_by_field_name("arguments")
        named = [c for c in args.named_children if c.type != "comment"] if args is not None else []
        first = named[0] if named else None
        title = _static_string(first)
        if title is not None:
            line = node.start_point[0] + 1
            out.setdefault(title, []).append(Anchor("test", title, line, node.end_point[0] + 1, "title"))
    return out


def test_outline(text: str, rel: str = "x.ts") -> List[Dict[str, object]]:
    """The tests in a TS/JS test file in source order: ``{title, line, suite, depth}`` per call.

    ``suite`` is a ``describe``/``suite``/``context`` block (or ``test.describe``); ``depth`` counts the
    test calls around it. A title with ``${...}`` is not static: ``title`` is None, so a reader can
    count it without guessing its text.
    """
    from tree_sitter import Parser

    from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE

    lang = TYPESCRIPT_LANGUAGE if rel.endswith((".ts", ".mts", ".cts")) else TSX_LANGUAGE
    tree = Parser(lang).parse(text.encode("utf-8"))
    out: List[Dict[str, object]] = []

    # Depth-first in source order, without recursion: a long expression chain nests deep.
    stack = [(tree.root_node, 0)]
    while stack:
        node, depth = stack.pop()
        fn = node.child_by_field_name("function") if node.type == "call_expression" else None
        if fn is not None and _is_test_callee(fn):
            args = node.child_by_field_name("arguments")
            named = [c for c in args.named_children if c.type != "comment"] if args is not None else []
            out.append({"title": _static_string(named[0] if named else None), "line": node.start_point[0] + 1, "suite": _is_suite(fn), "depth": depth})
            depth += 1
        stack.extend((c, depth) for c in reversed(node.children))
    return out


def _is_suite(fn) -> bool:
    """A test callee that groups tests: ``describe``, ``suite``, ``context``, or a chain through one."""
    names = {n.decode() for n in re.findall(rb"[A-Za-z_]+", fn.text)}
    return bool(names & {"describe", "suite", "context"})


def _is_test_callee(fn) -> bool:
    if fn is None:
        return False
    if fn.type == "identifier":
        return fn.text.decode() in _TEST_CALLS
    if fn.type == "member_expression":
        prop = fn.child_by_field_name("property")
        return prop is not None and prop.text.decode() in _TEST_MODIFIERS and _is_test_callee(fn.child_by_field_name("object"))
    if fn.type == "call_expression":
        inner = fn.child_by_field_name("function")
        prop = inner.child_by_field_name("property") if inner is not None and inner.type == "member_expression" else None
        return prop is not None and prop.text.decode() in _TEST_FACTORIES and _is_test_callee(inner.child_by_field_name("object"))
    return False


def _static_string(node) -> str | None:
    if node is None or node.type not in ("string", "template_string"):
        return None
    if any(c.type == "template_substitution" for c in node.named_children):
        return None
    return _UNESCAPE_RE.sub(r"\1", node.text.decode("utf-8")[1:-1])
