"""
Operators that take one piece of an expression or of a function's flow away: a clause of a condition, one of two values,
a caught exception, a raised error, an operand. Python only. ``rules`` runs them after its own.
"""

from __future__ import annotations


from app.services.mutate import mutants as gen
from app.services.mutate.rules import EMPTY, Add, _walk, line, text

ARITHMETIC = frozenset({"+", "-", "*", "/", "//", "%", "**", "|", "&"})
NAMES = frozenset({"identifier", "attribute", "subscript"})


def add_rules(fn, nodes, add: Add) -> None:
    clauses(nodes, add)
    raises(fn, add)
    operands(nodes, add)


def _replace(add: Add, kind: str, old, new) -> None:
    add(kind, old.start_byte, old.end_byte, new if isinstance(new, str) else text(new), line(old))


def clauses(nodes, add: Add) -> None:
    """``a and b and c`` without one of its clauses, the same for ``or``, three at most: the last, the first and the one
    in the middle. Not a clause that only keeps a later one from failing: ``x`` in ``x is not None and x.y``. And
    ``0 <= x < 10`` → ``0 <= x`` and ``x < 10``."""
    for n in nodes:
        sides = [c for c in n.named_children if c.type != "comment"]
        if n.type == "comparison_operator" and len(sides) == 3 and len(n.named_children) == 3:
            low, x, high = sides
            if not (text(low) == "0" and x.type == "call" and text(x.child_by_field_name("function")) in ("len", "ord", "abs")):
                add("drop-clause", low.start_byte, x.start_byte, "", line(n))
            add("drop-clause", x.end_byte, high.end_byte, "", line(n))
        if n.type != "boolean_operator" or _operator(n.parent) == _operator(n):
            continue
        parts = _parts(n)
        for i in dict.fromkeys((len(parts) - 1, 0, len(parts) // 2)):
            if _guards(parts[i], parts[i + 1 :]) or (i and text(parts[i]) in EMPTY):  # `rows or []`
                continue
            start = parts[i].start_byte if not i else parts[i - 1].end_byte
            add("drop-clause", start, parts[1].start_byte if not i else parts[i].end_byte, "", line(parts[i]))


def _operator(n) -> str:
    return text(n.child_by_field_name("operator")) if n is not None and n.type == "boolean_operator" else ""


def _parts(n) -> list:
    left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
    return [*(_parts(left) if _operator(left) == _operator(n) else [left]), *(_parts(right) if _operator(right) == _operator(n) else [right])]


def _guards(clause, later: list) -> bool:
    """Whether a later clause uses what this one tests: ``x``, ``not x``, ``x is None``, ``isinstance(x, str)``, and
    ``x != 0`` before a division by ``x``."""
    x = clause
    if x.type == "comparison_operator" and len(x.named_children) == 2 and text(x.named_children[1]) == "0":
        by = text(x.named_children[0])
        return any(k.type == "binary_operator" and text(k.child_by_field_name("operator")) in ("/", "//", "%")
                   and text(k.child_by_field_name("right")) == by for part in later for k in _walk(part))
    if x.type == "not_operator":
        x = x.named_children[0]
    if x.type == "comparison_operator" and len(x.named_children) == 2 and x.named_children[1].type == "none":
        x = x.named_children[0]
    elif x.type == "call" and text(x.child_by_field_name("function")) == "isinstance":
        x = x.child_by_field_name("arguments").named_children[0]
    return x.type in NAMES and any(text(k) == text(x) for part in later for k in _walk(part) if k.type == x.type)


def _clauses_of(fn):
    """``fn``'s own ``except`` clauses and ``raise`` statements."""
    for n in _walk(fn.child_by_field_name("body") or fn):
        if n.type in ("except_clause", "raise_statement") and gen._same(gen._owner(n), fn):
            yield n


def _in_group(n) -> bool:
    """In an ``except*`` handler, which may not return."""
    while n is not None and n.type != "function_definition":
        if n.type == "except_group_clause" or (n.type == "except_clause" and any(c.type in ("*", "except*") for c in n.children)):
            return True
        n = n.parent
    return False


def raises(fn, add: Add) -> None:
    """``raise X``, and a bare ``raise`` that passes an error on, → ``return``: the caller gets None in place of it."""
    for n in _clauses_of(fn):
        if n.type == "raise_statement" and "NotImplementedError" not in text(n) and not _in_group(n):
            _replace(add, "drop-raise", n, "return")


def _identity(op: str, right) -> bool:
    """swap-constant makes the same program: ``x + 1`` → ``x + 0``."""
    return op in ("+", "-", "**") and text(right) == "1"


def operands(nodes, add: Add) -> None:
    """``a + b`` → ``a``, for each arithmetic operator."""
    for n in nodes:
        if n.type != "binary_operator":
            continue
        op, left, right = text(n.child_by_field_name("operator")), n.child_by_field_name("left"), n.child_by_field_name("right")
        if op in ARITHMETIC and not _identity(op, right) and not gen._timing(right):
            _replace(add, "drop-operand", n, left)
