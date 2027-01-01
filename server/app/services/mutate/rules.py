"""
Operators for what a line-by-line operator leaves looking tested, such as one entry of a table. Python only.

They run after the operators in ``mutants``, which keep the IDs and the order they had.
"""

from __future__ import annotations

import ast
import collections
import datetime
import decimal
import fractions
import functools
from pathlib import Path
from typing import Callable, Iterator

from app.services.mutate import mutants as gen

text = gen._text
TABLES = frozenset({"dictionary", "list", "tuple", "set"})
EMPTY = frozenset({"[]", "{}", "()", '""', "''", "set()", "dict()", "list()"})
WRAPPERS = frozenset({"frozenset", "set", "dict", "list", "tuple", "MappingProxyType", "OrderedDict"})
CAN_BE_EMPTY = (str, bytes, bytearray, int, float, complex, bool, list, dict, tuple, set, frozenset, range, memoryview,
                collections.deque, collections.Counter, collections.OrderedDict, collections.defaultdict,
                datetime.timedelta, decimal.Decimal, fractions.Fraction)
CAN_BE_EMPTY_NAMES = {t.__name__ for t in CAN_BE_EMPTY} | {"get", "pop", "Any", "Sequence", "Mapping"}
VALUE_ATTRIBUTES = frozenset(a for t in CAN_BE_EMPTY for a in dir(t))
NEVER_FALSY = frozenset({"Callable", "Path", "PurePath", "PosixPath", "datetime", "date", "time", "Match", "Pattern", "ModuleType",
                         "Logger", "Lock", "Thread", "Event", "Popen", "Future", "Task", "type", "Type", "Exception", "BaseException"})
MATCHERS = frozenset({"match", "fullmatch", "search"})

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
    types = _types(root, path)
    none_truthy(fn, types, nodes, add)
    tables(fn, root, nodes, add)
    rules_flow.add_rules(fn, nodes, add)


# --- an empty value taken for a missing one


def none_truthy(fn, types: Types, nodes, add: Add) -> None:
    """``x is not None`` → ``x`` and ``x is None`` → ``not x``, unless srcly can tell that ``x`` is never 0 or empty."""
    for n in nodes:
        if n.type != "comparison_operator" or len(n.named_children) != 2 or n.named_children[1].type != "none":
            continue
        op = next((c.type for c in n.children if c.type in ("is", "is not")), None)
        x = n.named_children[0]
        if op is None or _never_falsy(x, fn, types):
            continue
        new = f"not {text(x)}" if op == "is" else text(x) if _is_condition(n) else f"bool({text(x)})"
        add("none-truthy", n.start_byte, n.end_byte, new, line(n))


def _is_condition(n) -> bool:
    """Only whether ``n`` is true counts there, not its value."""
    while n.parent is not None and n.parent.type in ("boolean_operator", "not_operator", "parenthesized_expression"):
        n = n.parent
    p = n.parent
    if p is None:
        return False
    return p.type in ("if_clause", "assert_statement") or (p.type in gen.CONDITIONS and gen._covers(gen._condition(p), n.start_byte, n.end_byte))


def _names(annotation) -> set[str] | None:
    """The outer type names of an annotation, without None: ``Match[str] | None`` → ``{"Match"}``. None: not read."""
    if annotation is None:
        return None
    t = annotation.type
    if t in ("type", "parenthesized_expression") and annotation.named_children:
        return _names(annotation.named_children[0])
    if t == "none":
        return set()
    if t == "identifier":
        return {text(annotation)}
    if t == "attribute":
        return {text(annotation).split(".")[-1]}
    if t in ("binary_operator", "union_type"):
        got = [_names(c) for c in annotation.named_children]
        return None if None in got else set().union(*got)
    if t in ("generic_type", "subscript"):
        head = text(annotation.named_children[0]).split(".")[-1]
        if head in ("Optional", "Union"):
            inner = [c for k in annotation.named_children[1:] for c in (k.named_children if k.type == "type_parameter" else [k])]
            got = [_names(c) for c in inner]
            return None if None in got else set().union(*got)
        return {head}
    if t == "string":
        return None
    return None


