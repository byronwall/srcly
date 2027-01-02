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
``rules`` adds more operators for Python, such as one wrong entry of a table; they run last.
``ORDER`` runs first the operators whose survivors were most often real gaps on the replay benchmark (docs/mutation.md).
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field, replace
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
# The run order: the operators whose survivors were most often real gaps first, so `--limit N` spends its runs where
# the gaps are (real survivors per mutant on the replay benchmark, docs/mutation.md). off-by-one had no mutant there
# and sits by swap-constant, its literal twin; swap-quantifier had two and sits by swap-eq.
ORDER = {
    "control": 0, "regex": 1, "drop-guard": 2, "return-value": 3, "drop-kwarg": 4, "string-literal": 5,
    "empty-except": 6, "delete-call": 7, "swap-constant": 8, "off-by-one": 9, "swap-logic": 10, "swap-eq": 11,
    "swap-quantifier": 12, "negate": 13, "drop-await": 14,
    "table-part": 16, "swap-entry": 17, "swap-chars": 18, "drop-clause": 23, "drop-raise": 26, "drop-operand": 27,
    "none-arg": 32,
}
# Log and telemetry calls: a mutant that only changes one is noise (Google's "arid" nodes).
QUIET_RECEIVER = re.compile(r"(?:^|_)(?:log|logger|logging|logfire|console|span|tracer|telemetry|statsd|warnings|stderr|stdout)$", re.I)
METRIC_RECEIVER = re.compile(r"(?:^|_)(?:metric|metrics|stats|trace)$", re.I)  # telemetry only with a telemetry method
METRIC_METHODS = frozenset({
    "incr", "increment", "decr", "decrement", "inc", "dec", "gauge", "timing", "histogram", "distribution", "observe",
    "set_attribute", "set_attributes", "add_event", "record_exception", "set_status",
})
LOG_METHODS = frozenset({"debug", "info", "warning", "warn", "error", "exception", "critical", "log", "trace", "fatal"})
QUIET_FUNCTIONS = frozenset({"print"})
LOG_WORDS = frozenset({"log", "logger", "telemetry", "metric", "metrics"})
LOG_VERBS = frozenset({"emit", "record", "write", "send", "add", "push", "event", "events", "runtime", "info", "warn",
                       "warning", "error", "debug", "trace"})
MATH_RECEIVERS = frozenset({"math", "cmath", "np", "numpy", "jnp", "torch", "tf", "Math"})
# A sentence for a person: three or more words, a capital or punctuation, and no SQL. Emptying one changes only what
# someone reads.
PROSE_WORDS = re.compile(r"\S+\s+\S+\s+\S+")
PROSE_SIGNAL = re.compile(r"^[A-Z][a-z]|[.!?:,]\s|[.!?]$|\u2014")
SQL = re.compile(r"\b(?:SELECT|FROM|WHERE|INSERT|UPDATE|DELETE|MERGE|JOIN|GRANT|REVOKE|SHOW|CREATE|ALTER|DROP|VALUES)\b"
                 r"|(?i:\bselect\b.*\bfrom\b|\binsert\s+into\b|\bupdate\b.*\bset\b|\bdelete\s+from\b)")
EXCEPTION_NAME = re.compile(r"^(?:[A-Z]\w*)?(?:Error|Exception|Warning)$")
TIMING_WORDS = frozenset({"timeout", "timeouts", "sleep", "delay", "interval", "ttl", "wait", "backoff", "seconds", "secs",
                          "sec", "ms", "millis", "milliseconds"})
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
    body: tuple[int, int] | None = None  # a drop-guard's body lines: only a test that runs them can tell it apart
    # Low-signal tags (`tags`): what a survivor here most likely is when it is not a gap, and why; they rank a
    # survivor below the leads and never drop the mutant.
    tags: tuple[str, ...] = ()
    tag_why: str = ""
    guard: bool = False  # in the condition of a guard that returns, raises, continues or breaks
    stmt: tuple[int, ...] = ()  # its statement's own lines (`Units`): in scope when the change touches one of them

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


@functools.lru_cache(maxsize=1)
def _planned(path: Path, src: bytes, lang: str):
    """The tree and the markers that ``plan`` reads, once per file: a whole-file run plans every function of it."""
    return _parse(path, src, lang), _analyze(path, src, lang)


def _outside(root):
    """A Python file's branching statements outside any function, but ``if __name__ ...`` and ``if TYPE_CHECKING``."""
    stack = [root]
    while stack:
        n = stack.pop()
        if n.type in ("if_statement", "while_statement", "for_statement"):
            test = n.child_by_field_name("condition")
            if test is None or not re.match(r"__name__\b|(typing\.)?TYPE_CHECKING$", _text(test)):
                yield n
        if n.type not in FN:
            stack.extend(n.children)


def functions(path: Path, src: bytes) -> tuple[list[tuple[str, int]], list[tuple[str, int, str]]]:
    """
    Every named function of ``src`` as ``enclosing`` gives it (``Outer.name@line`` and its first byte), and the code with
    decision points that belongs to none: ``(@line, decision points, no-name | module-level)``.
    """
    root, markers = _planned(path, src, language(path))
    named, stack = [], [root]
    while stack:
        n = stack.pop()
        if n.type in FN and n.type != "lambda" and _qual(n)[-1] != "<anonymous>":
            named.append((f"{'.'.join(_qual(n))}@{n.start_point.row + 1}", n.start_byte))
        stack.extend(n.children)
    rest: dict[tuple[int, str], int] = {}
    if path.suffix == ".py":
        # The Python analyzer counts branches in functions only.
        for n in _outside(root):
            rest[n.start_point.row + 1, "module-level"] = 1
    for _, node in markers:
        owner = _owner(node)
        if owner is None:
            key = (node.start_point.row + 1, "module-level")
        elif owner.type == "lambda" or _qual(owner)[-1] == "<anonymous>":
            key = (owner.start_point.row + 1, "no-name")
        else:
            continue
        rest[key] = rest.get(key, 0) + 1
    return sorted(named, key=lambda f: f[1]), [(f"@{line}", n, why) for (line, why), n in sorted(rest.items())]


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


