"""Find the code in a component template file (Astro, Svelte, Vue) and parse it in place with the TS/TSX grammars.

These formats hold TypeScript in a few places: Astro's ``---`` frontmatter, ``<script>`` blocks, ``{…}``
expressions in the template and in attributes (Svelte also inside quoted values), Svelte's block tags
(``{#if …}``), Vue's ``{{ … }}`` and directive values (``v-if="…"``, ``:prop="…"``, ``@click="…"``).
A scanner finds those regions: a grammar for the host format would only find the same holes, and the
code in them is TypeScript, which srcly already parses. Each region is parsed at its own byte offsets
(``included_ranges``), so lines, scopes and markers point at the original file. A region the scanner
misses gets no metrics; the scan goes on.

Each format compiles its template, with Astro's frontmatter, Svelte's instance ``<script>`` or Vue's
``<script setup>``, into one render function. srcly reads the whole file as one component: every
region's branches count on it, the other scripts' module-level code included.
"""

from bisect import bisect_right
from collections.abc import Callable, Iterator
import re

from tree_sitter import Language, Node, Parser, Range

# Code regions: (start, end, kind). A ``body`` parses as a TS program. An ``expression`` parses with
# TSX as one expression: its first and last bytes (braces, quotes or a space) become "(" and ")".
# ``branch:<note>`` is an expression whose template block ({#if}, v-for) is a decision point.
Region = tuple[int, int, str]

_SCRIPT_TYPES = {b"", b"module", b"text/javascript", b"application/javascript", b"text/typescript"}
_SCRIPT_LANGS = {b"", b"ts", b"typescript", b"js", b"javascript"}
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
# Svelte block tags whose expression follows the keyword: {#if x}, {:else if x}, {#each xs as x}, ...
_SVELTE_BLOCK = re.compile(rb"\{(#if|:else\s+if|#each|#await|#key|@html|@render)(?=\s)")
_SVELTE_DECISIONS = {b"#if": "{#if}", b"#each": "{#each}"}
# Vue directives whose value is not an expression: slot props are a parameter list.
_VUE_PATTERN = re.compile(rb"^(v-slot|#)")
_VUE_FOR = re.compile(rb"\s(?:in|of)\s")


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
    return _scan(src, "astro")


def svelte_regions(src: bytes) -> list[Region]:
    """``<script>`` bodies, ``{…}`` and block tags in the template, and ``{…}`` in attributes, quoted or not."""
    return _scan(src, "svelte")


def vue_regions(src: bytes) -> list[Region]:
    """``<script>`` bodies, ``{{ … }}`` interpolations and directive values."""
    return _scan(src, "vue")


REGION_SCANNERS: dict[str, Callable[[bytes], list[Region]]] = {
    ".astro": astro_regions,
    ".svelte": svelte_regions,
    ".vue": vue_regions,
}


def _scan(src: bytes, dialect: str) -> list[Region]:
    regions: list[Region] = []
    n, i = len(src), 0

    def expression(open_at: int) -> int:
        """One ``{…}`` at ``open_at``; returns where to go on."""
        close = _match_brace(src, open_at + 1)
        inner = src[open_at + 1 : close]
        if dialect == "svelte" and (block := _SVELTE_BLOCK.match(src, open_at)):
            _svelte_block(src, block, close, regions)
        elif dialect == "svelte" and src.startswith(b"{@const", open_at):
            regions.append((open_at + 2, close, "body"))  # {@const a = b}: a declaration
        elif dialect == "svelte" and inner[:1] in (b"#", b":", b"/", b"@"):
            pass  # {:else}, {/if}, {@debug x}, {#snippet name(x)}: no expression of their own
        elif not _COMMENTS.sub(b"", inner).strip():
            # Only comments ({/* TODO */}): "( )" would not parse, but the comments still count.
            if inner.strip():
                regions.append((open_at + 1, close, "body"))
        else:
            regions.append((open_at, min(close + 1, n), "expression"))
        return close + 1

    if dialect == "astro" and (m := _FRONTMATTER_OPEN.match(src)):
        end = _FRONTMATTER_CLOSE.search(src, m.end())
        regions.append((m.end(), end.start() if end else n, "body"))
        i = end.end() if end else n
    while i < n:
        if src.startswith(b"<!--", i):
            end = src.find(b"-->", i + 4)
            i = n if end < 0 else end + 3
        elif dialect == "vue" and src.startswith(b"{{", i):
            close = _match_brace(src, i + 2)
            inner = src[i + 2 : close]
            if not _COMMENTS.sub(b"", inner).strip():
                if inner.strip():  # only comments: they still count
                    regions.append((i + 2, close, "body"))
            else:
                regions.append((i + 1, min(close + 1, n), "expression"))
            i = close + 1
        elif src[i] == 0x7B and dialect != "vue":
            i = expression(i)
        elif src[i] == 0x3C and (tag := _TAG.match(src, i)):
            i = _tag(src, tag, regions, expression, dialect)
        else:
            i += 1
    return regions


