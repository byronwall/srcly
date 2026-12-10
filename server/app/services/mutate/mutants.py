"""
Mutants for one function, from the branch markers srcly already records.

The analyzers call ``MarkerSink.add("complexity", node, note)`` at every decision point. ``NodeSink``
keeps those nodes, so a mutant can replace their exact bytes. Only markers inside the symbol count,
not those in a nested function: the rule srcly uses for CCN.

| Marker                  | Mutant                                                               |
| ----------------------- | -------------------------------------------------------------------- |
| ``if``, ``while``, ``?:`` | negate: the condition becomes ``!(c)`` / ``not (c)``               |
| ``if`` with no ``else`` whose body ends in return, throw, continue or break | drop-guard: the condition becomes false |
| ``<``, ``<=``, ``>``, ``>=`` in such a condition | off-by-one: ``<`` ↔ ``<=``, ``>`` ↔ ``>=``     |
| ``&&``, ``||``, ``and``, ``or`` | swap-logic                                                   |
| the function body       | control: a throw before the first statement; the tests must kill it  |

``for``, ``case``, ``catch``, ``except``, ``with``, ``match`` and ``??`` get no mutant; they are counted
in ``skipped``. The order is the control, then off-by-one, drop-guard, swap-logic and negate: in the
first measurement negate survived 2 of 79 times, off-by-one 12 of 23.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.services.markers import MarkerSink

TS_SUFFIXES = {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"}
TS_FN = frozenset({
    "function_declaration", "generator_function_declaration", "method_definition",
    "arrow_function", "function_expression", "generator_function", "function",
})
PY_FN = frozenset({"function_definition", "lambda"})
FN = TS_FN | PY_FN
CONTAINERS = frozenset({"class_declaration", "abstract_class_declaration", "class", "class_definition"})
GUARD_ENDS = frozenset({"return_statement", "throw_statement", "continue_statement", "break_statement", "raise_statement"})
CMP = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}
CONDITIONS = frozenset({"if_statement", "elif_clause", "while_statement", "ternary_expression", "conditional_expression"})
LOGIC = {"&&": "||", "||": "&&", "and": "or", "or": "and"}
ORDER = {"control": 0, "off-by-one": 1, "drop-guard": 2, "swap-logic": 3, "negate": 4}


@dataclass(frozen=True)
class Mutant:
    kind: str
    line: int
    start: int
    end: int
    old: str
    new: str

    def apply(self, src: bytes) -> bytes:
        return src[: self.start] + self.new.encode() + src[self.end :]


@dataclass
class Plan:
    path: str
    symbol: str
    language: str
    lines: tuple[int, int]
    decision_points: int
    nested_functions: int  # nested functions that hold decision points of their own
    mutants: list[Mutant]  # the control first
    src: bytes  # the bytes the offsets point into
    skipped: dict[str, int] = field(default_factory=dict)
    start: int = -1  # the function's first byte; -1 for a module plan


class NodeSink(MarkerSink):
    """A marker sink that keeps each complexity marker's node, for its exact bytes."""

    def __init__(self) -> None:
        super().__init__()
        self.nodes: list[tuple[str, object]] = []

    def add(self, metric, node, note="", *, span=False):
        super().add(metric, node, note, span=span)
        if metric == "complexity":
            self.nodes.append((note, node))


class SymbolError(SystemExit):
    pass


def language(path: Path) -> str | None:
    if path.suffix == ".py":
        return "python"
    return "typescript" if path.suffix in TS_SUFFIXES else None


def _analyze(path: Path, src: bytes, lang: str):
    """The analyzer's complexity marker nodes for ``src``: the bytes srcly planned from, not a second read."""
    import tempfile

    from app.services.python.python_analysis import PythonTreeSitterAnalyzer
    from app.services.typescript.typescript_analysis import TreeSitterAnalyzer

    analyzer = PythonTreeSitterAnalyzer() if lang == "python" else TreeSitterAnalyzer()
    sink = NodeSink()
    analyzer.markers = sink
    # The analyzers read a path. Give them a file with the same name, so a save between srcly's read
    # and theirs cannot hand them other bytes.
    with tempfile.TemporaryDirectory(prefix="srcly-mutate-plan-") as d:
        same = Path(d) / path.name
        same.write_bytes(src)
        analyzer.analyze_file(str(same))
    return sink.nodes


