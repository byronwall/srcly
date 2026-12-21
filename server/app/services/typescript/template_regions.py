"""Find the code in a component template file and parse it in place with the TS/TSX grammars.

An Astro file holds TypeScript in its ``---`` frontmatter, ``{…}`` expressions in the template and
in attributes, and ``<script>`` blocks. A scanner finds those regions: a grammar for the host format
would only find the same holes, and the code in them is TypeScript, which srcly already parses.
Each region is parsed at its own byte offsets (``included_ranges``), so lines, scopes and markers
point at the original file. A region the scanner misses gets no metrics; the scan goes on.

Astro compiles the frontmatter and the template into one render function, so those regions are the
component's ``body``; a ``<script>`` is a separate browser module.
"""

from bisect import bisect_right
from collections.abc import Iterator
import re

from tree_sitter import Language, Node, Parser, Range

# Code regions: (start, end, kind). ``body`` and ``script`` parse as TS programs; an ``expression``
# span includes its braces and parses with TSX as one expression.
Region = tuple[int, int, str]

_SCRIPT_TYPES = {b"", b"module", b"text/javascript", b"application/javascript", b"text/typescript"}
_TAG = re.compile(rb"<([A-Za-z][\w:.\-]*)")
_ATTR = re.compile(rb"([^\s=>/\"'{][^\s=>/\"']*)")
_FRONTMATTER_OPEN = re.compile(rb"\s*---[ \t]*\r?\n")
_FRONTMATTER_CLOSE = re.compile(rb"^---[ \t]*\r?$", re.M)
_SPREAD = re.compile(rb"\{\s*\.\.\.")
_SPACE = b" \t\r\n"
_COMMENTS = re.compile(rb"/\*.*?\*/|^\s*//[^\n]*", re.S | re.M)
# After these, a quote opens a string and "/" opens a regex. Elsewhere (JSX text such as
# "Don't", or a closing tag "</div>") they are plain characters.
_EXPR_PREV = set(b"([{,=:?!&|;+-*%<>~^}") | {0}
_REGEX_PREV = set(b"(,=:[!&|?{;")


def _match_brace(src: bytes, i: int) -> int:
    """Index of the ``}`` that closes the ``{`` just before ``i`` (``len(src)`` when none does).
    Skips strings, template literals, comments and regex literals, so braces in them do not count."""
    depth, n, prev = 1, len(src), 0
    while i < n:
        c = src[i]
        if c == 0x60:  # template literal, with ${…} holes
            i += 1
            while i < n and src[i] != 0x60:
                if src[i] == 0x5C:
                    i += 1
                elif src[i] == 0x24 and i + 1 < n and src[i + 1] == 0x7B:
                    i = _match_brace(src, i + 2)
                i += 1
        elif c == 0x2F and i + 1 < n and src[i + 1] in b"/*" and (i == 0 or src[i - 1] in b" \t\r\n(,;{["):
            line = src[i + 1] == 0x2F  # "https://" is not a comment: no space before it
            end = src.find(b"\n" if line else b"*/", i + 2)
            i = n if end < 0 else end + (0 if line else 1)
        elif c == 0x2F and prev in _REGEX_PREV and i + 1 < n and src[i + 1] not in b"/*":
            i += 1
            in_class = False
            while i < n and src[i] != 0x0A and (in_class or src[i] != 0x2F):
                if src[i] == 0x5C:
                    i += 1
                elif src[i] in b"[]":
                    in_class = src[i] == 0x5B
                i += 1
        elif c in b"'\"" and prev in _EXPR_PREV:
            i += 1
            while i < n and src[i] != c and src[i] != 0x0A:
                i += 2 if src[i] == 0x5C else 1
        elif c == 0x7B:
            depth += 1
        elif c == 0x7D:
            depth -= 1
            if depth == 0:
                return i
        if c not in _SPACE:
            prev = c
        i += 1
    return n


def _skip_space(src: bytes, j: int) -> int:
    while j < len(src) and src[j] in _SPACE:
        j += 1
    return j


