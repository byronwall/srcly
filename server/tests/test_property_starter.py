"""``srcly findings --starter``: the property test it prints runs, and nothing is written into the project."""

import ast
from pathlib import Path
from textwrap import dedent

import pytest

from app import run as cli
from app.services.findings import property_starter

_SHOP = """\
    def encode_tags(tags: list[str]) -> str:
        return ",".join(tags)

    def decode_tags(text: str) -> list[str]:
        return text.split(",") if text else []

    def compare_sizes(a: int, b: int) -> int:
        if a < b:
            return -1
        return 1 if a > b else 0

    def size_key(size: str) -> tuple[int, str]:
        return (len(size), size)

    def order(sizes: list[int], names: list[str]) -> list[int]:
        from functools import cmp_to_key

        sorted(names, key=size_key)
        return sorted(sizes, key=cmp_to_key(compare_sizes))

    def normalize_code(text: str) -> str:
        return text.replace("-", "")

    def parse_price(text: str) -> int | None:
        parts = text.split(".")
        return int(parts[0]) if len(parts) == 2 and parts[0].isdecimal() else None

    def skip_dashes(text: str, at: int) -> int:
        while at < len(text) and text[at] == "-":
            at += 1
        return at

    class Aisle:
        def __init__(self, names: dict[str, str]):
            self.names = names

        def parse_aisle(self, text: str) -> list[str]:
            return [self.names.get(part, part) for part in text.split()]
    """


@pytest.fixture
def shop(tmp_path) -> Path:
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop" / "codes.py").write_text(dedent(_SHOP))
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'shop'\n")
    return tmp_path


def _print(capsys, root: Path, at: str) -> str:
    cli.main(["findings", str(root), "--starter", at])
    return capsys.readouterr().out


@pytest.mark.parametrize("name, inputs, body", [
    ("decode_tags", "@given(st.text())", "assert decode_tags(encode_tags(first)) == first"),
    ("compare_sizes", "@given(st.integers(), st.integers(), st.integers())", "assert compare_sizes(a, a) == 0"),
    ("size_key", "@given(st.text(), st.text())", "sorted([a, b], key=size_key)"),
    ("normalize_code", "@given(st.text())", "assert normalize_code(once) == once"),
    ("parse_price", "@given(st.text())", "assert result is None or isinstance(result, int)"),
    ("skip_dashes", "@given(st.text().filter(len), st.data())", "at = data.draw(st.integers(0, len(text) - 1))"),
])
def test_each_shape_prints_a_test_for_its_property(shop, capsys, name, inputs, body):
    before = sorted(p for p in shop.rglob("*"))
    out = _print(capsys, shop, f"shop/codes.py::{name}")
    ast.parse(out)
    assert out.startswith("# A property test to start from, printed by srcly. Nothing was written")
    assert "check:" in out and inputs in out and body in out
    assert "from shop.codes import " in out
    assert sorted(p for p in shop.rglob("*")) == before


def test_a_method_that_needs_its_object_is_printed_as_comments(shop, capsys):
    out = _print(capsys, shop, "shop/codes.py::Aisle.parse_aisle")
    assert "needs a `Aisle`" in out and "# @given(st.text())" in out
    assert all(line.startswith("#") for line in out.splitlines() if line.strip())


def test_a_line_number_picks_the_function_around_it(shop, capsys):
    assert "def test_decode_tags_round_trip(value):" in _print(capsys, shop, "shop/codes.py:2")


def test_a_place_that_is_no_target_says_so(shop):
    with pytest.raises(SystemExit, match="is not a property target"):
        property_starter.run(shop, "shop/codes.py::order")


def test_typescript_draws_from_the_signature():
    target = property_starter.Target(
        name="parseTitle", file="src/title.ts", line=3, endLine=9, shape="round-trip",
        partner={"name": "formatTitle", "file": "src/title.ts", "line": 11, "endLine": 14},
        call="formatTitle(p.name, p.tags)", signature="(title: string, sizes?: number[]): Title", evidence="e",
        nullable=False, returns="Title", callers=[],
    )
    out = property_starter.typescript_test(target)
    assert 'import { formatTitle, parseTitle } from "./title";' in out
    assert "fc.property(fc.string(), (input) => {" in out
    assert "expect(parseTitle(formatTitle(p.name, p.tags))).toEqual(p);" in out

    one = target.model_copy(update={"shape": "comparator", "partner": None, "call": None, "signature": "(a: Size | null, b: Size | null): number"})
    out = property_starter.typescript_test(one)
    assert "fc.oneof(fc.anything(), fc.constant(null))" in out and "an arbitrary for Size" in out