def _parse(path: Path, src: bytes, lang: str):
    from tree_sitter import Parser

    if lang == "python":
        from app.services.python.python_analysis import PYTHON_LANGUAGE as grammar
    else:
        # The analyzer's own choice: TypeScript for *.ts, TSX for the rest (JS may hold JSX).
        from app.services.typescript import typescript_analysis as ts

        grammar = ts.TYPESCRIPT_LANGUAGE if str(path).endswith("ts") else ts.TSX_LANGUAGE
    return Parser(grammar).parse(src).root_node


def _text(node) -> str:
    return node.text.decode("utf-8", errors="replace")


def _own_name(node) -> str | None:
    name = node.child_by_field_name("name")
    if name is not None and node.type != "lambda":
        return _text(name)
    p = node.parent
    if p is None:
        return None
    if p.type in ("variable_declarator", "public_field_definition", "field_definition"):
        n = p.child_by_field_name("name") or p.child_by_field_name("property")
        return _text(n) if n is not None else None
    if p.type == "pair":
        n = p.child_by_field_name("key")
        return _text(n).strip("'\"") if n is not None else None
    if p.type == "assignment_expression":
        left = p.child_by_field_name("left")
        if left is not None:
            prop = left.child_by_field_name("property")
            return _text(prop if prop is not None else left)
    return None


def _qual(node) -> list[str]:
    """Names from the outermost container to ``node``: ``["Outer", "method"]``."""
    parts = [_own_name(node) or "<anonymous>"]
    p = node.parent
    while p is not None:
        if p.type in CONTAINERS or p.type in FN:
            n = _own_name(p) if p.type in FN else (_text(p.child_by_field_name("name")) if p.child_by_field_name("name") else None)
            if n:
                parts.insert(0, n)
        elif p.type == "object" and p.parent is not None and p.parent.type == "variable_declarator":
            n = p.parent.child_by_field_name("name")
            if n is not None:
                parts.insert(0, _text(n))
        p = p.parent
    return parts


def find_function(root, symbol: str, path: str):
    """The function ``symbol`` names: ``name``, ``Outer.name``, or ``name@line`` when several share it."""
    name, _, at_line = symbol.partition("@")
    want = name.split(".")
    found = []
    stack = [root]
    while stack:
        n = stack.pop()
        if n.type in FN and n.type != "lambda" and _qual(n)[-len(want):] == want:
            found.append(n)
        stack.extend(n.children)
    if at_line:
        if not at_line.isdigit():
            raise SymbolError(f"--at {path}:{symbol}: the part after @ must be a line number")
        found = [n for n in found if n.start_point.row + 1 <= int(at_line) <= n.end_point.row + 1]
    if not found:
        raise SymbolError(f"--at {path}:{symbol}: no function named {name} in {path}")
    if len(found) > 1:
        # A nested match lies inside an outer one; say which by line.
        found.sort(key=lambda n: n.start_byte)
        where = ", ".join(f"{'.'.join(_qual(n))}@{n.start_point.row + 1}" for n in found)
        raise SymbolError(f"--at {path}:{symbol}: {len(found)} functions match ({where}); add @<line>")
    return found[0]


def _owner(node):
    """The nearest function around ``node``: the scope its marker counts toward."""
    p = node.parent
    while p is not None and p.type not in FN:
        p = p.parent
    return p


def _same(a, b) -> bool:
    return a is not None and b is not None and (a.start_byte, a.end_byte, a.type) == (b.start_byte, b.end_byte, b.type)


def _condition(node):
    if node.type == "conditional_expression":
        # `a if c else b`: the grammar names no field.
        named = node.named_children
        return named[1] if len(named) == 3 else None
    c = node.child_by_field_name("condition")
    if c is not None and c.type == "parenthesized_expression" and len(c.named_children) == 1:
        return c.named_children[0]
    return c


