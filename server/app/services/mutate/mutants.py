"""
Mutants for one function: branch operators from the markers srcly already records, and statement operators
from the function's syntax tree.

The analyzers call ``MarkerSink.add("complexity", node, note)`` at every decision point. ``NodeSink``
keeps those nodes, so a mutant can replace their exact bytes. Only markers inside the symbol count,
not those in a nested function: the rule srcly uses for CCN. The statement operators follow the same rule.

| Operator                | Mutant                                                               |
| ----------------------- | -------------------------------------------------------------------- |
| ``if``, ``while``, ``?:`` | negate: the condition becomes ``!(c)`` / ``not (c)``               |
| ``if`` with no ``else`` whose body ends in return, throw, continue or break | drop-guard: the condition becomes false |
| ``<``, ``<=``, ``>``, ``>=`` in such a condition | off-by-one: ``<`` ↔ ``<=``, ``>`` ↔ ``>=``     |
| ``&&``, ``||``, ``and``, ``or`` | swap-logic                                                   |
| a call statement        | delete-call: ``pass`` / ``;``                                        |
| ``return x``            | return-value: ``None`` / ``undefined``; ``True`` ↔ ``False``         |
| ``==``, ``!=``, ``is``, ``in`` | swap-eq: ``==`` ↔ ``!=``, ``===`` ↔ ``!==``, ``is`` ↔ ``is not``, ``in`` ↔ ``not in`` |
| ``any(``, ``all(``, ``.some(``, ``.every(`` | swap-quantifier                                 |
| ``await x``             | drop-await: ``x`` (Python: not a whole statement, which delete-call covers) |
| ``except``, ``catch``   | empty-except: the body becomes ``pass`` / ``{}``                     |
| a keyword argument      | drop-kwarg (Python)                                                  |
| an integer or boolean   | swap-constant: 0 → 1, 1 → 0, n → n + 1, ``True`` ↔ ``False``         |
| a string                | string-literal: ``"abc"`` → ``""``, ``""`` → ``"srcly"``             |
| a regex                 | regex: drop an anchor, drop one item of a class, a class to any character, ``+`` ↔ ``*``, drop ``?`` |
| the function body       | control: a throw before the first statement; the tests must kill it  |

Literal operators (swap-constant, string-literal, regex) also change a module-level constant that the function
reads by name (``_BARE_NAME = re.compile(...)``). No operator touches a log or telemetry call, a raise or throw,
an exception's message, a docstring, a type, JSX, an f-string or a template string: a survivor there is noise.
``for``, ``case``, ``with``, ``match`` and ``??`` get no branch mutant; they are counted in ``skipped``.
``ORDER`` runs the operators that survive most often first, from the TASK-0267 benchmark (docs/mutation.md).
"""

from __future__ import annotations

