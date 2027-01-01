"""The operators in ``mutate/rules.py``: what each one changes, and what it leaves alone."""

import textwrap

from app.services.mutate import mutants as gen


def made(tmp_path, kind, code, symbol="f"):
    """``{old → new}`` of ``kind``'s mutants for ``symbol``, each of which must still parse."""
    path = tmp_path / "shop.py"
    path.write_text(textwrap.dedent(code))
    src = path.read_bytes()
    out = []
    for m in gen.plan(path, symbol).mutants:
        if m.kind == kind:
            assert gen.still_parses(path, src, m.apply(src)) is None, m
            line = m.apply(src).decode().splitlines()[m.line - 1].strip()
            out.append(line)
    return out


def test_a_none_check_becomes_a_truth_check(tmp_path):
    got = made(tmp_path, "none-truthy", """
        def f(price, note):
            if price is not None and note is None:
                return 1
            return price is not None
        """)
    assert got == ["if price and note is None:", "if price is not None and not note:", "return bool(price)"]


def test_no_truth_check_where_no_other_value_is_false(tmp_path):
    assert made(tmp_path, "none-truthy", """
        import re
        from pathlib import Path


        class Cart:
            pass


        def find(name) -> Cart | None:
            return None


        def f(text, folder: Path | None, done: "Callable | None", cart: Cart | None, hook, row):
            m = re.match("a", text)
            c = find(text)
            if m is None or folder is None or cart is None or c is None:
                return 0
            if hook is not None:
                hook(text)
            return row.price if row is not None else 1
        """) == []


def test_a_class_with_a_length_can_be_empty(tmp_path):
    assert made(tmp_path, "none-truthy", """
        class Cart:
            def __len__(self):
                return 0


        def f(cart: Cart | None, n: int | None):
            return 1 if cart is None or n is None else 2
        """) == ["return 1 if not cart or n is None else 2", "return 1 if cart is None or not n else 2"]


def test_a_module_level_table_gets_three_small_changes(tmp_path):
    got = made(tmp_path, "swap-entry", """
        RATES = {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5}


        def f(x):
            return RATES[x]
        """)
    assert got == ['RATES = {"a": 1, "b": 3, "c": 2, "d": 4, "e": 5}', 'RATES = {"a": 1, "b": 2, "c": 3, "d": 5, "e": 4}']
    plan = gen.plan(tmp_path / "shop.py", "f")
    assert [m.new for m in plan.mutants if m.kind == "table-entry"] == ["3"]


def test_the_order_of_a_list_matters_only_when_it_is_indexed(tmp_path):
    code = """
        SIZES = ["s", "m", "l", "xl"]


        def f(x):
            return {}
        """
    assert made(tmp_path, "swap-entry", code.replace("{}", "x in SIZES")) == []
    assert made(tmp_path, "swap-entry", code.replace("{}", "SIZES[x]")) == [
        'SIZES = ["s", "l", "m", "xl"]', 'SIZES = ["s", "m", "xl", "l"]']


def test_two_characters_of_an_indexed_string_change_places(tmp_path):
    assert made(tmp_path, "swap-chars", """
        def f(i, text):
            return "abcdef"[i] + "abc"[1:] + text
        """) == ['return "abcdfe"[i] + "abc"[1:] + text', 'return "abdcef"[i] + "abc"[1:] + text']


def test_the_operators_that_were_there_keep_their_ids_and_their_order(tmp_path, monkeypatch):
    from app.services.mutate import rules

    path = tmp_path / "shop.py"
    path.write_text("SIZES = {'s': 1, 'm': 2, 'l': 3}\n\n\ndef f(a, b=1):\n    if a is not None and b in ('x', 'y'):\n"
                    "        return SIZES.get(a.strip().lower(), 0)\n    return b\n")
    both = [(m.kind, m.start, m.end, m.new) for m in gen.plan(path, "f").mutants]
    monkeypatch.setattr(rules, "add_rules", lambda *a: None)
    old = [(m.kind, m.start, m.end, m.new) for m in gen.plan(path, "f").mutants]
    assert both[: len(old)] == old and len(both) > len(old)


def test_a_change_that_cannot_matter_to_a_table_is_left_out(tmp_path):
    source = """
        ROWS = [{"id": 1}, {"id": 2}, {"id": 3}]
        POWERS = (2**0, 2**1, 2**2)


        def f(k):
            if k in {"a": 1, "b": 2, "c": 3}:
                return [0, 10, 0xa][k]
            return ROWS[k], POWERS[k], '''a"b'''[k]
        """
    assert made(tmp_path, "table-entry", source) == ['ROWS = [{"id": 0}, {"id": 2}, {"id": 3}]']
    assert made(tmp_path, "swap-chars", source) == []
    assert made(tmp_path, "swap-entry", source) == [
        'ROWS = [{"id": 2}, {"id": 1}, {"id": 3}]', 'ROWS = [{"id": 1}, {"id": 3}, {"id": 2}]', "POWERS = (2**1, 2**0, 2**2)",
        "POWERS = (2**0, 2**2, 2**1)", "return [10, 0, 0xa][k]"]
