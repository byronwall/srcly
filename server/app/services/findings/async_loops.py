"""srcly's await-in-loop rule: awaits that run one after another in a loop.

``await-in-loop`` flags a loop whose body awaits a call on every pass, so N
items cost N round trips (the N+1 query). It reports the loop once, with the
calls it awaits. A loop is left alone when:

- the loop's condition or update reads a value that comes from an await in
  its body (pagination, a retry counter, walking a parent chain);
- one pass's result decides what a later pass awaits: a count, a set or a value
  that a pass changes from its result is read before the next await (``if
  (listed.has(parent) && await load(id)) listed.add(id)``, ``prev = await
  save(row, prev)``);
- a failed result throws, so later passes must not have started;
- several workers already share its queue: it takes its items from an array or
  counter outside its function, and that function runs in ``Promise.all``;
- it can stop early: a ``break`` or ``return`` in its body (retry until it
  works, find the first match, stop when cancelled), so the passes depend on
  their order;
- a ``return`` awaits inside it, or it sleeps (``await new Promise(...)``):
  retry and back-off loops;
- every awaited call is on a transaction client or takes one as an argument
  (``tx.x()``, ``save(tx, row)``): the client a transaction call passes its
  callback (``$transaction``, ``db.transaction``, ``withTransaction``), a
  parameter typed as one (``tx: Prisma.TransactionClient``, ``tx: Tx``), or an
  untyped parameter named ``tx``. ``Flow.is_tx_client`` decides, the same check
  the effect rules use. One connection runs its calls in order;
- it steps by more than one (``i += size``): a chunked loop that bounds the
  work in flight on purpose;
- it only awaits ``Promise.all``/``allSettled``: a chunked batch;
- a comment on the loop's line or the line above it says ``srcly: serial``
  (``// srcly: serial - the API allows one request at a time``): the inline
  mark for a loop that is serial on purpose in a way the rule cannot see.

Test files are skipped: browser steps run in order on purpose.

A loop over a database result (``for (const doc of docs)`` where ``docs``
came from an awaited ``prisma.*``/``db.*``/``findMany`` call) is ranked high:
its message starts with ``[db]``. Report only: the fix (``groupBy``,
``createMany``, ``Promise.all``) needs judgment.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Iterator, Optional

from app.services.deps.common import is_test_path
from app.services.findings.flow import Flow, head
from app.services.findings.model import Finding
from app.services.findings.tools import Tool, ToolTimeout, timeout_for

RULE = "await-in-loop"
_LOOPS = frozenset({"for_statement", "for_in_statement", "while_statement", "do_statement"})
_FUNCTIONS = frozenset({
    "arrow_function", "function_expression", "function", "function_declaration",
    "generator_function_declaration", "generator_function", "method_definition",
})
_SERIAL_MARK = re.compile(rb"\bsrcly:\s*serial\b")
_DB_CALL = re.compile(rb"\b(prisma|db|tx)\s*\.|\.(findMany|findFirst|findUnique|groupBy|\$queryRaw)\b")


def _parser(path: str):
    from tree_sitter import Parser

    from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE

    return Parser(TSX_LANGUAGE if path.endswith((".tsx", ".jsx")) else TYPESCRIPT_LANGUAGE)


def _walk(node, stop=_FUNCTIONS) -> Iterator:
    """Descendants of ``node`` that are not inside a nested function."""
    stack = list(node.children)
    while stack:
        n = stack.pop()
        yield n
        if n.type not in stop:
            stack.extend(n.children)


def _names(node) -> set[bytes]:
    if node is None:
        return set()
    out = {node.text} if node.type == "identifier" else set()
    out.update(n.text for n in _walk(node, frozenset()) if n.type in ("identifier", "shorthand_property_identifier_pattern"))
    return out


def _bound_names(node) -> set[bytes]:
    """Names a declarator or assignment left side binds."""
    return {n.text for n in [node, *_walk(node, frozenset())] if n.type in ("identifier", "shorthand_property_identifier_pattern")}


def _header(loop) -> list:
    if loop.type == "for_statement":
        return [loop.child_by_field_name(f) for f in ("condition", "increment")]
    if loop.type in ("while_statement", "do_statement"):
        return [loop.child_by_field_name("condition")]
    return []


def _awaits(body) -> list:
    """Awaits in ``body`` that run on each pass: not in a nested function or nested loop."""
    found = [n for n in _walk(body, _FUNCTIONS | _LOOPS) if n.type == "await_expression"]
    return sorted(found, key=lambda n: n.start_byte)


def _derived(body, awaits) -> set[bytes]:
    """Names in the body that hold an awaited value, or a value computed from one."""
    tainted: set[bytes] = set()
    pairs = []
    for n in _walk(body):
        if n.type == "variable_declarator":
            pairs.append((n.child_by_field_name("name"), n.child_by_field_name("value")))
        elif n.type in ("assignment_expression", "augmented_assignment_expression"):
            pairs.append((n.child_by_field_name("left"), n.child_by_field_name("right")))
    await_ids = {a.id for a in awaits}
    for _ in range(3):
        for left, right in pairs:
            if left is None or right is None:
                continue
            has_await = right.id in await_ids or any(d.id in await_ids for d in _walk(right))
            if has_await or _names(right) & tainted:
                tainted |= _bound_names(left)
    return tainted


def _reads_result(node, awaits: set[int], tainted: set[bytes]) -> bool:
    """Whether ``node`` awaits a value, or names one an await gave."""
    return node is not None and (bool(_names(node) & tainted) or any(n.id in awaits for n in [node, *_walk(node)]))


_MUTATORS = frozenset({b"add", b"delete", b"set", b"clear", b"push", b"unshift", b"pop", b"shift", b"splice"})


def _change(node) -> Optional[tuple[bytes, Optional[object], bool]]:
    """What ``node`` changes: (root name, the value it takes, whether it is a plain name), or None."""
    if node.type in ("assignment_expression", "augmented_assignment_expression"):
        target, value = node.child_by_field_name("left"), node.child_by_field_name("right")
    elif node.type == "update_expression":
        target, value = node.child_by_field_name("argument"), None
    elif node.type == "call_expression":
        fn = node.child_by_field_name("function")
        if fn is None or fn.type != "member_expression" or fn.child_by_field_name("property").text not in _MUTATORS:
            return None
        target, value = fn.child_by_field_name("object"), node.child_by_field_name("arguments")
    else:
        return None
    plain = target is not None and target.type == "identifier" and node.type != "call_expression"
    while target is not None and target.type in ("member_expression", "subscript_expression"):
        target = target.child_by_field_name("object")
    return (target.text, value, plain) if target is not None and target.type == "identifier" else None


_KEYED = frozenset({b"has", b"get", b"add", b"delete", b"set"})


def _keyed(name_node) -> Optional[bytes]:
    """The key ``name_node`` is read or changed at: ``id`` in ``cache.has(id)`` and ``cache[id]``, or None."""
    p = name_node.parent
    if p.type == "subscript_expression" and p.child_by_field_name("object").id == name_node.id:
        return p.child_by_field_name("index").text
    if p.type == "member_expression" and p.child_by_field_name("property").text in _KEYED and p.parent.type == "call_expression":
        args = p.parent.child_by_field_name("arguments").named_children
        return args[0].text if args else None
    return None


def _own_entry(body, name: bytes) -> bool:
    """A cache each pass uses at its own key (``if (!cache.has(key)) cache.set(key, await load(key))``):
    no pass reads another's entry."""
    keys = {_keyed(n) for n in _walk(body) if n.type == "identifier" and n.text == name}
    return len(keys) == 1 and None not in keys


