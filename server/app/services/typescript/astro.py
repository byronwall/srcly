"""Locate executable Astro regions and parse them at their original offsets."""

from collections.abc import Iterator
import re

from tree_sitter import Language, Node, Parser, Range
from tree_sitter_language_pack import get_parser

_SPREAD = re.compile(rb"\s*\.\.\.")


def _regions(root: Node) -> Iterator[tuple[Node, bool]]:
    pending = [root]
    while pending:
        node = pending.pop()
        if node.type in {"html_interpolation", "attribute_interpolation"}:
            # TSX sees nested JSX expressions in this same range.
            if node.text.startswith(b"{") and node.text.endswith(b"}"):
                yield node, True
                continue
        if node.type == "frontmatter_js_block":
            yield node, False
        elif node.type == "script_element":
            tag = node.named_children[0]
            for attribute in tag.named_children:
                if attribute.type == "attribute" and attribute.named_children[0].text.lower() == b"type":
                    value = attribute.named_children[-1].text.strip(b"'\"").lower()
                    if value not in {b"module", b"text/javascript", b"application/javascript", b"text/typescript"}:
                        break
            else:
                for child in node.named_children:
                    if child.type == "raw_text":
                        yield child, False
        else:
            pending.extend(reversed(node.named_children))


def parse_astro(content: bytes, ts: Language, tsx: Language) -> Iterator[Node]:
    document = get_parser("astro").parse(content)
    regions = list(_regions(document.root_node))
    expressions = bytearray(content)
    for node, expression in regions:
        if expression:
            # Make object literals and other expressions unambiguous at the
            # program root. Replace delimiters in place to retain byte offsets.
            expressions[node.start_byte] = ord("(")
            expressions[node.end_byte - 1] = ord(")")
            if node.type == "attribute_interpolation":
                spread = _SPREAD.match(content, node.start_byte + 1, node.end_byte)
                if spread:
                    expressions[spread.end() - 3:spread.end()] = b"   "
    expression_source = bytes(expressions)
    script_parser, expression_parser = Parser(ts), Parser(tsx)
    for node, expression in regions:
        parser = expression_parser if expression else script_parser
        parser.included_ranges = [Range(node.start_point, node.end_point, node.start_byte, node.end_byte)]
        yield parser.parse(expression_source if expression else content).root_node