def astro_regions(src: bytes) -> list[Region]:
    """Frontmatter, JS/TS ``<script>`` bodies, and every ``{…}`` in the template or in a tag."""
    regions: list[Region] = []
    n, i = len(src), 0

    def expression(open_at: int) -> int:
        close = _match_brace(src, open_at + 1)
        inner = src[open_at + 1 : close]
        if not _COMMENTS.sub(b"", inner).strip():
            # Only comments ({/* TODO */}): "( )" would not parse, but the comments still count.
            if inner.strip():
                regions.append((open_at + 1, close, "body"))
        else:
            regions.append((open_at, min(close + 1, n), "expression"))
        return close + 1

    if m := _FRONTMATTER_OPEN.match(src):
        end = _FRONTMATTER_CLOSE.search(src, m.end())
        regions.append((m.end(), end.start() if end else n, "body"))
        i = end.end() if end else n
    while i < n:
        if src.startswith(b"<!--", i):
            end = src.find(b"-->", i + 4)
            i = n if end < 0 else end + 3
        elif src[i] == 0x7B:
            i = expression(i)
        elif src[i] == 0x3C and (tag := _TAG.match(src, i)):
            i = _tag(src, tag, regions, expression)
        else:
            i += 1
    return regions


def _tag(src: bytes, tag: re.Match, regions: list[Region], expression) -> int:
    """Scan one start tag's attributes, and a ``<script>``/``<style>`` body. Returns where to go on."""
    n, j, attrs = len(src), tag.end(), {}
    while (j := _skip_space(src, j)) < n and src[j] != 0x3E and not src.startswith(b"/>", j):
        if src[j] == 0x7B:  # {shorthand} or {...spread}
            j = expression(j)
            continue
        if not (attr := _ATTR.match(src, j)):
            j += 1
            continue
        name, j = attr.group(1).lower(), _skip_space(src, attr.end())
        attrs[name] = b""
        if j >= n or src[j] != 0x3D:
            continue
        j = _skip_space(src, j + 1)
        if j < n and src[j] in b"'\"":
            close = src.find(src[j : j + 1], j + 1)
            close = n if close < 0 else close
            attrs[name] = src[j + 1 : close].strip().lower()
            j = close + 1
        elif j < n and src[j] == 0x7B:
            j = expression(j)
        else:
            value = j
            while j < n and src[j] not in b" \t\r\n>":
                j += 1
            attrs[name] = src[value:j].lower()
    self_closing = src.startswith(b"/>", j)
    j = n if (end := src.find(b">", j)) < 0 else end + 1
    name = tag.group(1).lower()
    if self_closing or name not in (b"script", b"style"):
        return j
    close = re.compile(rb"</" + name + rb"\s*>", re.I).search(src, j)
    if name == b"script" and attrs.get(b"type", b"") in _SCRIPT_TYPES:
        regions.append((j, close.start() if close else n, "script"))
    return close.end() if close else n


def parse_regions(content: bytes, regions: list[Region], ts: Language, tsx: Language) -> Iterator[Node]:
    """Parse each region in place: programs with TS, expressions with TSX as one parenthesized expression."""
    expressions = bytearray(content)
    for start, end, kind in regions:
        if kind == "expression":
            # "(…)" makes an object literal an expression. Same width, so every offset stays.
            expressions[start] = ord("(")
            if content[end - 1] == 0x7D:
                expressions[end - 1] = ord(")")
            if spread := _SPREAD.match(content, start, end):
                expressions[spread.end() - 3 : spread.end()] = b"   "
    expression_source = bytes(expressions)
    line_starts = [0] + [m.end() for m in re.finditer(rb"\n", content)]

    def point(offset: int) -> tuple[int, int]:
        row = bisect_right(line_starts, offset) - 1
        return row, offset - line_starts[row]

    script_parser, expression_parser = Parser(ts), Parser(tsx)
    for start, end, kind in regions:
        is_expression = kind == "expression"
        parser = expression_parser if is_expression else script_parser
        parser.included_ranges = [Range(point(start), point(end), start, end)]
        yield parser.parse(expression_source if is_expression else content).root_node