def _comparisons(cond):
    """``<``, ``<=``, ``>``, ``>=`` tokens in ``cond``, not in a nested function."""
    out, stack = [], [cond]
    while stack:
        n = stack.pop()
        if n.type in FN:
            continue
        if n.type in ("binary_expression", "comparison_operator"):
            out.extend(ch for ch in n.children if not ch.is_named and ch.type in CMP)
        stack.extend(n.children)
    return out


def _is_guard(node, py: bool) -> bool:
    """An ``if`` with no ``else`` (or ``elif``) whose body ends by leaving: return, throw, continue, break."""
    if node.type != "if_statement":
        return False
    if py and any(ch.type in ("else_clause", "elif_clause") for ch in node.children):
        return False
    if not py and node.child_by_field_name("alternative") is not None:
        return False
    body = node.child_by_field_name("consequence")
    if body is None:
        return False
    stmts = body.named_children if body.type in ("statement_block", "block") else [body]
    stmts = [s for s in stmts if s.type != "comment"]
    return bool(stmts) and stmts[-1].type in GUARD_ENDS


def _control(fn, src: bytes, py: bool):
    """A throw before the function's first statement (after a docstring); for an expression body, in its place."""
    body = fn.child_by_field_name("body")
    if body is None:
        return None
    stmt = 'raise RuntimeError("srcly mutate control")' if py else 'throw new Error("srcly mutate control");'
    if body.type not in ("statement_block", "block"):
        # An arrow function's expression body.
        new = f'(() => {{ {stmt} }})()'
        return Mutant("control", body.start_point.row + 1, body.start_byte, body.end_byte, _text(body), new)
    stmts = [s for s in body.named_children if s.type != "comment"]
    if not stmts:
        return None
    first = stmts[0]
    if py and first.type == "expression_statement" and first.named_children and first.named_children[0].type == "string":
        if len(stmts) == 1:
            # Only a docstring: put the raise after it.
            indent = src[src.rfind(b"\n", 0, first.start_byte) + 1 : first.start_byte].decode()
            return Mutant("control", first.end_point.row + 1, first.end_byte, first.end_byte, "", f"\n{indent}{stmt}")
        first = stmts[1]
    indent = src[src.rfind(b"\n", 0, first.start_byte) + 1 : first.start_byte].decode()
    if indent.strip():
        # The statement shares its line with `{` or `:`; a newline keeps the indent right.
        return Mutant("control", first.start_point.row + 1, first.start_byte, first.start_byte, "", f"{stmt} " if not py else f"{stmt}; ")
    return Mutant("control", first.start_point.row + 1, first.start_byte, first.start_byte, "", f"{stmt}\n{indent}")


