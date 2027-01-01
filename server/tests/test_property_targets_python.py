"""``untested-property-target`` on Python: which shapes are found, what counts as an effect, and what is not read."""

from pathlib import Path
from textwrap import dedent, indent

import pytest

from app.services import scopes
from app.services.findings import listing, property_targets
from app.services.findings.model import FindingsResult
from app.services.findings.tools import run
from app.services.python import property_targets as analyzer


def _write(root: Path, files: dict[str, str]) -> list[Path]:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dedent(text))
    return sorted(root / name for name in files if name.endswith(".py"))


def _shapes(root: Path, files: dict[str, str]) -> dict[str, str]:
    found = analyzer.read(root, _write(root, files))
    # A fixture that does not parse would pass every "not a target" check.
    assert not found.unread, found.unread
    return {t.name: t.shape for t in found.targets}


def _count(root: Path) -> dict:
    tool = property_targets.PropertyTargetTool(root)
    tool_run, found = run(tool)
    result = FindingsResult(root=str(root), status="ok", tools=[tool_run], findings=found)
    return listing.build(root, result, [tool], [property_targets.RULE])


@pytest.mark.parametrize("named", ["neither", "decoder", "both"])
def test_a_round_trip_pair_is_a_finding_until_one_pytest_file_names_both(tmp_path, named):
    tests = {
        "neither": "def test_separator():\n    assert ',' != '-'\n",
        "decoder": "from tag_codec import decode_tags\n\ndef test_one_tag():\n    assert decode_tags('tea') == ['tea']\n",
        "both": "from tag_codec import decode_tags, encode_tags\n\ndef test_tags():\n    assert decode_tags(encode_tags(['tea'])) == ['tea']\n",
    }
    _write(tmp_path, {
        "tag_codec.py": """\
            def encode_tags(tags: list[str]) -> str:
                return ",".join(tag or "-" for tag in tags)

            def decode_tags(text: str) -> list[str]:
                if not text:
                    return []
                return ["" if part == "-" else part for part in text.split(",")]
            """,
        "test_tags.py": tests[named],
    })
    payload = _count(tmp_path)
    assert payload["rules"][0]["status"] == "ran", payload
    assert payload["count"] == (0 if named == "both" else 1)
    if named != "both":
        finding, = payload["findings"]
        assert finding["message"].startswith("decode_tags / encode_tags: round trip with ")
        assert "Property: for p = decode_tags(s), decode_tags(encode_tags(p)) equals p." in finding["message"]
    line = scopes._property(tmp_path, "tag_codec.py", "encode_tags", ["test_tags.py"])
    assert line.startswith("Property: decode_tags / encode_tags is a round trip")
    assert ("Named by 1 test file" in line) == (named == "both")


def test_each_shape(tmp_path):
    assert _shapes(tmp_path, {
        "library.py": r"""
            import json
            import re
            from functools import cmp_to_key

            _MARK = re.compile(r"[A-Z]{2}\d+")

            def compare_copies(a: str, b: str) -> int:
                if not a:
                    return 1
                return (a > b) - (a < b)

            def shelf_key(mark: str) -> tuple[int, str]:
                return (len(mark), mark)

            def order(copies: list[str], marks: list[str]) -> list[str]:
                sorted(marks, key=lambda mark: shelf_key(mark))
                return sorted(copies, key=cmp_to_key(compare_copies))

            def normalize_isbn(text: str) -> str:
                return text.replace("-", "").upper()

            def parse_marks(text: str) -> list[str]:
                return _MARK.findall(text)

            def _read_record(line: str) -> dict:
                return json.loads(line)

            def parse_flags(text: str | None) -> list[bool]:
                flags = []
                for i in range(len(text or "")):
                    if text[i] == "+":
                        flags.append(True)
                    elif text[i] == "-":
                        flags.append(False)
                    elif text[i] != " ":
                        break
                return flags

            def shout(text: str) -> str:
                return text.upper()
            """,
    }) == {
        "compare_copies": "comparator", "shelf_key": "sort-key", "normalize_isbn": "idempotent",
        "parse_marks": "parser", "_read_record": "parser", "parse_flags": "parser",
    }


_PARSER = """\
    import logging
    import os
    import pathlib
    import random
    import requests

    log = logging.getLogger(__name__)
    session = requests.Session()
    seen: dict[str, int] = {{}}

    def remember(word: str) -> None:
        seen[word] = 1

    def save(word: str) -> None:
        pathlib.Path("words").write_text(word)

    def parse_words(text: str, out: pathlib.Path = None, client=None, into: list | None = None) -> list[str]:
    {body}
        return text.split()
    """


def _parser_module(body: str) -> str:
    return dedent(_PARSER).format(body=indent(body, "    "))


def test_the_parser_used_to_test_effects_is_a_target(tmp_path):
    assert _shapes(tmp_path, {"words.py": _parser_module("pass")}) == {"parse_words": "parser"}


