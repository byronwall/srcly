"""
Operators for what a line-by-line operator leaves looking tested, such as one entry of a table. Python only.

They run after the operators in ``mutants``, which keep the IDs and the order they had.
"""

from __future__ import annotations

import ast
import functools
from pathlib import Path
from typing import Callable, Iterator

from app.services.mutate import mutants as gen

text = gen._text
TABLES = frozenset({"dictionary", "list", "tuple", "set"})
EMPTY = frozenset({"[]", "{}", "()", '""', "''", "set()", "dict()", "list()"})
WRAPPERS = frozenset({"frozenset", "set", "dict", "list", "tuple", "MappingProxyType", "OrderedDict"})

Add = Callable[[str, int, int, str, int], None]


def own(fn) -> Iterator:
    """The nodes of ``fn``'s own code where a survivor can be a lead: see ``mutants`` for what is left out and why."""
    body = fn.child_by_field_name("body")
    stack = [body] if body is not None else []
    while stack:
        n = stack.pop()
        t = n.type
        if t in gen.FN or t in gen.CONTAINERS or t in gen.TYPE_NODES or t in gen.QUIET_NODES or t == "comment":
            continue
        if t == "call" and (gen._is_quiet_call(n) or gen._is_exception_call(n)):
            continue
        if t in ("assignment", "augmented_assignment") and gen._quiet_receiver_field(n.child_by_field_name("left")):
            continue
        if t == "string" and gen._is_docstring(n):
            continue
        yield n
        stack.extend(reversed(n.children))


def line(n) -> int:
    return n.start_point.row + 1


def _walk(node) -> Iterator:
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(n.children)


def _joins(before: str, after: str) -> bool:
    return (before.isalnum() or before == "_") and (after.isalnum() or after in ("_", '"', "'"))


def add_rules(fn, root, path: Path, add: Add) -> None:
    from app.services.mutate import rules_flow  # it reads this module's helpers

    src = path.read_bytes()
    plain = add

    def add(kind: str, start: int, end: int, new: str, row: int) -> None:
        """``if(a) and b`` without its first clause is ``if b``, not ``ifb``."""
        before, after = (src[i : i + 1].decode(errors="replace") for i in (start - 1, end))
        if before == "{" and new[:1] == "{":  # in an f-string, `{{` is a brace
            return
        left = " " if _joins(before, new[:1] or after) else ""
        plain(kind, start, end, left + new + (" " if new and after not in ("'", '"') and _joins(new[-1], after) else ""), row)

    nodes = list(own(fn))
    tables(fn, root, nodes, add)
    nones(root, path, nodes, add)
    rules_flow.add_rules(fn, nodes, add)


def _parameters(fn) -> list:
    params = fn.child_by_field_name("parameters")
    return params.named_children if params is not None else []


def _parameter_name(p) -> str:
    if p.type == "identifier":
        return text(p)
    ident = p.child_by_field_name("name") or next((c for c in p.named_children if c.type == "identifier"), None)
    return text(ident) if ident is not None else ""


# --- data in tables and strings


def _entries(table) -> list:
    kids = [c for c in table.named_children if c.type != "comment"]
    if table.type == "dictionary":
        return [c.child_by_field_name("value") for c in kids] if all(c.type == "pair" for c in kids) else []
    return [] if any(c.type in ("list_splat", "dictionary_splat") for c in kids) else kids


def _leaves(table) -> list:
    """The tables in ``table`` that hold the entries: itself, or the rows of a table of tables."""
    entries = _entries(table)
    rows = [e for e in entries if e.type in TABLES and len(_entries(e)) >= 3]
    return [leaf for r in rows for leaf in _leaves(r)] or ([table] if len(entries) >= 3 else [])


def _table(value):
    """The table literal of ``{...}``, ``frozenset({...})``."""
    value = gen._unwrap(value)
    if value.type == "call" and gen._callee_parts(value)[1] in WRAPPERS:
        args = value.child_by_field_name("arguments")
        value = args.named_children[0] if args is not None and len(args.named_children) == 1 else value
    return value if value.type in TABLES else None


def _constants(root, names: set[str]) -> dict[str, object]:
    """Module-level ``NAME = <value>`` for ``names``."""
    out = {}
    for top in root.named_children:
        a = top.named_children[0] if top.type == "expression_statement" and top.named_children else None
        if a is not None and a.type == "assignment":
            left, right = a.child_by_field_name("left"), a.child_by_field_name("right")
            if left is not None and right is not None and left.type == "identifier" and text(left) in names:
                out[text(left)] = right
    return out


