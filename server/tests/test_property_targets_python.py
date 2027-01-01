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
    return {t.name: t.shape for t in analyzer.read(root, _write(root, files)).targets}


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