def _unwrap(node):
    while node is not None and node.type == "parenthesized_expression" and len(node.named_children) == 1:
        node = node.named_children[0]
    return node


def _condition(node):
    if node.type == "conditional_expression":
        # `a if c else b`: the grammar names no field.
        named = node.named_children
        return named[1] if len(named) == 3 else None
    return _unwrap(node.child_by_field_name("condition"))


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


PY_CONTROL = 'raise RuntimeError("srcly mutate control")'
# The same throw, only while pytest runs a test: an expression, so that it fits wherever the statement does.
IN_A_TEST = f'"PYTEST_CURRENT_TEST" in __import__("os").environ and exec({PY_CONTROL!r})'


def control_in_tests(data: bytes) -> bytes:
    """A Python file that holds a control, with that control throwing only while a test runs, not while a module loads."""
    return data.replace(PY_CONTROL.encode(), IN_A_TEST.encode(), 1)


def _control(fn, src: bytes, py: bool):
    """A throw before the function's first statement (after a docstring); for an expression body, in its place."""
    body = fn.child_by_field_name("body")
    if body is None:
        return None
    stmt = PY_CONTROL if py else 'throw new Error("srcly mutate control");'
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


def _words(name: str) -> set[str]:
    """``emit_runtime_log`` → ``{"emit", "runtime", "log"}``; ``logEvent`` → ``{"log", "event"}``."""
    return {w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", name)}


def _is_quiet_call(call) -> bool:
    """A log or telemetry call: ``logger.info``, ``span.set_attribute``, ``console.log``, ``print``, ``emit_runtime_log``."""
    receiver, name = _callee_parts(call)
    parts = [p for p in re.split(r"[.\s()\[\]]+", receiver) if p]
    if parts and parts[0] in MATH_RECEIVERS:
        return False  # math.log
    words = _words(name)
    if words & LOG_WORDS and words & LOG_VERBS:
        return True  # emit_runtime_log, logEvent, record_metric; not log_in or compute_metric
    if not parts:
        return name in QUIET_FUNCTIONS
    if QUIET_RECEIVER.search(parts[-1]) or QUIET_RECEIVER.search(parts[0]):
        return True
    if METRIC_RECEIVER.search(parts[-1]) and name in METRIC_METHODS:
        return True
    return name in LOG_METHODS and any(_words(p) & {"log", "logger", "logging"} for p in parts)


def _is_exception_call(call) -> bool:
    if call.type == "new_expression":
        ctor = call.child_by_field_name("constructor")
        return ctor is not None and bool(EXCEPTION_NAME.search(_text(ctor).split(".")[-1]))
    return bool(EXCEPTION_NAME.search(_callee_parts(call)[1]))


def _is_prose(text: str) -> bool:
    return bool(PROSE_WORDS.search(text) and PROSE_SIGNAL.search(text) and not SQL.search(text))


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


def _escape_len(p: str, i: int) -> int:
    """The length of the escape at ``p[i]`` (a backslash): ``\\d`` 2, ``\\x1f`` 4, ``\\u{1F600}`` and ``\\p{L}`` whole."""
    c = p[i + 1 : i + 2]
    if c in ("x", "X"):
        return 4
    if c in ("u", "p", "P", "N") and p[i + 2 : i + 3] == "{":
        close = p.find("}", i)
        return close - i + 1 if close > 0 else 2
    if c == "u":
        return 6
    if c == "U":
        return 10
    if c == "c":
        return 3
    if c.isdigit():
        j = i + 1
        while j < len(p) and j < i + 4 and p[j] in "01234567":
            j += 1
        return max(j - i, 2)
    return 2


def _regex_mutants(pattern: str, py: bool = True, doubled: bool = False) -> list[str]:
    """
    Patterns one small change away: an anchor dropped, a class item dropped, a class widened, ``+`` ↔ ``*``, ``?``
    dropped. ``doubled``: the pattern sits in a plain string, so the widened class is written ``[\\\\w\\\\W]``. Each candidate
    must compile when the original does (Python's ``re``, also for a JavaScript pattern it can read).
    """
    out: list[str] = []
    anything = r"[\\w\\W]" if doubled else r"[\w\W]"
    i, n = 0, len(pattern)
    while i < n:
        c = pattern[i]
        if c == "\\":
            i += _escape_len(pattern, i)
            continue
        if c == "[":
            j = i + 1
            negated = j < n and pattern[j] == "^"
            if negated:
                j += 1
            items: list[tuple[int, int]] = []
            if py and j < n and pattern[j] == "]":
                items.append((j, j + 1))  # Python: a leading ] is a member; JavaScript's [^] is any character
                j += 1
            while j < n and pattern[j] != "]":
                k = j + _escape_len(pattern, j) if pattern[j] == "\\" else j + 1
                if k + 1 < n and pattern[k] == "-" and pattern[k + 1] != "]":
                    k = k + 1 + (_escape_len(pattern, k + 1) if pattern[k + 1] == "\\" else 1)
                items.append((j, k))
                j = k
            if j >= n:
                return []  # an unclosed class: not a pattern srcly reads
            if negated:
                if items:
                    out.append(pattern[: i + 1] + pattern[i + 2 :])
            else:
                if len(items) > 1:
                    out.extend(pattern[:a] + pattern[b:] for a, b in items)
                if items:
                    out.append(pattern[:i] + anything + pattern[j + 1 :])
            i = j + 1
            continue
        if c == "(" and pattern[i + 1 : i + 2] == "?":
            i += 2
            continue
        prev = pattern[i - 1] if i > 0 else ""
        if c in "+*" and i > 0 and prev not in "+*?}(|":
            if pattern[i + 1 : i + 2] not in ("?", "+"):
                out.append(pattern[:i] + ("*" if c == "+" else "+") + pattern[i + 1 :])
        elif c == "?" and i > 0 and prev not in "+*?}(|":
            out.append(pattern[:i] + pattern[i + 1 :])
        elif c == "^" and i == 0:
            out.append(pattern[1:])
        elif c == "$" and i == n - 1:
            out.append(pattern[:-1])
        i += 1
    out = [p for p in dict.fromkeys(out) if p != pattern]
    runtime = (lambda t: t.replace("\\\\", "\\")) if doubled else (lambda t: t)
    if _compiles(runtime(pattern)):
        out = [p for p in out if _compiles(runtime(p))]
    return out


def _compiles(pattern: str) -> bool:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        try:
            re.compile(pattern)
        except (re.error, Warning, ValueError, OverflowError, RecursionError):
            return False
    return True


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


def _literal_mutants(node, src: bytes, py: bool, add, cmp: frozenset = frozenset()) -> None:
    """
    swap-constant, string-literal and regex for one literal node, in the function or in a constant it reads. ``cmp``
    holds the comparisons that get off-by-one: there ``x < 5`` → ``x < 6`` is ``x <= 5`` again.
    """
    line = node.start_point.row + 1
    t = node.type
    if t in ("integer", "number"):
        text = _text(node)
        if not text.isdigit() or _timing(node):
            return
        v = int(text)
        new = "1" if v == 0 else "0" if v == 1 else str(v + 1)
        prev, parent = node.prev_sibling, node.parent
        if (new == str(v + 1) and prev is not None and prev.type in ("<", ">=") and parent is not None
                and (parent.start_byte, parent.end_byte) in cmp):
            return
        add("swap-constant", node.start_byte, node.end_byte, new, line)
    elif t in ("true", "false"):
        flip = {"True": "False", "False": "True", "true": "false", "false": "true"}[_text(node)]
        add("swap-constant", node.start_byte, node.end_byte, flip, line)
    elif t == "regex":
        pat = node.child_by_field_name("pattern") or next((c for c in node.children if c.type == "regex_pattern"), None)
        if pat is not None:
            for new in _regex_mutants(_text(pat), py=False):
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
            raw = py and "r" in prefix
            if not raw and "\\" in body:
                return  # an escaped pattern: its text is not the regex
            for new in _regex_mutants(body, py=py, doubled=not raw):
                add("regex", a, b, new, line)
            return
        if _is_prose(body):
            return
        add("string-literal", a, b, "" if body else "srcly", line)


def _concatenated_mutants(node, src: bytes, py: bool, add) -> None:
    """Each piece of ``"a" "b"`` on its own, unless the whole is a sentence for a person."""
    whole = " ".join(_text(p).strip("'\"") for p in node.named_children)
    if _is_prose(whole):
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
        return name is not None and bool(_words(_text(name)) & TIMING_WORDS)
    if p.type in ("argument_list", "arguments") and p.parent is not None:
        return bool(_words(_callee_parts(p.parent)[1]) & TIMING_WORDS)
    if p.type in ("assignment", "variable_declarator", "pair"):
        left = p.child_by_field_name("left") or p.child_by_field_name("name") or p.child_by_field_name("key")
        return left is not None and bool(_words(_text(left).split(".")[-1]) & TIMING_WORDS)
    return False


def _quiet_receiver_field(left) -> bool:
    """``span.outcome = ...``, ``self._logger.level = ...``: an assignment to a telemetry object's field."""
    obj = (left.child_by_field_name("object") or left.child_by_field_name("value")) if left is not None else None
    if obj is None:
        return False
    parts = [p for p in re.split(r"[.\s()\[\]]+", _text(obj)) if p]
    return bool(parts) and bool(QUIET_RECEIVER.search(parts[-1]))


def _is_call_statement(stmt) -> bool:
    """``f(x)`` or ``await f(x)`` as a whole statement, not a log call."""
    if stmt.type != "expression_statement" or len(stmt.named_children) != 1:
        return False
    call = stmt.named_children[0]
    if call.type in ("await", "await_expression") and call.named_children:
        call = call.named_children[-1]
    return call.type in ("call", "call_expression") and not _is_quiet_call(call)


def _statement_mutants(fn, src: bytes, py: bool, conditions: set[tuple[int, int]], add,
                       cmp: frozenset = frozenset()) -> set[int]:
    """
    The statement and literal operators on ``fn``'s own code (not a nested function's). ``conditions`` are the byte
    ranges negate already covers, so a comparison that is a whole condition gets no swap-eq; ``cmp`` are the
    comparisons off-by-one covers. Returns the first bytes of the ``except`` and ``catch`` clauses that got an
    empty-except mutant, or whose one call delete-call already removes.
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
        elif t == "new_expression" and _is_exception_call(node):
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
            if _quiet_receiver_field(node.child_by_field_name("left")):
                continue  # span.outcome = ...: telemetry
        elif t == "expression_statement" and not quiet:
            inner = node.named_children[0] if len(node.named_children) == 1 else None
            if _is_call_statement(node):
                add("delete-call", node.start_byte, node.end_byte, "pass" if py else ";", line)
            if py and inner is not None and inner.type == "await":
                # Calling a coroutine function without awaiting it runs nothing: delete-call covers it.
                stack.extend((c, quiet) for c in inner.named_children)
                continue
        elif t == "return_statement" and not quiet:
            value = node.named_children[0] if node.named_children else None
            bare = _unwrap(value)
            if value is not None and bare.type not in ("none", "null", "undefined") and _text(bare) != "undefined":
                flip = {"True": "False", "False": "True", "true": "false", "false": "true"}.get(_text(bare))
                add("return-value", value.start_byte, value.end_byte, flip or ("None" if py else "undefined"), line)
                if flip:
                    continue
        elif t in ("await", "await_expression") and not quiet and node.named_children:
            inner = node.named_children[-1]
            if inner.type in ("call", "call_expression") and _is_quiet_call(inner):
                continue  # await logger.ainfo(...)
            if py or _text(inner)[:1] not in "([`":
                # TypeScript: `await (f)()` → `(f)()` could join the line above when it has no semicolon.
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
            if len(stmts) == 1 and _is_call_statement(stmts[0]):
                emptied.add(node.start_byte)  # emptying it is deleting its one call: delete-call has it
            elif stmts and not idle:
                add("empty-except", block.start_byte, block.end_byte, "pass" if py else "{}", line)
                emptied.add(node.start_byte)
        elif t in ("comparison_operator", "binary_expression") and not quiet:
            if (node.start_byte, node.end_byte) not in conditions:
                for ch in node.children:
                    if not ch.is_named and ch.type in EQ and (py or ch.type not in ("in", "is", "is not", "not in")):
                        add("swap-eq", ch.start_byte, ch.end_byte, EQ[ch.type], ch.start_point.row + 1)
        elif t == "keyword_argument" and py and not quiet:
            args = node.parent
            name = node.child_by_field_name("name")
            timing = name is not None and bool(_words(_text(name)) & TIMING_WORDS)
            if (args is not None and args.type == "argument_list" and args.parent is not None and not timing
                    and not _is_quiet_call(args.parent)):
                kids = [c for c in args.children if c.type != "comment"]  # a comma's neighbour, past comments
                i = next(k for k, c in enumerate(kids) if _same(c, node))
                if i + 1 < len(kids) and kids[i + 1].type == ",":
                    a, b = node.start_byte, (kids[i + 2].start_byte if i + 2 < len(kids) and kids[i + 2].type != ")" else kids[i + 1].end_byte)
                elif i > 0 and kids[i - 1].type == ",":
                    a, b = kids[i - 1].start_byte, node.end_byte
                else:
                    a, b = node.start_byte, node.end_byte
                add("drop-kwarg", a, b, "", line)
        elif t in ("integer", "number", "true", "false", "string", "regex") and not quiet:
            _literal_mutants(node, src, py, add, cmp)
            continue
        elif t == "concatenated_string" and not quiet:
            _concatenated_mutants(node, src, py, add)
            continue
        stack.extend((c, quiet) for c in reversed(node.children))
    return emptied


def _free_reads(fn) -> set[str]:
    """
    Names ``fn`` reads that it does not bind: not a parameter, not assigned in it, not an attribute (``x.LIMIT``), and
    not only in a log call, a raise or an exception's message.
    """
    reads: set[str] = set()
    bound: set[str] = set()
    params = fn.child_by_field_name("parameters")
    stack = [params] if params is not None else []
    while stack:
        n = stack.pop()
        if n.type == "identifier":
            bound.add(_text(n))
        stack.extend(n.children)
    body = fn.child_by_field_name("body")
    stack = [body] if body is not None else []
    while stack:
        n = stack.pop()
        t = n.type
        if t in QUIET_NODES or (t in ("call", "call_expression") and (_is_quiet_call(n) or _is_exception_call(n))) \
                or (t == "new_expression" and _is_exception_call(n)):
            continue
        if t in ("assignment", "augmented_assignment", "for_statement", "for_in_clause", "variable_declarator", "as_pattern_target"):
            target = n.child_by_field_name("left") or n.child_by_field_name("name")
            if target is None and t == "as_pattern_target":
                target = n
            if target is not None:
                bound.update(_text(i) for i in ([target] if target.type == "identifier" else target.named_children)
                             if i.type == "identifier")
        if t == "identifier":
            parent = n.parent
            if not (parent is not None and parent.type == "attribute" and _same(parent.child_by_field_name("attribute"), n)):
                reads.add(_text(n))
        stack.extend(n.children)
    return reads - bound


def _constants_read(fn, root, py: bool) -> list:
    """The literal values of module-level constants ``fn`` reads by name: ``X = "..."``, ``X = re.compile(r"...")``."""
    names = _free_reads(fn)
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
            value = _unwrap(value)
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
    root, markers = _planned(path, src, lang)
    fn = _at_byte(root, start) if start is not None else find_function(root, symbol, shown)
    if fn is None:
        raise SymbolError(f"{shown}: no function starts at byte {start}")
    in_fn = [(note, n) for note, n in markers if fn.start_byte <= n.start_byte < fn.end_byte]
    own = [(note, n) for note, n in in_fn if _same(_owner(n), fn)]
    nested = {(o.start_byte, o.end_byte) for _, n in in_fn if not _same(o := _owner(n), fn) and o is not None}

    out: list[Mutant] = []
    seen: set[tuple[int, int, str]] = set()
    skipped: dict[str, int] = {}

    def add(kind: str, start: int, end: int, new: str, line: int, body: tuple[int, int] | None = None) -> None:
        if (start, end, new) in seen:
            return
        seen.add((start, end, new))
        out.append(Mutant(kind, line, start, end, src[start:end].decode("utf-8", errors="replace"), new, body))

    conds = [c for _, n in own if n.type in CONDITIONS and (c := _condition(n)) is not None]
    conditions = {(c.start_byte, c.end_byte) for c in conds}
    cmp = frozenset((op.parent.start_byte, op.parent.end_byte) for c in conds for op in _comparisons(c))
    emptied = _statement_mutants(fn, src, py, conditions, add, cmp)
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
                add("drop-guard", cond.start_byte, cond.end_byte, "False" if py else "false", line, _guard_body(node))
            for op in _comparisons(cond):
                add("off-by-one", op.start_byte, op.end_byte, CMP[op.type], op.start_point.row + 1)
        else:
            skipped[note] = skipped.get(note, 0) + 1

    if py:
        from app.services.mutate import rules  # it reads this module's helpers

        rules.add_rules(fn, root, path, add)
    out.sort(key=lambda m: (ORDER[m.kind], m.start, m.new))
    defs = _defs(root, py)
    units = Units(root, src)
    out = [replace(_tagged(m, root, py, defs), stmt=units.lines(m.start, m.end, clause=_empties_handler(m, root))) for m in out]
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


# What a mutant belongs to: a statement, or the part of one that a reader takes as a line of its own (an `elif`, an
# expression-bodied arrow in a table of handlers, a `{...}` in JSX). Blocks are units so that a brace is not the header's.
UNIT_ENDS = ("_statement", "_declaration", "_definition")
HANDLERS = frozenset({"except_clause", "except_group_clause", "catch_clause"})
CLAUSES = HANDLERS | {"elif_clause", "else_clause", "finally_clause", "case_clause", "switch_case", "switch_default"}
BLOCKS = frozenset({"block", "statement_block", "class_body", "switch_body"})
UNIT_NODES = FN | CLAUSES | BLOCKS | {"jsx_element", "jsx_self_closing_element", "jsx_fragment", "jsx_expression"}


class Units:
    """
    Each statement's own lines: those that hold a token of the statement and not of a statement inside it. So an `if`
    owns its condition's lines, however many, and none of its body's.
    """

    def __init__(self, root, src: bytes) -> None:
        self.root, self.src = root, src  # not root.text, which starts after the file's leading blank lines
        self.rows: dict[int, set[int]] = {}
        self.units: list = []
        stack = [(root, root.id)]
        while stack:
            n, unit = stack.pop()
            if self.is_unit(n):
                unit = n.id
                self.units.append(n)
            if n.children:
                stack.extend((c, unit) for c in n.children)
            elif n.type != "comment":
                self.rows.setdefault(unit, set()).update(range(n.start_point.row + 1, n.end_point.row + 2))

    @staticmethod
    def is_unit(n) -> bool:
        return n.is_named and (n.type in UNIT_NODES or n.type.endswith(UNIT_ENDS))

    def lines(self, start: int, end: int, clause: bool = False) -> tuple[int, ...]:
        """
        The own lines of the statement around bytes ``start`` to ``end``, and those bytes' lines. ``clause``: the bytes
        are the body of an ``except`` or ``catch``, and the edit is to the clause, so its header's lines are its own too.
        """
        n = self.root.descendant_for_byte_range(start, max(start, end - 1))
        first = self.src.count(b"\n", 0, start) + 1
        text = range(first, first + self.src.count(b"\n", start, end) + 1)
        while n is not None and not (n.type in HANDLERS if clause else self.is_unit(n)):
            n = n.parent
        return tuple(sorted({*(self.rows.get(n.id, ()) if n is not None else ()), *text}))

    def outlived(self, gone: set[int]) -> set[int]:
        """
        The lines left of each statement that loses some of its own lines when the lines ``gone`` are deleted. A clause
        that goes whole (an `else`) is a loss to the statement it belongs to; a statement that goes whole is no other's.
        """
        left: set[int] = set()
        for n in self.units:
            if n.type in BLOCKS or gone.isdisjoint(self.rows.get(n.id, ())):
                continue
            while n is not None and n.type in CLAUSES and self.rows.get(n.id, set()) <= gone:
                n = n.parent
                while n is not None and (n.type in BLOCKS or not self.is_unit(n)):
                    n = n.parent
            if n is not None:
                left |= self.rows.get(n.id, set()) - gone
        return left


def outlived(path: Path, src: bytes, gone: set[int]) -> set[int]:
    """``Units.outlived`` for a file; none for a language srcly does not mutate."""
    lang = language(path)
    return Units(_parse(path, src, lang), src).outlived(gone) if lang and gone else set()


def _empties_handler(m: Mutant, root) -> bool:
    """Whether the mutant leaves an ``except`` or ``catch`` with nothing to do: its body, or the one call in it, goes."""
    if m.kind != "delete-call":
        return m.kind == "empty-except"
    n = root.descendant_for_byte_range(m.start, max(m.start, m.end - 1))
    while n is not None and n.type not in BLOCKS:
        n = n.parent
    return (n is not None and n.parent is not None and n.parent.type in HANDLERS
            and sum(c.type != "comment" for c in n.named_children) == 1)


def statement_lines(path: Path, src: bytes, spans: list[tuple[int, int]]) -> list[tuple[int, ...]]:
    """The own lines of the statement around each byte span: a caller-written mutant's, as ``Mutant.stmt`` is."""
    lang = language(path)
    units = Units(_parse(path, src, lang), src) if lang and spans else None
    return [units.lines(a, b) if units else () for a, b in spans]


# --- low-signal tags ----------------------------------------------------------------------------------------------
# A survivor here is most often noise on the replay benchmark: its only effect is on telemetry or on what a person
# reads, or it moves an exact limit. The tag ranks it below the leads; the mutant still runs, because some suites
# assert exactly these (in one benchmark case, 4 of the 5 span-only mutants were killed).

SPAN_WORDS = frozenset({"span", "spans", "trace", "tracer", "telemetry", "metric", "metrics"})
LEVEL_KWARG = re.compile(r"^(?:log_?)?level$|^severity$", re.I)
LEVEL_VALUE = re.compile(r"\bLogLevel\.|\blogging\.(?:DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL)\b")
MESSAGE_KWARG = re.compile(r"(?:^|_)(?:hint|message|msg|description|help|notes?)$", re.I)  # not detail or reason: often a contract
# A placeholder that stands in for hidden text ("[redacted SQL]"), not a sentinel the code compares ("[DONE]", "<pad>").
PLACEHOLDER = re.compile(r"\[(?:[A-Za-z ]*\s)?(?:redacted|omitted|truncated|elided|hidden)(?:\s[A-Za-z ]*)?\]"
                         r"|<(?:redacted|omitted|truncated|elided|hidden)>", re.I)
SPAN_CALLS = frozenset({"start_span", "start_as_current_span", "start_active_span"})
CYCLE_SETS = frozenset({"seen", "visited"})
THRESHOLD = 10  # the end of `text[:500]` from here up is a display cap: n → n + 1 moves it, not a case
SUB_ONLY = frozenset({"sub", "subn"})


def _defs(root, py: bool) -> dict[str, list]:
    """Every Python function in the file by name, for reading what a same-file callee does with a keyword argument."""
    out: dict[str, list] = {}
    if not py:
        return out
    stack = [root]
    while stack:
        n = stack.pop()
        if n.type == "function_definition":
            name = n.child_by_field_name("name")
            if name is not None:
                out.setdefault(_text(name), []).append(n)
        stack.extend(n.children)
    return out


def _covers(node, start: int, end: int) -> bool:
    return node is not None and node.start_byte <= start and end <= node.end_byte


def _quiet_statement(stmt) -> bool:
    """A statement that only logs or records telemetry: a log call, ``span.x = ...``, ``pass``."""
    t = stmt.type
    if t in ("comment", "pass_statement", "empty_statement"):
        return True
    if t == "expression_statement" and len(stmt.named_children) == 1:
        inner = stmt.named_children[0]
        if inner.type in ("await", "await_expression") and inner.named_children:
            inner = inner.named_children[-1]
        if inner.type in ("call", "call_expression"):
            return _telemetry_call(inner)
        if inner.type in ("assignment", "augmented_assignment", "assignment_expression", "augmented_assignment_expression"):
            return _quiet_receiver_field(inner.child_by_field_name("left"))
    return False


def _telemetry_call(call) -> bool:
    """A log or telemetry call, not output: ``print`` and ``sys.stdout.write`` are what a CLI prints, often its
    contract."""
    receiver, name = _callee_parts(call)
    if not receiver and name in QUIET_FUNCTIONS:
        return False
    if re.search(r"(?:^|\.)(?:stdout|console)$", receiver) and name not in LOG_METHODS:
        return False
    return _is_quiet_call(call)


def _span_call(call) -> bool:
    """A call that opens a trace span: ``with Span(name=...)``, ``tracer.start_span(...)``, ``start_as_current_span``.
    A bare ``Span(3, 9)`` outside a ``with`` is more often a text span."""
    receiver, name = _callee_parts(call)
    if name in SPAN_CALLS or (receiver and QUIET_RECEIVER.search(receiver.split(".")[-1]) and _words(name) & SPAN_WORDS):
        return True
    parent = call.parent
    return (_words(name) & SPAN_WORDS != set() and parent is not None
            and parent.type in ("with_item", "as_pattern", "with_clause"))


def _message_arg(call, arg) -> bool:
    """Whether ``arg`` (a node in ``call``'s argument list) is where an exception takes its message: the first
    positional argument, or a message keyword."""
    if arg.type == "keyword_argument":
        name = arg.child_by_field_name("name")
        return name is not None and bool(MESSAGE_KWARG.search(_text(name)))
    args = call.child_by_field_name("arguments")
    positional = [a for a in (args.named_children if args is not None else []) if a.type != "keyword_argument"
                  and a.type != "comment"]
    return bool(positional) and _same(positional[0], arg)


def _blocks(if_node) -> list:
    """The statement lists of an ``if``: its body, each ``elif``'s and the ``else``'s."""
    out = []
    for ch in if_node.children:
        if ch.type in ("block", "statement_block"):
            out.append(ch)
        elif ch.type in ("elif_clause", "else_clause"):
            out += [c for c in ch.children if c.type in ("block", "statement_block")]
            out += [c for c in ch.children if c.type == "if_statement"]  # TypeScript `else if`
    body = if_node.child_by_field_name("consequence")
    if body is not None and body not in out:
        out.append(body)
    alt = if_node.child_by_field_name("alternative")
    if alt is not None and alt.type == "else_clause":
        out += [c for c in alt.named_children if c.type in ("statement_block", "if_statement", "expression_statement")]
    return out


def _all_quiet(block) -> bool:
    if block.type == "if_statement":
        cond = block.child_by_field_name("condition")
        return all(_all_quiet(b) for b in _blocks(block)) and cond is not None
    stmts = block.named_children if block.type in ("block", "statement_block") else [block]
    return bool(stmts) and all(_quiet_statement(s) for s in stmts)


def _arid_param(call, name: str, defs: dict[str, list]) -> str | None:
    """
    The callee, when ``call`` calls a function of this file (``f(...)``, ``self.f(...)``) whose parameter ``name`` is
    read only in log calls, raises or exception messages, or not at all: the argument changes only what a log says.
    """
    receiver, callee = _callee_parts(call)
    if receiver not in ("", "self", "cls") or not callee:
        return None
    found = defs.get(callee) or []
    if not found:
        return None
    for fn in found:
        params = fn.child_by_field_name("parameters")
        names = set()
        for p in (params.named_children if params is not None else []):
            ident = p if p.type == "identifier" else (p.child_by_field_name("name") or
                                                      next((c for c in p.named_children if c.type == "identifier"), None))
            if ident is not None:
                names.add(_text(ident))
        if name not in names:
            return None
        body = fn.child_by_field_name("body")
        stack = [body] if body is not None else []
        while stack:
            n = stack.pop()
            if n.type in QUIET_NODES and n.type not in ("raise_statement", "throw_statement"):
                continue
            if n.type in ("call", "call_expression") and _is_quiet_call(n):
                continue
            if n.type in ("call", "call_expression", "new_expression") and _is_exception_call(n):
                args = n.child_by_field_name("arguments")
                # Only the message is read by a person; `HTTPError(status_code=status)` is behaviour.
                stack.extend(a for a in (args.named_children if args is not None else []) if not _message_arg(n, a))
                continue
            if n.type == "identifier" and _text(n) == name:
                parent = n.parent
                if not (parent is not None and parent.type == "attribute" and _same(parent.child_by_field_name("attribute"), n)):
                    return None  # read where it can change behaviour
            stack.extend(n.children)
    return callee


def _tags(m: Mutant, root, py: bool, defs: dict[str, list]) -> tuple[tuple[str, ...], str, bool]:
    """``(tags, why, guard)`` for one mutant: see the module's low-signal rules above."""
    start, end = m.start, max(m.start, m.end)
    if m.kind == "drop-kwarg":  # `, name=value`: start at the name, so the walk meets the keyword argument
        start += len(m.old) - len(m.old.lstrip(", \t\r\n"))
        end = m.end - (len(m.old) - len(m.old.rstrip(", \t\r\n")))
    node = root.descendant_for_byte_range(start, max(start, end - 1))
    tags: list[str] = []
    why = ""
    guard = False

    def tag(name: str, reason: str) -> None:
        nonlocal why
        if name not in tags:
            tags.append(name)
            why = why or reason

    if (m.kind == "swap-constant" and m.old.isdigit() and int(m.old) >= THRESHOLD and node is not None
            and node.parent is not None and node.parent.type == "slice"
            and [c.type for c in node.parent.children] == [":", node.type]):
        tag("threshold", f"moves the end of [:{m.old}] by one")
    if m.kind == "regex":
        i = next((k for k, (a, b) in enumerate(zip(m.old, m.new)) if a != b), min(len(m.old), len(m.new)))
        if (m.old[i - 1 : i] == "." and {m.old[i:].rstrip("$"), m.new[i:].rstrip("$")} == {"+", "*"}
                and m.old.endswith("$") == m.new.endswith("$") and _sub_only(node, root)):
            tag("empty-match", "a trailing .+ and .* differ only when nothing follows, in a pattern used only to replace")
    if m.kind == "string-literal" and node is not None:  # not a number: `args.port or 8080` is a default worth a test
        lit = node if node.type == "string" else node.parent
        op = lit.parent if lit is not None else None
        if (op is not None and op.type in ("boolean_operator", "binary_expression")
                and _same(op.child_by_field_name("right"), lit)
                and _text(op.child_by_field_name("operator") or op) in ("or", "||", "??")):
            tag("fallback", "the text after or: used only when the left side is empty")
    if m.kind == "drop-clause" and re.fullmatch(r"""\s*or\s+(?:"[^"]*"|'[^']*')""", m.old):
        tag("fallback", "the text after or: used only when the left side is empty")
    if m.kind == "string-literal" and PLACEHOLDER.search(m.old) and len(m.old.split()) <= 4 and not _compared(node):
        tag("message", f'"{m.old}" is a placeholder a person reads')
    n = node
    while n is not None:
        t = n.type
        if t in FN or t in CONTAINERS:
            if t == "function_definition" and _text(n.child_by_field_name("name") or n) == "__init__":
                cls = n.parent
                while cls is not None and cls.type in ("block", "decorated_definition"):
                    cls = cls.parent
                if (cls is not None and cls.type == "class_definition"
                        and EXCEPTION_NAME.search(_text(cls.child_by_field_name("name") or cls))
                        and m.kind == "string-literal" and _stmt_text(node, n).startswith("super().__init__(")):
                    tag("message", "the exception's own message, passed to super().__init__")
            break
        if t == "if_statement" and _covers(_condition(n), start, end):
            if _is_guard(n, py):
                guard = True
            if all(_all_quiet(b) for b in _blocks(n)) and _blocks(n):
                tag("observability", "every branch of this if only logs or sets span fields")
        elif t in ("assignment", "augmented_assignment", "assignment_expression"):
            left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
            if _covers(right, start, end) and _quiet_receiver_field(left):
                tag("observability", f"the value reaches only {_text(left)}")
        elif t == "keyword_argument" and py:
            name = n.child_by_field_name("name")
            value = n.child_by_field_name("value")
            kw = _text(name) if name is not None else ""
            args = n.parent
            call = args.parent if args is not None and args.type == "argument_list" else None
            quiet = call is not None and call.type == "call" and _is_quiet_call(call)
            whole = m.kind == "drop-kwarg" or (value is not None and _covers(value, start, end) and m.kind == "string-literal"
                                               and value.type == "string")
            if (value is not None and LEVEL_VALUE.search(_text(value))) or (LEVEL_KWARG.search(kw) and quiet):
                tag("observability", f"{kw}= sets a log level")
            elif (MESSAGE_KWARG.search(kw) and whole and call is not None
                  and (quiet or _is_exception_call(call) or _arid_param(call, kw, defs))):
                tag("message", f"{kw}= is text a person reads")
            if call is not None and call.type == "call" and (callee := _arid_param(call, kw, defs)):
                tag("observability", f"{callee} reads {kw} only in log calls or messages")
        elif t in ("call", "call_expression", "new_expression"):
            fn_node = n.child_by_field_name("function") or n.child_by_field_name("constructor")
            name = _callee_parts(n)[1] if t != "new_expression" else (_text(fn_node).split(".")[-1] if fn_node else "")
            args = n.child_by_field_name("arguments")
            if t != "new_expression" and _span_call(n) and _covers(args, start, end):
                tag("observability", f"inside the arguments of {name}(), a trace span")
        n = n.parent
    if m.kind == "delete-call":
        stmt = node
        while stmt is not None and stmt.type != "expression_statement":
            stmt = stmt.parent
        call = stmt.named_children[0] if stmt is not None and stmt.named_children else None
        if call is not None and call.type in ("call", "call_expression"):
            receiver, name = _callee_parts(call)
            args = call.child_by_field_name("arguments")
            first = args.named_children[0] if args is not None and args.named_children else None
            by_id = first is not None and first.type == "call" and _callee_parts(first) == ("", "id")
            if name == "add" and by_id and _words(receiver.split(".")[-1]) & CYCLE_SETS:
                tag("cycle-guard", f"{receiver}.{name}() skips an object already visited: it matters only on a "
                                   "cycle or a shared reference")
    return tuple(tags), why, guard


def _compared(node) -> bool:
    """A literal the code compares against (``x == "[DONE]"``, ``in``, ``startswith``): a sentinel, not a message."""
    n = node
    for _ in range(3):
        if n is None:
            return False
        if n.type in ("comparison_operator", "binary_expression") and n.type != "binary_expression" or (
                n.type == "binary_expression" and _text(n.child_by_field_name("operator") or n) in ("==", "===", "!=", "!==")):
            return True
        if n.type in ("call", "call_expression") and _callee_parts(n)[1] in ("startswith", "endswith", "startsWith",
                                                                              "endsWith", "includes", "index", "find"):
            return True
        n = n.parent
    return False


def _sub_only(node, root) -> bool:
    """A pattern used only to replace text: inside ``re.sub(...)``, or a module constant ``X = re.compile(...)`` read
    only as ``X.sub(...)``."""
    n = node
    while n is not None and n.type not in ("call", "assignment", "module"):
        n = n.parent
    if n is None:
        return False
    if n.type == "call":
        receiver, name = _callee_parts(n)
        if receiver == "re" and name in SUB_ONLY:
            return True
        while n is not None and n.type != "assignment":
            n = n.parent
    if n is None or n.type != "assignment":
        return False
    left = n.child_by_field_name("left")
    if left is None or left.type != "identifier":
        return False
    name, uses = _text(left), 0
    stack = [root]
    while stack:
        x = stack.pop()
        if x.type == "identifier" and _text(x) == name and not _same(x, left):
            parent = x.parent
            attr = parent.child_by_field_name("attribute") if parent is not None and parent.type == "attribute" else None
            if attr is None or _text(attr) not in SUB_ONLY:
                return False
            uses += 1
        stack.extend(x.children)
    return uses > 0


def _stmt_text(node, fn) -> str:
    """The text of the statement that holds ``node``, inside ``fn``."""
    n = node
    while n is not None and n.parent is not None and not _same(n.parent, fn) and n.parent.type != "block":
        n = n.parent
    return _text(n).strip() if n is not None else ""


def _tagged(m: Mutant, root, py: bool, defs: dict[str, list]) -> Mutant:
    tags, why, guard = _tags(m, root, py, defs)
    return replace(m, tags=tags, tag_why=why, guard=guard) if (tags or guard) else m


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


def starting_in(path: Path, src: bytes, first: int, last: int, name: str = "") -> tuple[str, int] | None:
    """
    The named function that starts on lines ``first`` to ``last``, as ``enclosing`` gives it: one whose own name ends
    ``name`` (a changed chunk's, quotes and all), else the first one that ends on ``last``. A named function inside an
    anonymous one is not the chunk. It finds what a line's first and last characters miss: ``"/api/run": (body) =>
    body.run(),`` in a table of handlers.
    """
    lang = language(path)
    if lang is None:
        return None
    found, stack = [], [_parse(path, src, lang)]
    while stack:
        n = stack.pop()
        if n.start_point.row + 1 > last or n.end_point.row + 1 < first:
            continue
        if n.type in FN and n.type != "lambda" and n.start_point.row + 1 >= first and _own_name(n):
            found.append(n)
        stack.extend(n.children)
    if not found:
        return None
    found.sort(key=lambda n: (n.start_byte, -n.end_byte))
    bare = re.sub(r"#\d+$", "", name).rstrip("\"'")
    n = next((n for n in found if bare and re.search(rf"(?:^|[.\"'#]){re.escape(_own_name(n))}$", bare)),
             next((n for n in found[:1] if not bare or n.end_point.row + 1 == last), None))
    if n is None:
        return None
    return f"{'.'.join(_qual(n))}@{n.start_point.row + 1}", n.start_byte


def opens_line(path: Path, src: bytes, line_start: int, f: tuple[str, int]) -> bool:
    """
    Whether no bracket or separator comes before the declaration of ``f`` (as ``starting_in`` gives it) on the line: a
    key, a `const`, a declaration. The ``(`` of ``const f: (x: A) => B =`` and the comma of a quoted key are part of
    the declaration.
    """
    node, start = _at_byte(_parse(path, src, language(path)), f[1]), f[1]
    # An arrow takes its name from its parent, where the declaration starts; on an earlier line, the arrow stands.
    if node.child_by_field_name("name") is None and node.parent.start_byte >= line_start:
        start = node.parent.start_byte
    return not re.search(rb"[({,;]", src[line_start:start])


def _guard_body(node) -> tuple[int, int] | None:
    """The lines of a guard's body, from its first statement to its end: they run only when the condition holds."""
    body = node.child_by_field_name("consequence")
    if body is None:
        return None
    stmts = [s for s in (body.named_children if body.type in ("statement_block", "block") else [body]) if s.type != "comment"]
    return (stmts[0].start_point.row + 1, body.end_point.row + 1) if stmts else None


def fn_lines(path: Path, src: bytes, start: int) -> tuple[int, int] | None:
    """The first and last line of the function that starts at byte ``start``."""
    lang = language(path)
    node = _at_byte(_parse(path, src, lang), start) if lang else None
    return (node.start_point.row + 1, node.end_point.row + 1) if node is not None else None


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


def span(src: bytes, start: int, end: int) -> dict:
    """
    Where bytes ``start`` to ``end`` (exclusive) of ``src`` are: the offsets, and the line and column of each end as an
    editor counts them (from 1, in characters). Two equal operators on one line differ here and in their IDs.
    """
    def place(at: int) -> tuple[int, int]:
        line_start = src.rfind(b"\n", 0, at) + 1
        return src.count(b"\n", 0, at) + 1, len(src[line_start:at].decode("utf-8", errors="replace")) + 1

    (line, col), (end_line, end_col) = place(start), place(end)
    return {"start": start, "end": end, "line": line, "col": col, "end_line": end_line, "end_col": end_col}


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