@pytest.mark.parametrize("body", [
    "print(text)",
    "open(text).close()",
    "log.info(text)",
    "session.get(text)",
    "client.get(text)",
    "requests.get(text)",
    "random.shuffle([text])",
    "os.remove(text)",
    "home = os.environ['HOME']",
    "known = seen.get(text)",
    "remember(text)",
    "save(text)",
    "list(map(save, [text]))",
    "into.append(text)",
    "into += [text]",
    "out.replace(text)",
    "out.write_text(text)",
    "client.count += 1",
    "global session",
    "with open(text) as handle:\n    text = handle.read()",
])
def test_an_effect_keeps_a_function_out(tmp_path, body):
    assert _shapes(tmp_path, {"words.py": _parser_module(body)}) == {}


def test_pure_work_across_modules_is_followed(tmp_path):
    assert _shapes(tmp_path, {
        "shop/__init__.py": "",
        "shop/words.py": r"""
            import re

            SPACES = re.compile(r"\s+")
            PRICES = {"tea": 3}

            def squeeze(text: str) -> str:
                return SPACES.sub(" ", text)
            """,
        "shop/orders.py": """\
            from dataclasses import dataclass
            from functools import lru_cache

            from shop.words import PRICES, SPACES, squeeze

            @dataclass
            class Line:
                item: str
                price: int

            @lru_cache
            def parse_order(text: str) -> list[Line]:
                totals = dict.fromkeys(PRICES, 0)
                lines = []
                for item in SPACES.split(text.strip()):
                    item = squeeze(item)
                    totals[item] = PRICES.get(item, 0)
                    lines.append(Line(item, totals[item]))
                lines.sort(key=lambda line: line.price)
                return lines
            """,
    }) == {"parse_order": "parser"}


def test_a_class_that_builds_itself_does_not_loop(tmp_path):
    assert _shapes(tmp_path, {
        "tree.py": """\
            class Node:
                def __init__(self, depth):
                    self.child = Node(depth - 1) if depth else None

            def parse_tree(text: str) -> Node:
                return Node(len(text.split()))
            """,
    }) == {"parse_tree": "parser"}


def test_what_was_not_looked_at_is_named(tmp_path):
    _write(tmp_path, {
        "broken.py": "def (:\n",
        "untyped.py": "def parse_rows(text):\n    return text.split()\n",
        "static/menu.js": "export const menu = 1;\n",
        "pyproject.toml": "[project]\nname = 'shop'\n",
    })
    payload = _count(tmp_path)
    assert payload["count"] is None and payload["partial"]
    assert "Python SyntaxError" in payload["reason"] and "menu.js (JavaScript in a Python project)" in payload["reason"]
    assert payload["notes"] == [{"rule": property_targets.RULE, "note": "1 Python function has a parameter or result with no annotation: no shape was looked for in it."}]


def test_a_private_function_nothing_calls_and_a_name_in_a_typescript_test(tmp_path):
    parser = """\
        def {name}(text: str) -> list[str]:
            if not text:
                return []
            return [part for part in text.split(",") if part and part != "-" and part != "+"]
        """
    _write(tmp_path, {
        "spare.py": parser.format(name="_parse_spare"),
        "shelves.py": parser.format(name="parse_shelves"),
        # Another language's test cannot call it.
        "shelves.test.ts": "test('parse_shelves', () => {});\n",
        "pyproject.toml": "[project]\nname = 'shop'\n",
    })
    payload = _count(tmp_path)
    assert [f["message"].split(":")[0] for f in payload["findings"]] == ["parse_shelves"]


_SHELF = """\
    class Shelf:
        SEPARATOR = ","

        def __init__(self, marks: dict[str, str], client, log: list[str]):
            self.marks = marks
            self.client = client
            self.log = log
            self.last = None

        def {body}
    """


@pytest.mark.parametrize("body, found", [
    # Reads its own data.
    ("parse_mark(self, text: str) -> list[str]:\n            return [self.marks.get(p, p) for p in text.split(self.SEPARATOR)]", True),
    ("parse_mark(self, text: str) -> list[str]:\n            return [self._mark(p) for p in text.split()]\n\n    def _mark(self, part: str) -> str:\n            return self.marks.get(part, part)", True),
    ("parse_mark(text: str) -> list[str]:\n            return text.split()", True),
    ("parse_mark(cls, text: str) -> list[str]:\n            return text.split()", True),
    # Changes the object, or calls what it cannot see into.
    ("parse_mark(self, text: str) -> list[str]:\n            self.last = text\n            return text.split()", False),
    ("parse_mark(self, text: str) -> list[str]:\n            self.log.append(text)\n            return text.split()", False),
    ("parse_mark(self, text: str) -> list[str]:\n            return self.client.get(text).split()", False),
    ("parse_mark(self, text: str) -> list[str]:\n            self.client.send(text)\n            return text.split()", False),
    ("parse_mark(self, text: str) -> list[str]:\n            return self._save(text.split())\n\n    def _save(self, parts: list[str]) -> list[str]:\n            print(parts)\n            return parts", False),
    # A lookup splits a name to find a key: nothing to check.
    ("parse_mark(self, text: str) -> str | None:\n            head, _, _ = text.partition('.')\n            return self.marks.get(head)", False),
])
def test_a_method_is_a_target_when_it_only_reads(tmp_path, body, found):
    decorator = {"parse_mark(cls": "    @classmethod\n", "parse_mark(text": "    @staticmethod\n"}
    mark = next((d for start, d in decorator.items() if body.startswith(start)), "")
    body_text = dedent(_SHELF).format(body=body).replace("    def parse_mark(", mark + "    def parse_mark(")
    assert _shapes(tmp_path, {"shelf.py": body_text}) == ({"Shelf.parse_mark": "parser"} if found else {})


