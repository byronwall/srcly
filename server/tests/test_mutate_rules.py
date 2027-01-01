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


def test_each_part_of_a_table_is_broken_whole(tmp_path):
    source = """
        RATES = {"a": 1, "b": 2, "c": 3, "d": 4, "e": 4, "f": 6}


        def f(x):
            return {}
        """
    values = ['RATES = {"a": 2, "b": 3, "c": 3, "d": 4, "e": 4, "f": 6}', 'RATES = {"a": 1, "b": 2, "c": 4, "d": 6, "e": 4, "f": 6}',
              'RATES = {"a": 1, "b": 2, "c": 3, "d": 4, "e": 6, "f": 1}']
    assert made(tmp_path, "table-part", source.replace("{}", "RATES[x]")) == values
    assert made(tmp_path, "table-part", source.replace("{}", "x in RATES and RATES[x]")) == values
    assert made(tmp_path, "table-part", source.replace("{}", "x in RATES")) == [  # only the keys count there
        'RATES = {"c": 3, "d": 4, "e": 4, "f": 6}', 'RATES = {"a": 1, "b": 2, "e": 4, "f": 6}', 'RATES = {"a": 1, "b": 2, "c": 3, "d": 4}']


def test_the_order_of_a_list_matters_only_when_it_is_indexed(tmp_path):
    source = """
        SIZES = ["s", "m", "l", "xl"]


        def f(x):
            return {}
        """
    assert made(tmp_path, "table-part", source.replace("{}", "x in SIZES")) == [
        'SIZES = ["m", "l", "xl"]', 'SIZES = ["s", "l", "xl"]', 'SIZES = ["s", "m"]']
    assert made(tmp_path, "table-part", source.replace("{}", "SIZES[x]")) == [
        'SIZES = ["m", "m", "l", "xl"]', 'SIZES = ["s", "l", "l", "xl"]', 'SIZES = ["s", "m", "xl", "s"]']


def test_a_table_over_several_lines_loses_whole_entries(tmp_path):
    made(tmp_path, "table-part", """
        KINDS = frozenset({
            "book",  # paper
            "map",
            "card",  # the last
        })


        def f(x):
            return x in KINDS
        """)
    plan = gen.plan(tmp_path / "shop.py", "f")
    src = (tmp_path / "shop.py").read_bytes()
    got = [eval(m.apply(src).split(b"\n\n\n")[0].split(b"=", 1)[1]) for m in plan.mutants if m.kind == "table-part"]
    assert got == [{"map", "card"}, {"book", "card"}, {"book", "map"}]


def test_a_table_of_the_function_has_neighbors_swapped(tmp_path):
    assert made(tmp_path, "swap-entry", """
        def f(x):
            return {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5}[x]
        """) == ['return {"a": 1, "b": 3, "c": 2, "d": 4, "e": 5}[x]', 'return {"a": 1, "b": 2, "c": 3, "d": 5, "e": 4}[x]']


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
        def f(k):
            if k in {"a": 1, "b": 2, "c": 3}:
                return [0, 10, 0xa][k]
            return '''a"b'''[k]
        """
    assert made(tmp_path, "swap-chars", source) == []
    assert made(tmp_path, "swap-entry", source) == ["return [10, 0, 0xa][k]"]