import re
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
EQ = {"==": "!=", "!=": "==", "===": "!==", "!==": "===", "is": "is not", "is not": "is", "in": "not in", "not in": "in"}
QUANTIFIERS = {"any": "all", "all": "any", "some": "every", "every": "some"}
# The run order: the operators that survive most often first, so `--limit N` spends its runs where survivors are.
ORDER = {
    "control": 0, "off-by-one": 1, "drop-guard": 2, "swap-logic": 3, "negate": 4,
    "delete-call": 5, "return-value": 6, "swap-eq": 7, "swap-quantifier": 8, "drop-await": 9,
    "empty-except": 10, "drop-kwarg": 11, "swap-constant": 12, "string-literal": 13, "regex": 14,
}
# Log and telemetry calls: a mutant that only changes one is noise (Google's "arid" nodes).
QUIET_RECEIVER = re.compile(r"(?:^|_)(?:log|logs|logger|logging|logfire|console|span|tracer|trace|telemetry|metric|metrics|stats|statsd|warnings)$", re.I)
LOG_METHODS = frozenset({"debug", "info", "warning", "warn", "error", "exception", "critical", "log", "trace", "fatal"})
QUIET_FUNCTIONS = frozenset({"print"})
QUIET_WORDS = frozenset({"log", "logs", "logger", "telemetry", "metric", "metrics"})
# A sentence for a person: three or more words and no SQL keyword. Emptying one changes only what someone reads.
PROSE = re.compile(r"\S+\s+\S+\s+\S+")
SQL = re.compile(r"\b(?:SELECT|FROM|WHERE|AND|OR|NOT|INSERT|UPDATE|DELETE|MERGE|JOIN|GRANT|REVOKE|SHOW|CREATE|ALTER|DROP|VALUES|SET|IN|ON|AS|LIKE|IS|NULL|ORDER|GROUP|LIMIT|USE)\b")
EXCEPTION_NAME = re.compile(r"(?:Error|Exception|Warning)$")
TIMING_NAME = re.compile(r"timeout|sleep|delay|interval|ttl|wait|backoff|seconds|secs|millis|_ms$", re.I)
REGEX_CALLS = frozenset({"compile", "match", "fullmatch", "search", "sub", "subn", "split", "findall", "finditer"})
TYPE_NODES = frozenset({
    "type", "type_annotation", "type_arguments", "type_parameters", "type_alias_declaration", "interface_declaration",
    "type_identifier", "literal_type", "generic_type", "predefined_type", "union_type", "satisfies_expression",
})
QUIET_NODES = frozenset({
    "raise_statement", "throw_statement", "assert_statement", "jsx_element", "jsx_self_closing_element",
    "jsx_fragment", "jsx_attribute", "jsx_expression", "decorator",
})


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


# --- statement and literal operators ---------------------------------------------------------------


def _callee_parts(call) -> tuple[str, str]:
    """``(receiver, name)`` of a call: ``("self._log", "info")`` for ``self._log.info(...)``, ``("", "print")``."""
    fn = call.child_by_field_name("function")
    if fn is None:
        return "", ""
    if fn.type in ("attribute", "member_expression"):
        obj = fn.child_by_field_name("object")
        prop = fn.child_by_field_name("attribute") or fn.child_by_field_name("property")
        return (_text(obj) if obj is not None else ""), (_text(prop) if prop is not None else "")
    return "", _text(fn)