class Types:
    """What one file says about which values are objects, so never 0 or empty: its classes, the project's classes it
    imports, and the types and functions whose values it uses as objects (``node.start_byte``). An object may define
    ``__bool__`` or ``__len__`` all the same: srcly reads that for a class it can find, and takes the others as true."""

    def __init__(self, root, path: Path):
        self.root, self.path = root, path
        self.defs = gen._defs(root, True)
        self.used: set[str] = set()  # names of types and functions whose values this file uses as objects
        for fn in (f for fs in self.defs.values() for f in fs):
            uses = {text(n.child_by_field_name("object")) for n in _walk(fn) if n.type == "attribute" and _of_an_object(n)}
            for p in _parameters(fn):
                if _parameter_name(p) in uses:
                    self.used |= _names(p.child_by_field_name("type")) or set()
            for n in _walk(fn):
                left, right = _assigned(n)
                if right is not None and right.type == "call" and text(left) in uses:
                    self.used.add(gen._callee_parts(right)[1])
                elif n.type == "attribute" and n.child_by_field_name("object").type == "call" and _of_an_object(n):
                    self.used.add(gen._callee_parts(n.child_by_field_name("object"))[1])

    def type(self, annotation) -> bool:
        names = _names(annotation)
        return bool(names) and all(n in NEVER_FALSY or n in self.used - CAN_BE_EMPTY_NAMES or self.cls(n) for n in names)

    def cls(self, name: str) -> bool:
        found = _classes(self.root, name) or _imported(self.root, self.path, name, _classes)
        return len(found) == 1 and self._plain(found[0])

    def _plain(self, c) -> bool:
        bases = c.child_by_field_name("superclasses")
        for b in (bases.named_children if bases is not None else []):
            base = text(b).split("[")[0].split(".")[-1]
            if b.type != "keyword_argument" and base not in ("object", "ABC", "Protocol", "Generic", "Enum", "Exception", "BaseModel") and not self.cls(base):
                return False
        return not {"__len__", "__bool__"} & {text(f.child_by_field_name("name")) for f in _walk(c) if f.type == "function_definition"}

    def call(self, call) -> bool:
        receiver, name = gen._callee_parts(call)
        if (name in MATCHERS and receiver) or name in self.used - CAN_BE_EMPTY_NAMES or (not receiver and self.cls(name)):
            return True
        found = self.defs.get(name, []) if receiver in ("", "self", "cls") else []
        return bool(found) and all(self.type(f.child_by_field_name("return_type")) for f in found)


@functools.lru_cache(maxsize=1)
def _types(root, path: Path) -> Types:
    """Once per file: a whole-file run plans every function of it."""
    return Types(root, path)


def _of_an_object(attribute) -> bool:
    return text(attribute.child_by_field_name("attribute")) not in VALUE_ATTRIBUTES


def _parameters(fn) -> list:
    params = fn.child_by_field_name("parameters")
    return params.named_children if params is not None else []


def _parameter_name(p) -> str:
    ident = p.child_by_field_name("name") or next((c for c in p.named_children if c.type == "identifier"), None)
    return text(ident) if ident is not None else ""


def _assigned(n) -> tuple:
    if n.type == "assignment":
        return n.child_by_field_name("left"), n.child_by_field_name("right")
    if n.type == "named_expression":
        return n.child_by_field_name("name"), n.child_by_field_name("value")
    return None, None


def _classes(root, name: str) -> list:
    tops = [t.child_by_field_name("definition") if t.type == "decorated_definition" else t for t in root.named_children]
    return [c for c in tops if c is not None and c.type == "class_definition" and text(c.child_by_field_name("name")) == name]