def plan(path: Path, symbol: str, shown: str | None = None, start: int | None = None) -> Plan:
    """
    Every mutant for ``symbol`` in ``path``, the control first. ``shown`` is the path to print. ``start``, the
    function's first byte, finds it in place of the name (the function around a caller-written mutant).
    """
    shown = shown or str(path)
    lang = language(path)
    if lang is None:
        raise SymbolError(f"--at {shown}: srcly mutate reads TypeScript, JavaScript and Python files only")
    src = path.read_bytes()
    py = lang == "python"
    fn = _at_byte(_parse(path, src, lang), start) if start is not None else find_function(_parse(path, src, lang), symbol, shown)
    if fn is None:
        raise SymbolError(f"{shown}: no function starts at byte {start}")
    markers = _analyze(path, src, lang)
    in_fn = [(note, n) for note, n in markers if fn.start_byte <= n.start_byte < fn.end_byte]
    own = [(note, n) for note, n in in_fn if _same(_owner(n), fn)]
    nested = {(o.start_byte, o.end_byte) for _, n in in_fn if not _same(o := _owner(n), fn) and o is not None}

    out: list[Mutant] = []
    seen: set[tuple[int, int, str]] = set()
    skipped: dict[str, int] = {}

    def add(kind: str, start: int, end: int, new: str, line: int) -> None:
        if (start, end, new) in seen:
            return
        seen.add((start, end, new))
        out.append(Mutant(kind, line, start, end, src[start:end].decode("utf-8", errors="replace"), new))

    for note, node in own:
        line = node.start_point.row + 1
        if node.type in ("binary_expression", "boolean_operator") and note in LOGIC:
            op = node.child_by_field_name("operator")
            if op is None:
                skipped[note] = skipped.get(note, 0) + 1
                continue
            add("swap-logic", op.start_byte, op.end_byte, LOGIC[note], line)
        elif node.type in CONDITIONS:
            cond = _condition(node)
            if cond is None:
                skipped[note] = skipped.get(note, 0) + 1
                continue
            text = _text(cond)
            add("negate", cond.start_byte, cond.end_byte, f"not ({text})" if py else f"!({text})", line)
            if _is_guard(node, py):
                add("drop-guard", cond.start_byte, cond.end_byte, "False" if py else "false", line)
            for op in _comparisons(cond):
                add("off-by-one", op.start_byte, op.end_byte, CMP[op.type], op.start_point.row + 1)
        else:
            skipped[note] = skipped.get(note, 0) + 1

    out.sort(key=lambda m: (ORDER[m.kind], m.start, m.new))
    control = _control(fn, src, py)
    return Plan(
        path=shown,
        symbol=symbol,
        language=lang,
        lines=(fn.start_point.row + 1, fn.end_point.row + 1),
        decision_points=len(own),
        nested_functions=len(nested),
        mutants=([control] if control else []) + out,
        src=src,
        skipped=skipped,
        start=fn.start_byte,
    )


def enclosing(path: Path, src: bytes, offset: int) -> tuple[str, int] | None:
    """
    The innermost named function around byte ``offset`` of ``src``: its name for the report (``Outer.name@line``) and
    its first byte, which finds it again (a name can hold a dot or an @). None at module level. An anonymous function
    (a callback) gives way to the named one around it. ``src`` may be the mutated file: its first byte is the same as
    long as the change is inside it.
    """
    lang = language(path)
    if lang is None:
        return None
    node = _parse(path, src, lang).descendant_for_byte_range(offset, offset)
    while node is not None:
        if node.type in FN and node.type != "lambda" and node.start_byte <= offset < node.end_byte and _qual(node)[-1] != "<anonymous>":
            return f"{'.'.join(_qual(node))}@{node.start_point.row + 1}", node.start_byte
        node = node.parent
    return None


def _at_byte(root, start: int):
    stack = [root]
    while stack:
        n = stack.pop()
        if n.type in FN and n.start_byte == start:
            return n
        stack.extend(c for c in n.children if c.start_byte <= start < c.end_byte)
    return None


def control_for(path: Path, src: bytes, start: int) -> Mutant | None:
    """The control mutant of the function that starts at byte ``start``: a throw at its first statement."""
    lang = language(path)
    fn = _at_byte(_parse(path, src, lang), start)
    return _control(fn, src, lang == "python") if fn is not None else None


def module_plan(path: Path, src: bytes, shown: str) -> Plan:
    """A plan with no function: for caller-written mutants outside any function, which get no control."""
    return Plan(path=shown, symbol="<module>", language=language(path) or "", lines=(1, src.count(b"\n") + 1),
                decision_points=0, nested_functions=0, mutants=[], src=src)


def still_parses(path: Path, before: bytes, after: bytes) -> str | None:
    """None when the mutated file still parses, else why not; a file that did not parse before is not checked."""
    lang = language(path)
    if lang == "python":
        try:
            compile(after, str(path), "exec", dont_inherit=True)
        except SyntaxError as e:
            try:
                compile(before, str(path), "exec", dont_inherit=True)
            except SyntaxError:
                return None
            return f"the mutant does not compile: {e.msg} (line {e.lineno})"
        except ValueError:
            return None
        return None
    if lang is None:
        return None
    if _parse(path, after, lang).has_error and not _parse(path, before, lang).has_error:
        return "the mutant does not parse"
    return None
