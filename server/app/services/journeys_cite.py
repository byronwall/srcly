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

# A string literal (kept: a name or a label in a string is the code's own text) or a comment (blanked out).
_CODE_RE = re.compile(r'("(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`(?:[^`\\]|\\.)*`)|(//[^\n]*|/\*[\s\S]*?\*/)')
_PY_RE = re.compile(r'("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\')|(#[^\n]*)')


def code_text(text: str, rel: str = "") -> str:
    """
    A file's text with its comments blanked out, so a name or a label left in a comment after a rename does not
    count as code. Strings stay; each line keeps its length, so line numbers do not move.
    """
    rx = _PY_RE if rel.endswith(".py") else _CODE_RE
    return rx.sub(lambda m: m.group(1) if m.group(1) is not None else re.sub(r"[^\n]", " ", m.group(2)), text)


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

    def _read(self, rel: str) -> Optional[str]:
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
        text = self._read(rel)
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
        m = re.search(rf"(?<![\w$]){re.escape(symbol)}(?![\w$])", code_text(text, rel))
        if m:
            return {**out, "found": True, "line": text.count("\n", 0, m.start()) + 1, "kind": "name"}
        near = difflib.get_close_matches(symbol, sorted(decls), n=1, cutoff=0.6)
        out["fix"] = f"did you mean {rel}{SEP}{near[0]}?" if near else f"no declaration or name {symbol!r} in {rel}"
        return out
