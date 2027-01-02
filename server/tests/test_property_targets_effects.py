"""``untested-property-target``: effects that reach a function through a standard helper or a function passed by name."""

from textwrap import dedent

import pytest

from app.services.python import property_targets as analyzer


def _named(root, source: str) -> list[str]:
    path = root / "tickets.py"
    path.write_text(dedent(source))
    found = analyzer.read(root, [path])
    assert not found.unread, found.unread
    return [t.name for t in found.targets]


@pytest.mark.parametrize("source", [
    """\
    import itertools

    _NUMBERS = itertools.count(1)

    def clean_reason(text: str) -> str:
        if text:
            next(_NUMBERS)
        return text.strip()
    """,
    """\
    import itertools

    _NUMBERS = itertools.count(1)

    def clean_reason(text: str) -> str:
        numbers = _NUMBERS
        next(numbers)
        return text.strip()
    """,
    """\
    import operator

    AUDIT = ["start"]

    def clean_sku(text: str) -> str:
        operator.iadd(AUDIT, [text])
        return text.strip()
    """,
    """\
    from operator import setitem

    SEEN = {}

    def clean_sku(text: str) -> str:
        setitem(SEEN, text, 1)
        return text.strip()
    """,
], ids=["next", "next-under-another-name", "iadd", "setitem"])
def test_changing_module_state_through_a_helper_is_an_effect(tmp_path, source):
    assert _named(tmp_path, source) == []


def test_the_same_helpers_on_values_made_here_leave_the_function_a_target(tmp_path):
    assert _named(tmp_path, """\
    import operator

    def clean_title(text: str) -> str:
        words = []
        operator.iadd(words, text.split())
        first = next((word for word in words if word), "")
        return next(iter([first])).strip()
    """) == ["clean_title"]


@pytest.mark.parametrize("line", [
    "list(map(shutil.rmtree, parts))",
    "sorted(parts, key=os.remove)",
    "any(map(Path.unlink, parts))",
    "re.sub('a', os.system, text)",
    "drop = os.remove\n        list(map(drop, parts))",
    "list(map(print, parts))",
    "Path(text).replace(target='gone')",
], ids=["rmtree", "sort-key", "unlink", "re-sub", "other-name", "print", "rename"])
def test_a_function_that_hands_on_an_effect_or_renames_is_not_listed(tmp_path, line):
    assert _named(tmp_path, f"""\
    import os
    import re
    import shutil
    from pathlib import Path

    def clean_paths(text: str) -> str:
        parts = text.split(",")
        {line}
        return text.strip()
    """) == []


def test_passing_a_harmless_function_by_name_leaves_the_function_a_target(tmp_path):
    assert _named(tmp_path, """\
    import math
    import string

    def clean_title(text: str) -> str:
        words = sorted(text.split(), key=str.lower)
        sizes = map(math.floor, map(len, words))
        return " ".join(word.strip(string.punctuation) for word, size in zip(words, sizes) if size)
    """) == ["clean_title"]