def tables(fn, root, nodes, add: Add) -> None:
    """A module-level table in three parts, each broken whole: one survivor says that no test checks any entry of its
    part. In a table of the function itself, where each literal has a mutant already, two entries swapped at its end and
    two in its middle, where the place of an entry means something: a dict's values, or a list that is indexed."""
    indexed = {text(n.child_by_field_name("value")) for n in nodes
               if n.type == "subscript" and not any(c.type == "slice" for c in n.named_children)}
    local = {}
    for n in nodes:
        if n.type == "assignment" and n.child_by_field_name("right") is not None:
            local[n.child_by_field_name("right").start_byte] = text(n.child_by_field_name("left"))
    found = [(name, v, True) for name, v in _constants(root, gen._free_reads(fn)).items()]
    taken: list[tuple[int, int]] = []
    for n in nodes:
        if (n.type in TABLES or n.type == "string") and not any(a <= n.start_byte and n.end_byte <= b for a, b in taken):
            taken.append((n.start_byte, n.end_byte))
            p = n.parent
            direct = p is not None and p.type == "subscript" and gen._same(p.child_by_field_name("value"), n)
            name = local.get(n.start_byte, "")
            found.append((text(n) if direct else name, n, False))
    for name, value, module in found:
        if not module and value.type == "dictionary" and _only_keys(value):
            continue
        place = name in indexed
        if value.type == "string":
            if place:
                _swap_chars(value, add)
            continue
        table = _table(value)
        leaves = _leaves(table) if table is not None else []
        if not leaves:
            continue
        if module:
            uses = [n for n in nodes if n.type == "identifier" and text(n) == name]
            whole = table if len(_entries(table)) >= 3 else leaves[0]
            keyed = whole.type == "dictionary" and not (uses and all(_only_keys(n) for n in uses))
            _parts(whole, keyed or (place and whole.type in ("list", "tuple")), add)
            continue
        nested = not gen._same(leaves[0], table)
        ordered = [leaf for leaf in leaves if leaf.type == "dictionary" or (leaf.type != "set" and (place or nested))]
        if ordered:
            _swap_entries(ordered[-1], len(_entries(ordered[-1])) - 2, add)
            _swap_entries(ordered[0], len(_entries(ordered[0])) // 2 - 1, add)


def _parts(table, placed: bool, add: Add) -> None:
    """Each third of ``table``. Where the place of a value means something (``placed``: a dict's values, a list that is
    indexed), each gets the value after it; else the entries go: a set, a list that is only searched or looped over."""
    entries = _entries(table) if placed or table.type != "dictionary" else [c for c in table.named_children if c.type == "pair"]
    n = len(entries)
    for a, b in ((n * i // 3, n * (i + 1) // 3) for i in range(3)):
        if not placed:
            if b < n:
                add("table-part", entries[a].start_byte, entries[b].start_byte, "", line(entries[a]))
            else:
                add("table-part", entries[a - 1].end_byte, entries[-1].end_byte, "", line(entries[a]))
            continue
        src, out, at = table.text, [], entries[a].start_byte
        for i in range(a, b):
            out.append(src[at - table.start_byte : entries[i].start_byte - table.start_byte].decode())
            out.append(_another(entries, i))
            at = entries[i].end_byte
        if any(_another(entries, i) != text(entries[i]) for i in range(a, b)):
            add("table-part", entries[a].start_byte, entries[b - 1].end_byte, "".join(out), line(entries[a]))


def _another(entries: list, i: int) -> str:
    """The value of the next entry that has another one; the same text when none has, or when it is a sentence."""
    own = text(entries[i])
    if gen._is_prose(own.strip("'\"")):
        return own
    later = (text(e) for e in (*entries[i + 1 :], *entries[:i]))
    return next((t for t in later if not _same_value(t, own)), own)


def _only_keys(table) -> bool:
    """``k in {...}`` and ``for k in {...}`` read no value of the dict."""
    p = table.parent
    if p is None:
        return False
    if p.type in ("for_statement", "for_in_clause"):
        return gen._same(p.child_by_field_name("right"), table)
    return p.type == "comparison_operator" and gen._same(p.named_children[-1], table) and any(c.type in ("in", "not in") for c in p.children)


def _same_value(a: str, b: str) -> bool:
    """``10`` and ``0xa``, ``"a"`` and ``'a'``."""
    try:
        return repr(ast.literal_eval(a)) == repr(ast.literal_eval(b))
    except (ValueError, SyntaxError, TypeError, MemoryError):
        return a == b


def _swap_entries(table, at: int, add: Add) -> None:
    entries = _entries(table)
    a, b = entries[at], entries[at + 1]
    ta, tb = text(a), text(b)
    if _same_value(ta, tb) or any(gen._is_prose(t.strip("'\"")) for t in (ta, tb)):
        return
    whole = a.parent if a.parent.type != "pair" else a.parent.parent
    src = whole.text
    between = src[a.end_byte - whole.start_byte : b.start_byte - whole.start_byte].decode()
    add("swap-entry", a.start_byte, b.end_byte, tb + between + ta, line(a))


def _swap_chars(s, add: Add) -> None:
    c = gen._string_content(s)
    if c is None:
        return
    body = s.text[c[0] - s.start_byte : c[1] - s.start_byte].decode()
    if len(body) < 3 or any(c in body for c in "\\'\""):  # a quote could close the string
        return
    for i in dict.fromkeys((len(body) // 2 - 1, len(body) - 2)):
        new = body[:i] + body[i + 1] + body[i] + body[i + 2 :]
        if new != body:
            add("swap-chars", c[0], c[1], new, line(s))


# --- None for an argument that is needed


def _module_file(path: Path, module: str) -> Path | None:
    """The file of ``from <module> import ...``, in this file's package or under a folder above it."""
    dots = len(module) - len(module.lstrip("."))
    parts = [p for p in module.strip(".").split(".") if p]
    bases = [path.parents[dots - 1]] if dots else list(path.parents)[:6]
    for base in bases:
        for f in (base.joinpath(*parts).with_suffix(".py") if parts else base / "__init__.py", base.joinpath(*parts, "__init__.py")):
            if f.is_file():
                return f
    return None


def _imported(root, path: Path, name: str, find: Callable) -> list:
    """``find(root, name)`` in the project's file that ``name`` is imported from."""
    for top in root.named_children:
        if top.type != "import_from_statement":
            continue
        for k in top.children_by_field_name("name"):
            asked = k.child_by_field_name("alias") or k
            if text(asked) != name:
                continue
            f = _module_file(path, text(top.child_by_field_name("module_name")))
            if f is None:
                return []
            other = gen._parse(f, f.read_bytes(), "python")
            return find(getattr(other, "root_node", other), text(k.child_by_field_name("name") or k))
    return []


def _functions(root, name: str) -> list:
    return [d for d in _defs(root).get(name, []) if gen._owner(d) is None and not _is_method(d)]


@functools.lru_cache(maxsize=1)
def _defs(root) -> dict[str, list]:
    """Once per file: a whole-file run plans every function of it."""
    return gen._defs(root, True)


def _defaults(f, method: bool) -> list[str | None]:
    """Each positional parameter's default; None for a parameter that is needed."""
    out: list[str | None] = []
    params = f.child_by_field_name("parameters")
    for p in (params.named_children if params is not None else []):
        if p.type in ("comment", "positional_separator"):
            continue
        if p.type in ("keyword_separator", "list_splat_pattern", "dictionary_splat_pattern") or (
                p.type == "typed_parameter" and p.named_children and p.named_children[0].type.endswith("splat_pattern")):
            break
        value = p.child_by_field_name("value") if p.type in ("default_parameter", "typed_default_parameter") else None
        out.append(text(value) if value is not None else None)
    return out[1:] if method else out


def nones(root, path: Path, nodes, add: Add) -> None:
    """``f(a, b)`` → ``f(a, None)``, the last argument that ``f`` needs, for a function of this project and for
    ``str``: a test that runs the call and never looks at what it was given does not notice."""
    for n in nodes:
        args = n.child_by_field_name("arguments") if n.type == "call" else None
        if args is None or args.type != "argument_list":
            continue
        kids = [c for c in args.named_children if c.type != "comment"]
        if not kids or any(c.type in ("list_splat", "dictionary_splat") for c in kids):
            continue
        receiver, name = gen._callee_parts(n)
        if receiver == "" and name == "str":
            needed = 1
        else:
            found = _called(root, path, receiver, name)
            if len(found) != 1:
                continue
            needed = sum(d is None for d in _defaults(found[0], bool(receiver)))
            if needed and not _reads(found[0], needed - (not receiver)):
                continue
        given = [c for c in kids if c.type != "keyword_argument"]
        if len(given) < needed:
            continue  # by keyword, which drop-kwarg covers
        given = given[:needed]
        if given and given[-1].type in ("identifier", "attribute", "subscript", "call", "binary_operator", "conditional_expression", "list", "dictionary"):
            add("none-arg", given[-1].start_byte, given[-1].end_byte, "None", line(given[-1]))


def _reads(f, at: int) -> bool:
    """Whether ``f`` reads its parameter ``at``, ``self`` counted."""
    params = [p for p in _parameters(f) if p.type not in ("comment", "positional_separator")]
    name = _parameter_name(params[at])
    return any(n.type == "identifier" and text(n) == name for n in _walk(f.child_by_field_name("body")))


def _called(root, path: Path, receiver: str, name: str) -> list:
    """The functions of this file, or of a file it imports from, that a call may mean."""
    if receiver not in ("", "self", "cls"):
        return []
    found = [f for f in _defs(root).get(name, []) if bool(receiver) == _is_method(f)]
    return found or ([] if receiver else _imported(root, path, name, _functions))


def _is_method(f) -> bool:
    p = f.parent
    while p is not None and p.type in ("block", "decorated_definition"):
        p = p.parent
    return p is not None and p.type == "class_definition"
