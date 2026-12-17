"""
A step's ``cite``: the code that makes it break. ``cite: app/src/lib/fixed-game.ts::SEGMENTS`` names a file and a
symbol in it; a step may give one cite or a list.

A cite resolves when the file is in the repo and the symbol is in it: a declaration from srcly's symbol index
(``SEGMENTS``, or a member such as ``scheduleActionHandlers.publishSchedule``, which ``publishSchedule`` also finds
when it is the only member of that name), else the name as a whole word in the file's code, comments left out (a local such as
``earlierGameIds``). Each resolved cite carries the line, so the view and ``show`` can point at it.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.services.capabilities import anchors

SEP = "::"

def tree(text: str, rel: str):
    """The file parsed with tree-sitter, or None for a file it does not read (only TS, JS and Python files are)."""
    from tree_sitter import Language, Parser

    from app.services.deps.typescript_deps import TS_EXTENSIONS
    from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE

    suffix = Path(rel).suffix
    if suffix == ".py":
        import tree_sitter_python

        lang = Language(tree_sitter_python.language())
    elif suffix in TS_EXTENSIONS:
        # TypeScript files parse as TS (``<T>x`` casts); every other file allows JSX, as the symbol extractor does.
        lang = TYPESCRIPT_LANGUAGE if suffix in (".ts", ".mts", ".cts") else TSX_LANGUAGE
    else:
        return None
    return Parser(lang).parse(text.encode("utf-8"))


def code_text(text: str, rel: str = "") -> str:
    """
    A file's text with its comments blanked out, so a name left in a comment after a rename does not count as code.
    The parser finds the comments, so a regex literal or JSX text that looks like a quote or a comment cannot fool it.
    Newlines stay, so line numbers do not move. A file the parser does not read comes back as it is.
    """
    parsed = tree(text, rel)
    if parsed is None:
        return text
    data = bytearray(text.encode("utf-8"))
    stack = [parsed.root_node]
    while stack:
        node = stack.pop()
        if node.type == "comment":
            data[node.start_byte : node.end_byte] = bytes(b if b == 0x0A else 0x20 for b in data[node.start_byte : node.end_byte])
        else:
            stack.extend(node.children)
    return data.decode("utf-8")


def parse(raw: Any) -> List[str]:
    """A step's ``cite`` as a list of strings: one cite or a list of them."""
    items = raw if isinstance(raw, list) else [raw] if raw is not None else []
    return [str(c).strip() for c in items if str(c).strip()]


class Resolver:
    """Resolves cites against one repo, reading each file and its declarations once."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._decls: Dict[str, Optional[Dict[str, List[anchors.Anchor]]]] = {}
        self._text: Dict[str, Optional[str]] = {}

    def read(self, rel: str) -> Optional[str]:
        """A repo file's text, or None when it is not a file in the repo. Read once per load."""
        if rel not in self._text:
            try:
                path = (self.root / rel).resolve()
                ok = path.is_relative_to(self.root.resolve()) and path.is_file()
                self._text[rel] = path.read_text(encoding="utf-8", errors="replace") if ok else None
            except OSError:
                self._text[rel] = None
        return self._text[rel]

    def _declarations(self, rel: str) -> Dict[str, List[anchors.Anchor]]:
        if rel not in self._decls:
            self._decls[rel] = anchors.declarations(self.root, [rel]).get(rel, {}) if anchors.supported(rel) else {}
        return self._decls[rel] or {}

    def resolve(self, cite: str) -> Dict[str, Any]:
        """``{cite, file, symbol, found, line, kind, fix}``: ``kind`` is declaration or name; ``fix`` says what to write when not found."""
        rel, _, symbol = cite.partition(SEP)
        rel, symbol = rel.strip(), symbol.strip()
        out: Dict[str, Any] = {"cite": cite, "file": rel, "symbol": symbol or None, "found": False, "line": None, "kind": None}
        if not rel or not symbol:
            out["fix"] = "cite: <file>::<symbol>   # a repo path, two colons, a name declared or used in that file"
            return out
        text = self.read(rel)
        if text is None:
            out["fix"] = f"{rel} is not a file in this repo; give the path from the repo root"
            return out
        decls = self._declarations(rel)
        hits = decls.get(symbol) or []
        if not hits:
            members = [name for name in decls if name.endswith("." + symbol)]
            if len(members) == 1:
                hits = decls[members[0]]
        if hits:
            return {**out, "found": True, "line": hits[0].line, "kind": "declaration"}
        code = code_text(text, rel)
        m = re.search(rf"(?<![\w$]){re.escape(symbol)}(?![\w$])", code)
        if m:
            return {**out, "found": True, "line": code.count("\n", 0, m.start()) + 1, "kind": "name"}
        near = difflib.get_close_matches(symbol, sorted(decls), n=1, cutoff=0.6)
        out["fix"] = f"did you mean {rel}{SEP}{near[0]}?" if near else f"no declaration or name {symbol!r} in {rel}"
        return out