@pytest.mark.parametrize("test, named", [
    ("from card import Card\n\ndef test_card():\n    assert Card.decode_card(Card.encode_card(['a'])) == ['a']\n", True),
    # Another class's method of the same name.
    ("def test_deck(deck):\n    assert deck.decode_card(deck.encode_card(['a'])) == ['a']\n", False),
])
def test_a_method_is_named_by_a_test_that_names_its_class(tmp_path, test, named):
    _write(tmp_path, {
        "card.py": """\
            class Card:
                @staticmethod
                def encode_card(lines: list[str]) -> str:
                    return ",".join(line or "-" for line in lines)

                @staticmethod
                def decode_card(text: str) -> list[str]:
                    if not text:
                        return []
                    return ["" if p == "-" and p else p for p in text.split(",")]
            """,
        "test_card.py": test,
    })
    payload = _count(tmp_path)
    assert payload["count"] == (0 if named else 1)
    if not named:
        assert "for p = Card.decode_card(s), Card.decode_card(Card.encode_card(p)) equals p" in payload["findings"][0]["message"]
    assert scopes._property(tmp_path, "card.py", "encode_card", ["test_card.py"]).startswith("Property: Card.decode_card / Card.encode_card")


def test_wider_shapes_and_what_they_leave_out(tmp_path):
    assert _shapes(tmp_path, {
        "reader.py": """\
            def read_header(data: bytes) -> list[bytes]:
                return data.split(b"\\n")

            def read_tags(lines: list[str]) -> dict[str, str]:
                return dict(line.split("=", 1) for line in lines if "=" in line)

            def unquote(text: str) -> str:
                out, i = "", 0
                while i < len(text):
                    c = text[i]
                    if c == "\\\\":
                        i += 1
                    elif c == "'":
                        pass
                    elif c == "^":
                        break
                    else:
                        out += c
                    i += 1
                return out

            def label(text: str) -> str:
                return " ".join(text.split("_"))

            def skip_number(text: str, at: int) -> int:
                while at < len(text) and text[at].isdigit():
                    at += 1
                return at

            def cut(text: str, width: int) -> int:
                return len(text[:width])
            """,
    }) == {"read_header": "parser", "read_tags": "parser", "unquote": "parser", "skip_number": "parser"}


def test_a_scanner_from_a_position_says_what_to_draw(tmp_path):
    _write(tmp_path, {"scan.py": """\
        def skip_number(text: str, at: int) -> int:
            while at < len(text) and (text[at].isdigit() or text[at] == "_"):
                at += 1
            return at
        """})
    finding, = _count(tmp_path)["findings"]
    assert "Property: for any string and any position in it, skip_number(text, at) raises nothing but ValueError." in finding["message"]


CLIENT = """\
from dataclasses import dataclass, field
from pathlib import Path

@dataclass
class Stock:
    session: Session
    prices: dict[str, int] = field(default_factory=dict)

def parse_titles(text: str, {param} = None) -> list[str]:
    titles = []
    for part in text.split(","):
        if part and part.strip():
            {body}
            titles.append(part.strip())
    return titles
"""


@pytest.mark.parametrize("param, body, found", [
    ("stock: Stock", "stock.session.get(part)", False),
    ("stock: 'Stock | None'", "stock.session.get(part)", False),
    ("stock", "stock.session.get(part)", False),  # no annotation says what it holds
    ("stock: Stock", "session = stock.session\n            session.get(part)", False),
    ("stocks: list[Stock]", "stocks[0].session.get(part)", False),
    ("stock: Stock", "stock.prices.get(part)", True),
    ("shelf: Path", "shelf.name.find(part)", True),
    ("prices: dict[str, int]", "prices.get(part)", True),
    ("prices: dict[str, dict[str, int]]", "prices['tea'].get(part)", True),
])
def test_a_read_method_on_a_field_counts_only_where_the_field_is_declared_data(tmp_path, param, body, found):
    assert ("parse_titles" in _shapes(tmp_path, {"catalog.py": CLIENT.format(param=param, body=body)})) is found
