"""srcly's own TypeScript rules, on every TS file.

Five tree-sitter rules that need no type information and no config:

- ``explicit-any``: an explicit ``any`` type;
- ``ts-ignore-without-reason``: ``@ts-ignore`` / ``@ts-expect-error`` with no
  explanation after it;
- ``ts-nocheck``: ``@ts-nocheck``, which turns checking off for the file;
- ``non-null-chain``: two or more non-null assertions (``a!.b!``) in one
  member/call chain;
- ``comment-restates-code``: a one-line ``//`` comment whose words (2 to 7,
  filler words such as "the" left out) all appear in the code tokens of the
  next line (identifiers split at camelCase, and keywords such as ``return``), as in ``// get the user`` over ``const user = getUser(id)``. Its
  message starts with ``[low]``: it is noise, not a defect. Left alone when
  the comment gives a reason (``because``, ``if``, ``must``, ...), carries a
  marker (``TODO``, ``eslint``, a link), is a section divider (``// ---- x ----``), or heads a list of keys or exports.

All are warnings: they flag type-safety escapes, not broken code.

A project ``tsc`` reports none of these, so it never switches them off. A
project ``eslint`` with the matching rule on reports the same place under its
own rule name too: srcly keeps its finding, so a rule that did not fire there
(an option, an override, an inline disable) hides nothing.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Optional

from app.services.findings.model import Finding
from app.services.findings.tools import Tool, ToolTimeout, timeout_for
from app.services.findings.typescript import TS_EXTENSIONS  # .mts and .cts too
NON_NULL_RUN = 2

_CHAIN = frozenset({"member_expression", "call_expression", "subscript_expression", "non_null_expression"})
_DIRECTIVE = re.compile(r"@ts-(ignore|expect-error|nocheck)\b")
RESTATES = "comment-restates-code"
# Filler words that no identifier spells.
_STOP = frozenset({"a", "the", "an", "of", "to", "this", "that", "it", "its", "is", "are", "be", "and", "then"})
_REASON_WORDS = re.compile(r"\b(because|since|so that|otherwise|unless|must|never|avoid|why|when|if|until|instead|only)\b", re.I)
# Tool and task markers, links, and section dividers (`// ---- inline edit ----`).
_MARKERS = re.compile(r"eslint|oxlint|biome|prettier|@ts-|TODO|FIXME|NOTE|XXX|HACK|https?:|srcly:|---|===|\*\*\*|###")
_TEXT_NODES = frozenset({"string", "template_string", "regex", "string_fragment", "comment", "regex_pattern"})
_KEY_LISTS = frozenset({
    "object", "object_pattern", "object_type", "interface_body", "enum_body", "export_clause", "named_imports", "class_body",
})
_REASON = re.compile(r"[A-Za-z]{3,}")
def _parser(path: str):
    from tree_sitter import Parser

    from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE

    return Parser(TSX_LANGUAGE if path.endswith(".tsx") else TYPESCRIPT_LANGUAGE)


def _chain_head(node) -> object:
    """The first child along a chain (the object of ``a.b``, the callee of ``f()``)."""
    return node.children[0] if node.children else None


def _non_null_in_chain(node) -> int:
    count = 0
    while node is not None and node.type in _CHAIN:
        if node.type == "non_null_expression":
            count += 1
        node = _chain_head(node)
    return count


def _is_chain_top(node) -> bool:
    """No enclosing chain link continues this chain (so each chain is counted once)."""
    parent = node.parent
    return not (parent is not None and parent.type in _CHAIN and _chain_head(parent) == node)


def _stem(word: str) -> str:
    """``formatted`` → ``format``, ``users`` → ``user``, ``loading`` → ``load``."""
    if len(word) > 4:
        word = re.sub(r"(ing|ed|es|s)$", "", word)
        word = re.sub(r"([b-df-hj-np-tv-z])\1$", r"\1", word)
    return word


def _words(text: str) -> set[str]:
    """Lowercase stems of the words in ``text`` (camelCase split), in any script. A single
    letter (`X` in "Snap X to grid") is a word: it can be a fact the code does not state."""
    spaced = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", spaced).lower()
    return {_stem(w) for w in re.findall(r"[^\W\d_]+", spaced)}


def _names_by_row(root) -> dict[int, list[str]]:
    """Identifiers and keywords (`return`, `true`) by the row they start on, in one walk: not JSX
    text, strings or comments. A template's `${...}` parts are code, its literal text is not."""
    out: dict[int, list[str]] = {}
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "template_string":
            stack.extend(c for c in node.children if c.type == "template_substitution")
            continue
        if node.type in _TEXT_NODES or node.type == "jsx_text":
            continue
        if not node.children:
            if node.type.endswith("identifier") or node.text.isalpha():
                out.setdefault(node.start_point.row, []).append(node.text.decode("utf-8", "ignore"))
        else:
            stack.extend(node.children)
    return out