def _skips(statement) -> bool:
    """An ``if`` that ends the pass: what follows runs only when its condition is false."""
    return any(n.type == "continue_statement" for n in _walk(statement, _FUNCTIONS | _LOOPS))


def _result_decides(node, body, awaits: set[int], tainted: set[bytes]) -> bool:
    """Whether an awaited result decides if ``node`` runs: an enclosing ``if``, or an earlier one that ends the pass."""
    cur = node
    while cur is not None and cur.id != body.id:
        parent = cur.parent
        if parent.type == "if_statement" and cur.id != parent.child_by_field_name("condition").id:
            if _reads_result(parent.child_by_field_name("condition"), awaits, tainted):
                return True
        if parent.type == "statement_block":
            for s in parent.named_children:
                if s.start_byte >= cur.start_byte:
                    break
                if s.type == "if_statement" and _skips(s) and _reads_result(s.child_by_field_name("condition"), awaits, tainted):
                    return True
        cur = parent
    return False


def _gates(a, body) -> set[bytes]:
    """Names whose values decide whether the await ``a`` runs."""
    names: set[bytes] = set()
    cur = a
    while cur.id != body.id:
        parent = cur.parent
        if parent.type in ("if_statement", "ternary_expression"):
            test = parent.child_by_field_name("condition")
            names |= _names(test) if cur.id != test.id else set()
        elif parent.type == "binary_expression" and parent.child_by_field_name("operator").text in (b"&&", b"||", b"??"):
            left = parent.child_by_field_name("left")
            names |= _names(left) if cur.id != left.id else set()
        elif parent.type == "statement_block":
            for s in parent.named_children:
                if s.start_byte >= cur.start_byte:
                    break
                if s.type == "if_statement" and _skips(s):
                    names |= _names(s.child_by_field_name("condition"))
        cur = parent
    return names