def _is_quiet_call(call) -> bool:
    """A log or telemetry call: ``logger.info``, ``span.set_attribute``, ``console.log``, ``print``."""
    receiver, name = _callee_parts(call)
    words = {w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", name)}
    if words & QUIET_WORDS:
        return True  # emit_runtime_log, logEvent, record_metric
    if not receiver:
        return name in QUIET_FUNCTIONS
    parts = [p for p in re.split(r"[.\s()]+", receiver) if p]
    if parts and (QUIET_RECEIVER.search(parts[-1]) or QUIET_RECEIVER.search(parts[0])):
        return True
    return name in LOG_METHODS and "log" in receiver.lower()


def _is_exception_call(call) -> bool:
    return bool(EXCEPTION_NAME.search(_callee_parts(call)[1]))


def _string_content(node) -> tuple[int, int, str] | None:
    """The bytes between a string's quotes and its prefix (``r``, ``b``, ``f``), or None for an f-string or template."""
    if node.type == "string" and node.children and node.children[0].type == "string_start":
        if any(ch.type == "interpolation" for ch in node.children):
            return None
        a, b = node.children[0], node.children[-1]
        return a.end_byte, b.start_byte, _text(a).rstrip("'\"").lower()
    if node.type == "string" and len(node.children) >= 2:  # TypeScript: the quotes are its first and last child
        return node.children[0].end_byte, node.children[-1].start_byte, ""
    return None


def _is_docstring(node) -> bool:
    p = node.parent
    return p is not None and p.type == "expression_statement" and len(p.named_children) == 1


def _regex_mutants(pattern: str) -> list[str]:
    """Patterns one small change away: an anchor dropped, a class item dropped, a class widened, ``+`` ↔ ``*``, ``?`` dropped."""
    out: list[str] = []
    i, n = 0, len(pattern)
    while i < n:
        c = pattern[i]
        if c == "\\":
            i += 2
            continue
        if c == "[":
            j = i + 1
            negated = j < n and pattern[j] == "^"
            if negated:
                j += 1
            items: list[tuple[int, int]] = []
            if j < n and pattern[j] == "]":
                items.append((j, j + 1))
                j += 1
            while j < n and pattern[j] != "]":
                k = j + 2 if pattern[j] == "\\" else j + 1
                if k + 1 < n and pattern[k] == "-" and pattern[k + 1] != "]":
                    k = k + 3 if pattern[k + 1] == "\\" else k + 2
                items.append((j, k))
                j = k
            if j >= n:
                return out  # an unclosed class: not a pattern srcly reads
            if negated:
                out.append(pattern[: i + 1] + pattern[i + 2 :])
            else:
                if len(items) > 1:
                    out.extend(pattern[:a] + pattern[b:] for a, b in items)
                out.append(pattern[:i] + r"[\w\W]" + pattern[j + 1 :])
            i = j + 1
            continue
        if c == "(" and pattern[i + 1 : i + 2] == "?":
            i += 2
            continue
        if c in "+*" and i > 0:
            if pattern[i + 1 : i + 2] != "?":
                out.append(pattern[:i] + ("*" if c == "+" else "+") + pattern[i + 1 :])
        elif c == "?" and i > 0 and pattern[i - 1] not in "+*?}(":
            out.append(pattern[:i] + pattern[i + 1 :])
        elif c == "^" and i == 0:
            out.append(pattern[1:])
        elif c == "$" and i == n - 1:
            out.append(pattern[:-1])
        i += 1
    return [p for p in dict.fromkeys(out) if p != pattern]


def _regex_node(node) -> bool:
    """A string that is a pattern: the first argument of ``re.compile`` and its kin, or of ``new RegExp``."""
    args = node.parent
    if args is None or args.type not in ("argument_list", "arguments") or not args.named_children or args.named_children[0] != node:
        return False
    call = args.parent
    if call is None:
        return False
    if call.type == "new_expression":
        ctor = call.child_by_field_name("constructor")
        return ctor is not None and _text(ctor) == "RegExp"
    receiver, name = _callee_parts(call) if call.type in ("call", "call_expression") else ("", "")
    return receiver == "re" and name in REGEX_CALLS


def _literal_mutants(node, src: bytes, py: bool, add) -> None:
    """swap-constant, string-literal and regex for one literal node, in the function or in a constant it reads."""
    line = node.start_point.row + 1
    t = node.type
    if t in ("integer", "number"):
        text = _text(node)
        if not text.isdigit() or _timing(node):
            return
        v = int(text)
        add("swap-constant", node.start_byte, node.end_byte, "1" if v == 0 else "0" if v == 1 else str(v + 1), line)
    elif t in ("true", "false"):
        flip = {"True": "False", "False": "True", "true": "false", "false": "true"}[_text(node)]
        add("swap-constant", node.start_byte, node.end_byte, flip, line)
    elif t == "regex":
        pat = node.child_by_field_name("pattern") or next((c for c in node.children if c.type == "regex_pattern"), None)
        if pat is not None:
            for new in _regex_mutants(_text(pat)):
                add("regex", pat.start_byte, pat.end_byte, new, line)
    elif t == "string":
        if _is_docstring(node):
            return
        content = _string_content(node)
        if content is None:
            return
        a, b, prefix = content
        body = src[a:b].decode("utf-8", errors="replace")
        if _regex_node(node):
            if py and "r" not in prefix and "\\" in body:
                return  # an escaped pattern: its text is not the regex
            for new in _regex_mutants(body):
                add("regex", a, b, new, line)
            return
        if PROSE.search(body) and not SQL.search(body):
            return
        add("string-literal", a, b, "" if body else "srcly", line)


def _concatenated_mutants(node, src: bytes, py: bool, add) -> None:
    """Each piece of ``"a" "b"`` on its own, unless the whole is a sentence for a person."""
    whole = " ".join(_text(p) for p in node.named_children)
    if PROSE.search(whole) and not SQL.search(whole):
        return
    for part in node.named_children:
        _literal_mutants(part, src, py, add)


def _timing(node) -> bool:
    """A number that names a duration: ``timeout=5``, ``sleep(2)``. Off by one there is equivalent, not a lead."""
    p = node.parent
    while p is not None and p.type in ("unary_operator", "unary_expression", "parenthesized_expression", "binary_operator", "binary_expression"):
        p = p.parent
    if p is None:
        return False
    if p.type == "keyword_argument":
        name = p.child_by_field_name("name")
        return name is not None and bool(TIMING_NAME.search(_text(name)))
    if p.type in ("argument_list", "arguments") and p.parent is not None:
        return bool(TIMING_NAME.search(_callee_parts(p.parent)[1]))
    if p.type in ("assignment", "variable_declarator", "pair"):
        left = p.child_by_field_name("left") or p.child_by_field_name("name") or p.child_by_field_name("key")
        return left is not None and bool(TIMING_NAME.search(_text(left)))
    return False


def _statement_mutants(fn, src: bytes, py: bool, conditions: set[tuple[int, int]], add) -> set[int]:
    """
    The statement and literal operators on ``fn``'s own code (not a nested function's). ``conditions`` are the byte
    ranges negate already covers, so a comparison that is a whole condition gets no swap-eq. Returns the first bytes
    of the ``except`` and ``catch`` clauses that got an empty-except mutant.
    """
    emptied: set[int] = set()
    body = fn.child_by_field_name("body")
    if body is None:
        return emptied
    stack = [(body, False)]
    while stack:
        node, quiet = stack.pop()
        t = node.type
        if t in FN or t in CONTAINERS or t in TYPE_NODES or t in ("template_string", "comment"):
            continue
        line = node.start_point.row + 1
        if t in QUIET_NODES:
            quiet = True
        elif t in ("call", "call_expression"):
            if _is_quiet_call(node):
                continue  # nothing in a log call is a lead
            if _is_exception_call(node):
                quiet = True
            f = node.child_by_field_name("function")
            tok = None
            if py and f is not None and f.type == "identifier" and _text(f) in ("any", "all"):
                tok = f  # the builtins, not a method named any
            elif not py and f is not None and f.type == "member_expression":
                prop = f.child_by_field_name("property")
                tok = prop if prop is not None and _text(prop) in ("some", "every") else None
            if tok is not None and not quiet:
                add("swap-quantifier", tok.start_byte, tok.end_byte, QUANTIFIERS[_text(tok)], line)
        elif t in ("assignment", "augmented_assignment", "assignment_expression", "augmented_assignment_expression"):
            left = node.child_by_field_name("left")
            obj = left.child_by_field_name("object") or left.child_by_field_name("value") if left is not None else None
            if obj is not None and QUIET_RECEIVER.search(re.split(r"[.\s()]+", _text(obj).strip("()"))[-1] or ""):
                continue  # span.outcome = ...: telemetry
        elif t == "expression_statement" and not quiet:
            inner = node.named_children[0] if len(node.named_children) == 1 else None
            call = inner
            if inner is not None and inner.type in ("await", "await_expression") and inner.named_children:
                call = inner.named_children[-1]
            if call is not None and call.type in ("call", "call_expression") and not _is_quiet_call(call):
                add("delete-call", node.start_byte, node.end_byte, "pass" if py else ";", line)
            if py and inner is not None and inner.type == "await":
                # Calling a coroutine function without awaiting it runs nothing: delete-call covers it.
                stack.extend((c, quiet) for c in inner.named_children)
                continue
        elif t == "return_statement" and not quiet:
            value = node.named_children[0] if node.named_children else None
            if value is not None and value.type not in ("none", "null", "undefined") and _text(value) != "undefined":
                flip = {"True": "False", "False": "True", "true": "false", "false": "true"}.get(_text(value))
                add("return-value", value.start_byte, value.end_byte, flip or ("None" if py else "undefined"), line)
                if flip:
                    continue
        elif t in ("await", "await_expression") and not quiet and node.named_children:
            inner = node.named_children[-1]
            add("drop-await", node.start_byte, node.end_byte, _text(inner), line)
        elif t in ("except_clause", "catch_clause"):
            block = next((c for c in node.children if c.type == "block"), None) if py else node.child_by_field_name("body")
            stmts = [s for s in (block.named_children if block is not None else []) if s.type != "comment"]
            idle = all(
                s.type == "pass_statement" or (s.type == "expression_statement" and s.named_children
                                               and (s.named_children[0].type == "ellipsis"
                                                    or (s.named_children[0].type in ("call", "call_expression")
                                                        and _is_quiet_call(s.named_children[0]))))
                for s in stmts
            )
            if stmts and not idle:
                add("empty-except", block.start_byte, block.end_byte, "pass" if py else "{}", line)
                emptied.add(node.start_byte)
        elif t in ("comparison_operator", "binary_expression") and not quiet:
            if (node.start_byte, node.end_byte) not in conditions:
                for ch in node.children:
                    if not ch.is_named and ch.type in EQ and (py or ch.type not in ("in", "is", "is not", "not in")):
                        add("swap-eq", ch.start_byte, ch.end_byte, EQ[ch.type], ch.start_point.row + 1)
        elif t == "keyword_argument" and py and not quiet:
            args = node.parent
            if args is not None and args.type == "argument_list" and args.parent is not None and not _is_quiet_call(args.parent):
                kids = args.children
                i = next(k for k, c in enumerate(kids) if _same(c, node))
                if i + 1 < len(kids) and kids[i + 1].type == ",":
                    a, b = node.start_byte, (kids[i + 2].start_byte if i + 2 < len(kids) and kids[i + 2].type != ")" else kids[i + 1].end_byte)
                elif i > 0 and kids[i - 1].type == ",":
                    a, b = kids[i - 1].start_byte, node.end_byte
                else:
                    a, b = node.start_byte, node.end_byte
                add("drop-kwarg", a, b, "", line)
        elif t in ("integer", "number", "true", "false", "string", "regex") and not quiet:
            _literal_mutants(node, src, py, add)
            continue
        elif t == "concatenated_string" and not quiet:
            _concatenated_mutants(node, src, py, add)
            continue
        stack.extend((c, quiet) for c in reversed(node.children))
    return emptied


def _constants_read(fn, root, py: bool) -> list:
    """The literal values of module-level constants ``fn`` reads by name: ``X = "..."``, ``X = re.compile(r"...")``."""
    names: set[str] = set()
    stack = [fn]
    while stack:
        n = stack.pop()
        if n.type == "identifier":
            names.add(_text(n))
        stack.extend(n.children)
    out = []
    for top in root.named_children:
        stmt = top.named_children[0] if top.type == "export_statement" and top.named_children else top
        pairs = []
        if py and stmt.type == "expression_statement" and stmt.named_children and stmt.named_children[0].type == "assignment":
            a = stmt.named_children[0]
            pairs.append((a.child_by_field_name("left"), a.child_by_field_name("right")))
        elif not py and stmt.type == "lexical_declaration":
            for d in stmt.named_children:
                if d.type == "variable_declarator":
                    pairs.append((d.child_by_field_name("name"), d.child_by_field_name("value")))
        for left, value in pairs:
            if left is None or value is None or left.type != "identifier" or _text(left) not in names:
                continue
            while value.type == "parenthesized_expression" and value.named_children:
                value = value.named_children[0]
            if value.type in ("call", "new_expression"):
                args = value.child_by_field_name("arguments")
                first = args.named_children[0] if args is not None and args.named_children else None
                if first is not None and first.type == "string" and _regex_node(first):
                    out.append(first)
            elif value.type in ("string", "concatenated_string", "integer", "number", "true", "false", "regex"):
                out.append(value)
    return out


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
    root = _parse(path, src, lang)
    fn = _at_byte(root, start) if start is not None else find_function(root, symbol, shown)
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

    conditions = {(c.start_byte, c.end_byte) for _, n in own if n.type in CONDITIONS and (c := _condition(n)) is not None}
    emptied = _statement_mutants(fn, src, py, conditions, add)
    for value in _constants_read(fn, root, py):
        if value.type == "concatenated_string":
            _concatenated_mutants(value, src, py, add)
        else:
            _literal_mutants(value, src, py, add)

    for note, node in own:
        line = node.start_point.row + 1
        if node.type in ("except_clause", "catch_clause") and node.start_byte in emptied:
            continue  # it has its empty-except mutant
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
