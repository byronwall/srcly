"""``untested-property-target``: a standard helper that changes module state is an effect."""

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