def _chained(loop, body, awaits, tainted: set[bytes]) -> bool:
    """One pass's result decides whether, or with what, a later pass awaits."""
    ids = {a.id for a in awaits}
    own = _bound_names(loop.child_by_field_name("left")) if loop.type == "for_in_statement" else set()
    for n in _walk(body):
        if n.type == "variable_declarator":
            own |= _bound_names(n.child_by_field_name("name"))
    changed: set[bytes] = set()
    fed: set[bytes] = set()
    for n in _walk(body):
        change = _change(n)
        if change is None or change[0] in own:
            continue
        name, value, plain = change
        if _reads_result(value, ids, tainted):
            changed.add(name)
            if plain:
                fed.add(name)
        elif _result_decides(n, body, ids, tainted):
            changed.add(name)
    changed = {name for name in changed if not _own_entry(body, name)}
    if not changed:
        return False
    return any(_gates(a, body) & changed or _names(a) & fed for a in awaits) or any(_names(h) & changed for h in _header(loop))


def _full(test) -> Optional[bytes]:
    """The buffer ``test`` says is full: ``batch`` in ``batch.length >= SIZE``. ``> 0`` and ``>= 1`` hold on every pass."""
    if test is None:
        return None
    if test.type == "parenthesized_expression":
        return _full(test.named_children[0])
    if test.type != "binary_expression":
        return None
    op = test.child_by_field_name("operator").text
    left, right = test.child_by_field_name("left"), test.child_by_field_name("right")
    if op == b"&&":
        return _full(left) or _full(right)
    if op in (b"<", b"<="):
        left, right, op = right, left, b">" if op == b"<" else b">="
    elif op in (b"===", b"==") and right.type == "member_expression":
        left, right = right, left
    if op not in (b">", b">=", b"===", b"==") or left.type != "member_expression":
        return None
    if left.child_by_field_name("property").text not in (b"length", b"size"):
        return None
    if right.type == "number" and (_number(right.text) or 0) < (1 if op == b">" else 2):
        return None
    return left.child_by_field_name("object").text


def _empties(node, buffer: bytes) -> bool:
    """``node`` empties ``buffer``: ``x.length = 0``, ``x = []``, ``x.clear()``, ``x.splice(0)``."""
    for n in [node, *_walk(node)]:
        if n.type == "assignment_expression":
            left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
            if left.text == buffer and right.text == b"[]" or left.text == buffer + b".length" and right.text == b"0":
                return True
        elif n.type == "call_expression":
            fn = n.child_by_field_name("function")
            args = n.child_by_field_name("arguments").named_children
            if fn.text == buffer + b".clear" or (
                fn.text == buffer + b".splice" and args and args[0].text == b"0" and (len(args) == 1 or args[1].text != b"1")
            ):
                return True
    return False


