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

_TITLE_RE = re.compile(
    r"""(?<![\w$.])(?:describe|it|test|suite|context)(?:\.\w+)*\s*\(\s*"""
    r"""(?:'((?:\\.|[^'\\\n])*)'|"((?:\\.|[^"\\\n])*)"|`((?:\\.|[^`\\$])*)`)"""
)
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


def test_titles(text: str) -> Dict[str, List[Anchor]]:
    """``{title: [Anchor]}`` for every static test suite or case title in a TS/JS test file."""
    out: Dict[str, List[Anchor]] = {}
    for m in _TITLE_RE.finditer(text):
        raw = next((g for g in m.groups() if g is not None), "")
        title = _UNESCAPE_RE.sub(r"\1", raw)
        line = text.count("\n", 0, m.start()) + 1
        out.setdefault(title, []).append(Anchor("test", title, line, line, "title"))
    return out