def _restates(node, lines: list[bytes], comment_rows: set[int], names: dict[int, list[str]]) -> bool:
    """A lone one-line ``//`` comment whose words all name things on the next line."""
    text = node.text.decode("utf-8", "replace")
    row = node.start_point.row
    if not text.startswith("//") or node.end_point.row != row or lines[row][: node.start_point.column].strip():
        return False
    body = text[2:].strip()
    # A number or an ID (`R29`, `v2`) is a fact the code may not state.
    if _MARKERS.search(body) or _REASON_WORDS.search(body) or re.search(r"\d", body):
        return False
    after = lines[row + 1].strip() if row + 1 < len(lines) else b""
    if not after or row - 1 in comment_rows or row + 1 in comment_rows:
        return False
    words = {w for w in _words(body) if w not in _STOP}
    if not 2 <= len(words) <= 7:
        return False
    if node.parent is not None and node.parent.type in _KEY_LISTS:
        return False
    # A header over a run of exports: `// Users` then `export const getUser`, `export const listUsers`.
    nxt = node.next_named_sibling
    if nxt is not None and nxt.type == "export_statement" and nxt.next_named_sibling is not None and nxt.next_named_sibling.type == "export_statement":
        return False
    code = set().union(*(_words(name) for name in names.get(row + 1, [])))
    return words <= code


def check_source(path: str, source: bytes, tool_id: str) -> list[Finding]:
    tree = _parser(path).parse(source)
    findings: list[Finding] = []

    def add(node, rule: str, message: str) -> None:
        line = node.start_point.row + 1
        findings.append(Finding(path, line, node.end_point.row + 1, node.start_point.column + 1, rule, message, "warning", tool_id))

    lines = source.split(b"\n")
    comments = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        kind = node.type
        if kind == "predefined_type" and node.text == b"any":
            add(node, "explicit-any", "Explicit `any` type: the checker stops looking here")
        elif kind == "comment":
            comments.append(node)
            text = node.text.decode("utf-8", "ignore")
            match = _DIRECTIVE.search(text)
            if match:
                directive = match.group(0)
                if match.group(1) == "nocheck":
                    add(node, "ts-nocheck", "`@ts-nocheck` turns off type checking for the whole file")
                elif not _REASON.search(text[match.end():]):
                    add(node, "ts-ignore-without-reason", f"`{directive}` without a reason")
        elif kind in _CHAIN and _is_chain_top(node):
            count = _non_null_in_chain(node)
            if count >= NON_NULL_RUN:
                add(node, "non-null-chain", f"{count} non-null assertions (`!`) in one chain")
        stack.extend(reversed(node.children))
    comment_rows = {r for c in comments for r in range(c.start_point.row, c.end_point.row + 1)}
    names = _names_by_row(tree.root_node) if comments else {}
    for node in comments:
        if _restates(node, lines, comment_rows, names):
            body = node.text.decode("utf-8", "replace")[2:].strip()
            add(node, RESTATES, f"[low] `// {body}` only repeats the names on the next line; delete it, or say why the code is this way")
    findings.sort(key=lambda f: (f.line, f.column))
    return findings


class BuiltinTsTool(Tool):
    rules = ("explicit-any", "ts-nocheck", "ts-ignore-without-reason", "non-null-chain", RESTATES)

    def __init__(self, root: Path, files: Optional[list[str]] = None) -> None:
        super().__init__(
            id="srcly-ts",
            tool="srcly-ts",
            label="srcly TS rules",
            source="srcly defaults",
            root=root,
            extensions=TS_EXTENSIONS,
            timeout=timeout_for("srcly-ts"),
        )
        self._files = files

    def _candidates(self) -> list[str]:
        if self._files is not None:
            files = self._files
        else:
            from app.services.analysis import discover_files

            files = discover_files(self.root).files
        return [f for f in files if f.endswith(TS_EXTENSIONS)]

    def check(self):
        deadline = time.monotonic() + self.timeout
        findings: list[Finding] = []
        files = self._candidates()
        self.unread = {}
        for path in files:
            if time.monotonic() > deadline:
                raise ToolTimeout(f"after {self.timeout:g}s")
            try:
                source = Path(path).read_bytes()
            except OSError as exc:
                # Not checked: no rule here reads 0 for it.
                self.unread[path] = (exc.strerror or type(exc).__name__).lower()
                continue
            findings.extend(check_source(path, source, self.id))
        return findings, files