def _named_function(root, name: bytes):
    """The body of the function declared as ``name`` in this file."""
    for n in _walk(root, frozenset()):
        if n.type == "function_declaration" and n.child_by_field_name("name").text == name:
            return n.child_by_field_name("body")
        if n.type == "variable_declarator" and n.child_by_field_name("name").text == name:
            value = n.child_by_field_name("value")
            if value is not None and value.type in _FUNCTIONS:
                return value.child_by_field_name("body")
    return None


def _flushes(body, awaits, root) -> bool:
    """A loop that fills a buffer and awaits only to flush it when full: every await already takes a batch."""
    inside = list(_walk(body))
    declared = {n.child_by_field_name("name").text for n in inside if n.type == "variable_declarator"}
    added = {
        fn.child_by_field_name("object").text
        for n in inside
        if n.type == "call_expression" and (fn := n.child_by_field_name("function")).type == "member_expression"
        and fn.child_by_field_name("property").text in (b"push", b"add")
    }

    def flush(a) -> bool:
        cur = a
        while cur.id != body.id:
            parent = cur.parent
            if parent.type == "if_statement" and cur.id == parent.child_by_field_name("consequence").id:
                buffer = _full(parent.child_by_field_name("condition"))
                if buffer in added and buffer not in declared:
                    callee = _callee(a)
                    called = _named_function(root, callee.text) if callee is not None and callee.type == "identifier" else None
                    if _empties(cur, buffer) or called is not None and _empties(called, buffer):
                        return True
            cur = parent
        return False

    return all(flush(a) for a in awaits)


def _pooled(loop, body) -> bool:
    """A worker of a pool: the loop takes items from a queue or counter outside its function, which ``Promise.all`` runs."""
    fn = loop.parent
    while fn is not None and fn.type not in _FUNCTIONS:
        fn = fn.parent
    if fn is None:
        return False
    own = {b for n in _walk(fn) if n.type == "variable_declarator" for b in _bound_names(n.child_by_field_name("name"))}
    params = fn.child_by_field_name("parameters") or fn.child_by_field_name("parameter")
    own |= _names(params)
    header = [loop.child_by_field_name(f) for f in ("initializer", "condition", "increment")]
    taken = set()
    for part in [body, *(h for h in header if h is not None)]:
        for n in [part, *_walk(part, _FUNCTIONS | _LOOPS)]:
            if n.type == "update_expression" and n.child_by_field_name("argument").type == "identifier":
                # `items[next++]`, `const i = next++`: a counter whose value is used, not a plain tally (`done++;`).
                if n.parent.type not in ("expression_statement", "for_statement"):
                    taken.add(n.child_by_field_name("argument").text)
            elif n.type == "call_expression":
                f = n.child_by_field_name("function")
                if f is not None and f.type == "member_expression" and f.child_by_field_name("property").text in (b"shift", b"pop", b"next"):
                    taken.add(f.child_by_field_name("object").text)
    if not taken - own:
        return False
    name = None
    if fn.type == "function_declaration":
        name = fn.child_by_field_name("name").text
    elif fn.parent is not None and fn.parent.type == "variable_declarator":
        name = fn.parent.child_by_field_name("name").text
    top = fn
    while top.parent is not None:
        top = top.parent
    for call in _walk(top, frozenset()):
        if call.type != "call_expression" or call.child_by_field_name("function").text not in (b"Promise.all", b"Promise.allSettled"):
            continue
        args = call.child_by_field_name("arguments")
        if args is not None and (args.start_byte <= fn.start_byte and fn.end_byte <= args.end_byte or (name is not None and name in _names(args))):
            return True
    return False


def _guarded_exit(body, tainted: set[bytes], awaits=()) -> bool:
    """A ``throw`` guarded by an awaited value: the loop checks each result before the next pass."""
    ids = {a.id for a in awaits}
    for n in _walk(body, _FUNCTIONS | _LOOPS):
        if n.type == "throw_statement":
            cur = n.parent
            while cur is not None and cur.id != body.id:
                if cur.type == "if_statement" and _reads_result(cur.child_by_field_name("condition"), ids, tainted):
                    return True
                cur = cur.parent
    return False