def _never_falsy(x, fn, types: Types) -> bool:
    """Whether every value of ``x`` but None is true: by its annotation, by the call it comes from, or by its use as an
    object or a function."""
    while x.type in ("parenthesized_expression", "named_expression", "await") and x.named_children:
        x = x.named_children[0] if x.type != "named_expression" else x.child_by_field_name("value")
    if x.type == "call":
        return types.call(x)
    if x.type not in ("identifier", "attribute"):
        return False
    name = text(x)
    if any(_parameter_name(p) == name and types.type(p.child_by_field_name("type")) for p in _parameters(fn)):
        return True
    scope = fn
    if name.startswith("self."):  # set in one method and used in another
        while scope.parent is not None and scope.type != "class_definition":
            scope = scope.parent
    values = []
    for n in _walk(scope):
        if n.type == "attribute" and text(n.child_by_field_name("object")) == name and _of_an_object(n):
            return True
        if n.type == "call" and text(n.child_by_field_name("function")) == name:
            return True
        if n.type == "subscript" and text(n.child_by_field_name("value")) == name and n.child_by_field_name("subscript").type == "string":
            return True  # a record with that key is not empty
        left, right = _assigned(n)
        if left is not None and text(left) == name:
            if types.type(n.child_by_field_name("type")):
                return True
            values.append(right)
    values = [k for v in values if v is not None for k in ((v.named_children[0], v.named_children[2]) if v.type == "conditional_expression" else (v,))]
    values = [v for v in values if v.type != "none"]
    return bool(values) and all(v.type == "call" and types.call(v) for v in values)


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


def _literal(entry):
    stack = [entry]
    while stack:
        n = stack.pop(0)
        if n.type in ("string", "integer", "true", "false"):
            return n
        if n.type == "binary_operator" and text(n.child_by_field_name("operator")) == "**" and text(n.child_by_field_name("right")) == "0":
            continue  # 1 whatever its base is
        kids = [n.child_by_field_name("value")] if n.type == "pair" else n.named_children
        stack = [c for c in kids if c.type != "comment"] + stack
    return None


def _changed(lit) -> tuple[int, int, str] | None:
    """``(start, end, new text)`` of a literal changed as string-literal and swap-constant change one."""
    if lit.type == "string":
        c = gen._string_content(lit)
        if c is None or gen._is_prose(text(lit)[1:-1]):
            return None
        return c[0], c[1], "" if c[1] > c[0] else "srcly"
    v = text(lit)
    new = {"True": "False", "False": "True", "0": "1", "1": "0"}.get(v) or (str(int(v) + 1) if v.isdigit() else None)
    return (lit.start_byte, lit.end_byte, new) if new else None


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
    """At most three mutants for each table: two entries swapped at its end, two in its middle, and for a module-level
    table one value changed. Swaps only where the place of an entry means something: a dict's values, or a list that is
    indexed."""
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
        if not module and _only_keys(value):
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
        nested = not gen._same(leaves[0], table)
        ordered = [leaf for leaf in leaves if leaf.type == "dictionary" or (leaf.type != "set" and (place or nested))]
        if ordered:
            _swap_entries(ordered[-1], len(_entries(ordered[-1])) - 2, add)
            _swap_entries(ordered[0], len(_entries(ordered[0])) // 2 - 1, add)
        if module:
            leaf = leaves[len(leaves) // 2]
            entries = _entries(leaf)
            entry = entries[len(entries) // 4]
            lit = _literal(entry)
            new = _changed(lit) if lit is not None else None
            if new is not None:
                add("table-entry", *new, line(lit))


def _only_keys(table) -> bool:
    """``k in {...}`` reads no value of the dict."""
    p = table.parent
    return table.type == "dictionary" and p is not None and p.type == "comparison_operator" and gen._same(p.named_children[-1], table) and any(
        c.type in ("in", "not in") for c in p.children)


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


# --- an optional argument left out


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
