"""The operators in ``mutate/rules_flow.py``: one piece of an expression or of the function's flow taken away."""

from test_mutate_rules import made


def test_each_clause_of_a_condition_is_dropped_once(tmp_path):
    assert made(tmp_path, "drop-clause", """
        def f(a, b, c):
            return a > 1 and b > 1 and c > 1
        """) == ["return b > 1 and c > 1", "return a > 1 and c > 1", "return a > 1 and b > 1"]


def test_one_side_of_a_range_is_dropped(tmp_path):
    assert made(tmp_path, "drop-clause", """
        def f(x):
            return 0 <= x < 10
        """) == ["return x < 10", "return 0 <= x"]


def test_a_clause_that_keeps_the_next_from_failing_stays(tmp_path):
    assert made(tmp_path, "drop-clause", """
        def f(x, y):
            return x is not None and x > 1 or isinstance(y, str) and y.strip()
        """) == ["return isinstance(y, str) and y.strip()", "return x is not None or isinstance(y, str) and y.strip()",
                 "return x is not None and x > 1", "return x is not None and x > 1 or isinstance(y, str)"]


def test_a_raise_returns(tmp_path):
    assert made(tmp_path, "drop-raise", """
        def f(x):
            if x < 0:
                raise ValueError("below zero")
            if x == 1:
                raise NotImplementedError
            try:
                x.close()
            except OSError:
                raise  # passes the error on

            def inner():
                raise KeyError(x)
            return inner
        """) == ["return", "return  # passes the error on"]


def test_an_operand_is_dropped(tmp_path):
    assert made(tmp_path, "drop-operand", """
        def f(price, unit, n):
            return str(price % 100) + unit, n + 1
        """) == ["return str(price % 100), n + 1", "return str(price) + unit, n + 1"]


def test_a_clause_that_goes_leaves_a_space_after_the_keyword(tmp_path):
    assert made(tmp_path, "drop-clause", """
        def f(a, b):
            if(a) and b:
                return 1
        """) == ["if b:", "if(a):"]


def test_a_clause_that_falls_back_to_an_empty_value_stays(tmp_path):
    assert made(tmp_path, "drop-clause", """
        def f(shop):
            return shop.items or []
        """) == ["return []"]


def test_a_clause_that_cannot_fail_stays(tmp_path):
    assert made(tmp_path, "drop-clause", """
        def f(x, rows):
            if 0 <= len(rows) < 9:
                return x != 0 and 1 / x
            return (x <  # the cap
                    5)
        """) == ["if 0 <= len(rows):", "return x != 0"]


def test_a_raise_in_an_exception_group_stays(tmp_path):
    assert made(tmp_path, "drop-raise", """
        def f(g):
            try:
                g()
            except* ValueError as e:
                raise KeyError(3)
        """) == []