def _stops_early(loop, body) -> bool:
    """A ``return``, or a ``break`` that leaves this loop: not a nested loop's or a ``switch`` case's own."""
    # A break to the label of the loop, or of a block around it, leaves the loop.
    labels = set()
    cur = loop.parent
    while cur is not None and cur.type not in _FUNCTIONS:
        if cur.type == "labeled_statement":
            labels.add(cur.child_by_field_name("label").text)
        cur = cur.parent
    stack = [(body, False)]
    while stack:
        node, nested = stack.pop()
        if node.type == "return_statement":
            return True
        if node.type == "break_statement":
            label = node.child_by_field_name("label")
            if label.text in labels if label is not None else not nested:
                return True
        if node.type in _FUNCTIONS:
            continue
        nested = nested or node.type in _LOOPS | {"switch_statement"}
        stack.extend((c, nested) for c in node.children)
    return False


def _chunked(loop, root) -> bool:
    """``for (...; ...; i += size)``: a step that is not one."""
    step = loop.child_by_field_name("increment") if loop.type == "for_statement" else None
    if step is None or step.type != "augmented_assignment_expression":
        return False
    op, right = step.child_by_field_name("operator"), step.child_by_field_name("right")
    if op is None or op.text != b"+=" or right is None:
        return False

    def one(node) -> bool:
        """A number literal equal to one, here or anywhere below (`1`, `1.0`, `opts.step ?? 1`)."""
        return any(n.type == "number" and _number(n.text) == 1 for n in [node, *_walk(node, frozenset())])

    if right.type == "identifier":  # `const step = 1`, `const step = opts.step ?? 1`
        for n in _walk(root, frozenset()):
            # A declaration or a parameter default: `const step = 1`, `step = 1`.
            named = n.child_by_field_name("name" if n.type == "variable_declarator" else "pattern")
            if n.type in ("variable_declarator", "required_parameter", "optional_parameter") and named is not None and named.text == right.text:
                value = n.child_by_field_name("value")
                if value is not None and one(value):
                    return False
        return True
    return not one(right)


def _number(text: bytes) -> Optional[float]:
    try:
        return float(text.replace(b"_", b""))
    except ValueError:
        return None


def _serial_rows(root) -> set[int]:
    """Rows where a comment says ``srcly: serial``."""
    rows = set()
    for n in _walk(root, frozenset()):
        if n.type == "comment":
            for m in _SERIAL_MARK.finditer(n.text):
                rows.add(n.start_point.row + n.text.count(b"\n", 0, m.start()))
    return rows


def _callee(await_node) -> Optional[object]:
    value = await_node.named_children[0] if await_node.named_children else None
    return value.child_by_field_name("function") if value is not None and value.type == "call_expression" else None


def _in_transaction(await_node, flow: Flow) -> bool:
    """``tx.x()`` or ``f(tx, ...)`` where ``tx`` resolves to a transaction client (``Flow.is_tx_client``)."""
    callee = _callee(await_node)
    if callee is None:
        return False
    args = callee.parent.child_by_field_name("arguments")
    names = [n for n in [head(callee.parent), *(args.named_children if args is not None else [])] if n is not None and n.type == "identifier"]
    return any((b := flow.binding(n)) is not None and flow.is_tx_client(b) for n in names)


def _iterated(loop) -> Optional[bytes]:
    """The array a ``for ... of`` walks: ``docs`` in ``docs``, ``docs.entries()``, ``Object.entries(docs)``."""
    if loop.type != "for_in_statement":
        return None
    right = loop.child_by_field_name("right")
    while right is not None and right.type == "call_expression":
        fn = right.child_by_field_name("function")
        args = right.child_by_field_name("arguments")
        if fn is not None and fn.type == "member_expression" and fn.child_by_field_name("object").text == b"Object":
            right = args.named_children[0] if args is not None and args.named_children else None
        elif fn is not None and fn.type == "member_expression":
            right = fn.child_by_field_name("object")
        else:
            return None
    return right.text if right is not None and right.type == "identifier" else None


