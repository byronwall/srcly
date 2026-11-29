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

from app.services.deps.typescript_deps import TS_EXTENSIONS

_TEST_CALLS = {"describe", "it", "test", "suite", "context"}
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
    ts = [root / r for r in rels if Path(r).suffix in TS_EXTENSIONS]
    py = [root / r for r in rels if Path(r).suffix == ".py"]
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

    lang = TSX_LANGUAGE if rel.endswith((".tsx", ".jsx")) else TYPESCRIPT_LANGUAGE
    tree = Parser(lang).parse(text.encode("utf-8"))
    out: Dict[str, List[Anchor]] = {}
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        if node.type != "call_expression" or not _is_test_callee(node.child_by_field_name("function")):
            continue
        args = node.child_by_field_name("arguments")
        first = args.named_children[0] if args is not None and args.named_children else None
        title = _static_string(first)
        if title is not None:
            line = node.start_point[0] + 1
            out.setdefault(title, []).append(Anchor("test", title, line, node.end_point[0] + 1, "title"))
    return out


def _is_test_callee(fn) -> bool:
    if fn is None:
        return False
    if fn.type == "identifier":
        return fn.text.decode() in _TEST_CALLS
    if fn.type == "member_expression":
        return _is_test_callee(fn.child_by_field_name("object"))
    if fn.type == "call_expression":
        # test.each(rows)("title"): the factory must be an `.each` on a test call.
        inner = fn.child_by_field_name("function")
        return (
            inner is not None
            and inner.type == "member_expression"
            and (inner.child_by_field_name("property") or inner).text.decode() == "each"
            and _is_test_callee(inner.child_by_field_name("object"))
        )
    return False


def _static_string(node) -> str | None:
    if node is None or node.type not in ("string", "template_string"):
        return None
    if any(c.type == "template_substitution" for c in node.named_children):
        return None
    return _UNESCAPE_RE.sub(r"\1", node.text.decode("utf-8")[1:-1])