def _svelte_block(src: bytes, block: re.Match, close: int, regions: list[Region]) -> None:
    """``{#if x}``, ``{:else if x}``, ``{#each xs as x}``, ``{#await p then v}``, ``{#key x}``, ``{@html x}``."""
    keyword = re.sub(rb"\s+", b" ", block.group(1))
    start = block.end()  # the space after the keyword becomes "("
    end = close + 1  # the "}" becomes ")"
    if keyword in (b"#each", b"#await"):
        # Only the iterable or promise is an expression; "as item" and "then value" bind names.
        stop = re.compile(rb"\s(?:as|then)[\s}]").search(src, start, close + 1)
        end = stop.start() + 1 if stop else end
    note = _SVELTE_DECISIONS.get(keyword) or ("{:else if}" if keyword == b":else if" else None)
    if src[start + 1 : end - 1].strip():
        regions.append((start, min(end, len(src)), f"branch:{note}" if note else "expression"))


def _tag(src: bytes, tag: re.Match, regions: list[Region], expression, dialect: str) -> int:
    """Scan one start tag's attributes, and a ``<script>``/``<style>`` body. Returns where to go on."""
    n, j, attrs = len(src), tag.end(), {}
    while (j := _skip_space(src, j)) < n and src[j] != 0x3E and not src.startswith(b"/>", j):
        if src[j] == 0x7B and dialect != "vue":  # {shorthand} or {...spread}
            j = expression(j)
            continue
        if not (attr := _ATTR.match(src, j)):
            j += 1
            continue
        raw, j = attr.group(1), _skip_space(src, attr.end())
        name = raw.lower()
        attrs[name] = b""
        if j >= n or src[j] != 0x3D:
            continue
        j = _skip_space(src, j + 1)
        if j < n and src[j] in b"'\"":
            quote, k = src[j], j + 1
            while k < n and src[k] != quote:
                # Svelte: class="a {b}" holds expressions inside the quotes.
                k = expression(k) if dialect == "svelte" and src[k] == 0x7B else k + 1
            attrs[name] = src[j + 1 : k].strip().lower()
            if dialect == "vue":
                _vue_attribute(src, raw, j, min(k, n), regions)
            j = k + 1
        elif j < n and src[j] == 0x7B and dialect != "vue":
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
    body_end = close.start() if close else n
    # Astro has no lang attribute; a Svelte or Vue <script lang="coffee"> is not TypeScript.
    if name == b"script" and attrs.get(b"type", b"") in _SCRIPT_TYPES and attrs.get(b"lang", b"") in _SCRIPT_LANGS:
        regions.append((j, body_end, "body"))
    return close.end() if close else n


def _vue_attribute(src: bytes, raw: bytes, open_quote: int, close_quote: int, regions: list[Region]) -> None:
    """A Vue directive's quoted value: an expression, a handler's statements, or a v-for's source."""
    name = raw.lower()
    if not (name.startswith((b"v-", b":", b"@")) or name.startswith(b"#")) or _VUE_PATTERN.match(name):
        return
    if name in (b"v-else", b"v-pre", b"v-once", b"v-cloak"):
        return
    inner = src[open_quote + 1 : close_quote]
    if not inner.strip():
        return
    if name.startswith((b"@", b"v-on")):
        # A handler may be statements ("count++; save()"): parse the value as a program.
        regions.append((open_quote + 1, close_quote, "body"))
        return
    end = min(close_quote + 1, len(src))
    if name == b"v-for":
        # "(item, i) in items": only the source is an expression; the space before it becomes "(".
        split = _VUE_FOR.search(src, open_quote + 1, close_quote)
        if split:
            regions.append((split.end() - 1, end, "branch:v-for"))
        return
    note = {b"v-if": "v-if", b"v-else-if": "v-else-if"}.get(name)
    regions.append((open_quote, end, f"branch:{note}" if note else "expression"))


def parse_regions(content: bytes, regions: list[Region], ts: Language, tsx: Language) -> Iterator[Node]:
    """Parse each region in place: programs with TS, expressions with TSX as one parenthesized expression."""
    expressions = bytearray(content)
    for start, end, kind in regions:
        if kind != "body":
            # "(…)" makes an object literal an expression. Same width, so every offset stays.
            expressions[start] = ord("(")
            if content[end - 1] in b"}\"' \t\r\n":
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
        is_expression = kind != "body"
        parser = expression_parser if is_expression else script_parser
        parser.included_ranges = [Range(point(start), point(end), start, end)]
        yield parser.parse(expression_source if is_expression else content).root_node