def _from_db(loop, name: bytes) -> Optional[str]:
    """The DB call ``name`` came from, when an enclosing function awaits it into ``name``."""
    scope = loop.parent
    while scope is not None and scope.type not in _FUNCTIONS and scope.type != "program":
        scope = scope.parent
    if scope is None:
        return None
    for n in _walk(scope, frozenset()):
        if n.type == "variable_declarator" and n.child_by_field_name("name") is not None:
            if n.child_by_field_name("name").text != name or n.start_byte > loop.start_byte:
                continue
            value = n.child_by_field_name("value")
            for a in [value, *_walk(value)] if value is not None else []:
                if a.type == "await_expression":
                    callee = _callee(a)
                    if callee is not None and _DB_CALL.search(callee.text):
                        return callee.text.decode("utf-8", "replace")
    return None


def _paced(body, awaits) -> bool:
    """A retry or back-off loop: it returns an awaited value, or sleeps."""
    for a in awaits:
        if a.parent is not None and a.parent.type == "return_statement":
            return True
        value = a.named_children[0] if a.named_children else None
        if value is not None and value.type == "new_expression":
            return True
    return False


def _batch(a) -> bool:
    callee = _callee(a)
    return callee is not None and callee.text in (b"Promise.all", b"Promise.allSettled")


def check_source(path: str, source: bytes, tool_id: str) -> list[Finding]:
    if b"await" not in source:
        return []
    root = _parser(path).parse(source).root_node
    serial = _serial_rows(root) if b"srcly:" in source else set()
    findings: list[Finding] = []
    flow = None  # built on the first loop that needs a client resolved
    for loop in (n for n in _walk(root, frozenset()) if n.type in _LOOPS):
        body = loop.child_by_field_name("body")
        if body is None:
            continue
        awaits = _awaits(body)
        if not awaits or _paced(body, awaits):
            continue
        if flow is None:
            flow = Flow(root)
        if all(_in_transaction(a, flow) or _batch(a) for a in awaits):
            continue
        if _stops_early(loop, body) or _chunked(loop, root) or {loop.start_point.row - 1, loop.start_point.row} & serial:
            continue
        tainted = _derived(body, awaits)
        if any(_names(h) & tainted for h in _header(loop)) or _guarded_exit(body, tainted, awaits):
            continue
        if _chained(loop, body, awaits, tainted) or _pooled(loop, body) or _flushes(body, awaits, root):
            continue
        calls = []
        for a in awaits:
            callee = _callee(a)
            text = (callee.text if callee is not None else a.text).decode("utf-8", "replace").split("(")[0]
            if text not in calls:
                calls.append(text)
        shown = ", ".join(f"`{c}`" for c in calls[:3]) + (f" and {len(calls) - 3} more" if len(calls) > 3 else "")
        iterated = _iterated(loop)
        db = _from_db(loop, iterated) if iterated else None
        rank = f"[db] loops over `{iterated.decode()}` from `{db}`: " if db else ""
        findings.append(
            Finding(
                path,
                loop.start_point.row + 1,
                loop.end_point.row + 1,
                loop.start_point.column + 1,
                RULE,
                f"{rank}awaits {shown} on every pass, one after another; batch the calls or use Promise.all (serial on purpose? mark the loop `// srcly: serial`)",
                "warning",
                tool_id,
            )
        )
    findings.sort(key=lambda f: (f.line, f.column))
    return findings


class AwaitInLoopTool(Tool):
    rules = (RULE,)

    def __init__(self, root: Path, files: Optional[list[str]] = None) -> None:
        super().__init__(
            id="srcly-async",
            tool="srcly-async",
            label="srcly await-in-loop",
            source="srcly defaults",
            root=root,
            extensions=(".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"),
            timeout=timeout_for("srcly-async"),
        )
        self._files = files

    def check(self):
        deadline = time.monotonic() + self.timeout
        if self._files is not None:
            files = self._files
        else:
            from app.services.analysis import discover_files

            files = [f for f in discover_files(self.root).files if f.endswith(self.extensions)]
        files = [f for f in files if not is_test_path(os.path.relpath(f, self.root))]
        findings: list[Finding] = []
        for path in files:
            if time.monotonic() > deadline:
                raise ToolTimeout(f"after {self.timeout:g}s")
            try:
                source = Path(path).read_bytes()
            except OSError:
                continue
            findings.extend(check_source(path, source, self.id))
        return findings, files
