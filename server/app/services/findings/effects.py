"""srcly's effect rules: writes and outside calls whose failure the code hides.

``settled-result-ignored``: ``Promise.allSettled(...)`` as a statement, and an
item writes to a database or calls an outside service. ``allSettled`` never
rejects, so when nothing reads its result a failed write is lost and the
caller answers "success". Left alone when every write or outside call in it
sits in its own ``try`` whose ``catch`` does something, or sits on a
``.catch(...)`` that does, or a comment marks the work as best effort.

``parent-then-children``: a create of one model, then creates of another
model in a loop or ``Promise.all`` that use the parent's result (``doc.id``),
in one function and outside a transaction. When a child fails, the parent row stays without its children.
Left alone when the two writes sit in branches that cannot both run, or a
transaction or batch helper wraps them (``$transaction``, ``db.transaction``,
``db.batch``, ``withTransaction``, a ``tx`` client or parameter).

``silent-catch-effect``: an empty ``catch`` with no comment, around a
database write or outside call: ``try { await db.x.update() } catch {}`` or
``db.x.update().catch(() => {})``. The failure is not logged, shown or
returned. In a ``(req, res)`` handler with no response after the ``try``,
the message adds that the request gets no answer. A ``catch`` that logs,
shows a toast or sets error state is not empty, so it is never reported.
Also left alone: a ``.catch(() => null)`` whose value the code goes on to
use (``if (!deleted) throw``), and cleanup inside a ``catch`` or ``finally``
block, where the first error still surfaces.

Each rule reads its answer from one shared pass, ``flow.Flow``: lexical
bindings, and the route each promise or throw takes (awaited, returned, into
a batch, through a ``.catch``, into a ``try``, or dropped). An item belongs to
a batch, a failure to a ``catch``, a child to a transaction only when a route
connects them; where the pass loses a promise, the rules report nothing.

A database write is a Prisma or Drizzle call on a client named like one
(``prisma.user.create``, ``db.insert(t)``, ``tx.x.update``) or raw SQL
(``$executeRaw``). An outside call is ``fetch``, ``axios`` or a known service
client (Stripe, Resend, SendGrid, S3, OpenAI, Octokit). Test files are skipped.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Iterator, Optional

from app.services.deps.common import is_test_path
from app.services.findings.model import Finding
from app.services.findings.flow import (
    FUNCTIONS, Flow, callee, dominates, first_stop, function_of, is_stop, handler_of, head, method_call,
    pattern_names, query, rethrows, up, walk,
)
from app.services.findings.tools import Tool, ToolTimeout, timeout_for

SETTLED = "settled-result-ignored"
PARENT = "parent-then-children"
SILENT = "silent-catch-effect"
RULES = (SETTLED, PARENT, SILENT)

_ROOTS = r"(?:prisma|db|tx|trx|database|defaultDb)"
_WRITE = re.compile(
    rf"(?:^|\.){_ROOTS}\.(\w+)\.(create|createMany|createManyAndReturn|update|updateMany|upsert|delete|deleteMany)$"
    rf"|(?:^|\.){_ROOTS}\.(insert|update|delete)$"
    r"|\$executeRaw(?:Unsafe)?$"
)
_WRITE_ANY = re.compile(
    r"\w+\.(\w+)\.(create|createMany|createManyAndReturn|update|updateMany|upsert|delete|deleteMany)"
    r"|\w+\.(insert|update|delete)"
)
_EXTERNAL = re.compile(r"^(?:fetch|axios(?:\.\w+)?)$|(?:^|\.)(?:stripe|resend|sendgrid|s3|openai|octokit)\.", re.I)
_BEST_EFFORT = re.compile(r"best[- ]effort|fire[- ]and[- ]forget|ignor\w* (?:the )?(?:failures?|errors?|results?)", re.I)


def _parser(path: str):
    from tree_sitter import Parser

    from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE

    return Parser(TSX_LANGUAGE if path.endswith((".tsx", ".jsx")) else TYPESCRIPT_LANGUAGE)


def write_of(call, flow: Flow) -> Optional[tuple[str, str]]:
    """A database write as (model, operation): ``prisma.user.create`` → (``user``, ``create``);
    ``db.insert(users)`` → (``users``, ``insert``); raw SQL → (``raw SQL``, ``raw``).

    Only a plain member path names a client: ``stripe.x.create(d).catch`` is a
    promise method on a call result.
    """
    text = callee(call)
    if "(" in text or "[" in text:
        return None
    m = _WRITE.search(text)
    if not m:
        # `t.doc.create`, `t.insert(x)`: a short name that a transaction callback gives its client.
        m = _WRITE_ANY.fullmatch(text)
        b = flow.binding(head(call))
        if not m or b is None or not flow.is_tx_client(b):
            return None
    if m.group(1):
        return m.group(1), m.group(2)
    if m.group(3):
        args = call.child_by_field_name("arguments")
        table = args.named_children[0].text.decode("utf-8", "replace") if args is not None and args.named_children else "?"
        return table, m.group(3)
    return "raw SQL", "raw"


def effect(call, flow: Flow) -> Optional[str]:
    """What a call does outside the process: ``write user.create``, ``call fetch``, or None."""
    write = write_of(call, flow)
    if write is not None:
        return f"write {write[0]}.{write[1]}" if write[1] != "raw" else "write raw SQL"
    text = callee(call)
    if "(" not in text and "[" not in text and _EXTERNAL.search(text):
        return f"call {text}"
    return None


def _in_memory(call, flow: Flow) -> bool:
    """``db.delete(k)`` where ``db`` is a local ``new Map()`` or array, not a database client.
    Only a name that holds the whole value counts: ``const [db] = [...]`` takes one element."""
    b = flow.binding(head(call))
    if b is None or b.kind not in ("const", "let", "var") or not b.whole:
        return False
    value = b.decl.child_by_field_name("value")
    if value is None:
        return False
    if value.type == "new_expression":
        ctor = value.child_by_field_name("constructor")
        return ctor is not None and ctor.text in (b"Map", b"Set", b"WeakMap", b"WeakSet")
    return value.type == "array"


def _effects(root, flow: Flow) -> list[tuple[object, str]]:
    """Every write or outside call in the file, with its label."""
    out = []
    for call in walk(root):
        if call.type == "call_expression":
            label = effect(call, flow)
            if label and not _in_memory(call, flow):
                out.append((call, label))
    return out


def _shown(labels) -> str:
    return ", ".join(f"`{w.split(' ', 1)[1]}`" for w in dict.fromkeys(labels))


# -- settled-result-ignored ----------------------------------------------------


def _unread(call) -> Optional[object]:
    """The statement that throws the batch result away, or None when something may read it.

    Passes through ``await``, ``void``, parentheses, ``!``, a ``.finally(f)``,
    a ``.catch(f)`` (it passes the settled array on), a ``.then(f)`` whose
    ``f`` takes no parameter, and the left side of a comma.
    """
    cur = call
    while True:
        parent, child = up(cur)
        if parent is None:
            return None
        if parent.type == "await_expression":
            cur = parent
            continue
        if parent.type == "unary_expression":
            if not parent.text.startswith(b"void"):
                return None
            cur = parent
            continue
        if parent.type == "sequence_expression":
            right = parent.child_by_field_name("right") or parent.named_children[-1]
            if right.id != child.id:
                return _enclosing_statement(parent)
            cur = parent
            continue
        if parent.type == "expression_statement":
            return parent
        if parent.type == "binary_expression" and parent.child_by_field_name("right").id == child.id:
            op = parent.child_by_field_name("operator")
            if op is not None and op.text in (b"&&", b"||", b"??"):
                cur = parent
                continue
        if parent.type == "ternary_expression" and parent.child_by_field_name("condition").id != child.id:
            cur = parent
            continue
        outer, name = method_call(cur)
        if outer is not None and (name in (b"finally", b"catch") or (name == b"then" and _ignores_value(outer))):
            cur = outer
            continue
        return None


def _ignores_value(then_call) -> bool:
    args = then_call.child_by_field_name("arguments")
    first = args.named_children[0] if args is not None and args.named_children else None
    if first is None or first.type not in ("arrow_function", "function_expression", "function"):
        return False
    params = first.child_by_field_name("parameters") or first.child_by_field_name("parameter")
    if params is None:
        return True
    body = first.child_by_field_name("body")
    if body is not None and any(n.type == "identifier" and n.text == b"arguments" for n in walk(body)):
        return False
    # `results => report(results)`: a bare arrow parameter is the identifier itself.
    names = [params] if params.type == "identifier" else [n for n in walk(params) if n.type == "identifier"]
    if params.type != "identifier" and any(p.type != "required_parameter" or (p.child_by_field_name("pattern") or p).type != "identifier" for p in params.named_children):
        return False  # destructuring or a rest parameter reads the value
    used = {n.text for n in walk(body) if n.type in ("identifier", "shorthand_property_identifier")} if body is not None else set()
    return not any(n.text in used for n in names)


def _enclosing_statement(node):
    cur = node
    while cur is not None and not cur.type.endswith("statement"):
        cur = cur.parent
    return cur


def _comment_near(stmt, source_lines: list[bytes]) -> bool:
    """A best-effort comment inside the statement, after it on its last line, or on the lines just above it."""
    if any(n.type == "comment" and _BEST_EFFORT.search(n.text.decode("utf-8", "replace")) for n in walk(stmt)):
        return True
    after = stmt.next_sibling
    if after is not None and after.type == "comment" and after.start_point.row == stmt.end_point.row and _BEST_EFFORT.search(after.text.decode("utf-8", "replace")):
        return True
    row = stmt.start_point.row - 1
    while row >= 0:
        line = source_lines[row].strip()
        if not line.startswith((b"//", b"/*", b"*")):
            return False
        if _BEST_EFFORT.search(line.decode("utf-8", "replace")):
            return True
        row -= 1
    return False


def _lost(route) -> bool:
    """The failure reaches the batch with no handler on the way that tells someone:
    one that logs (and maybe rethrows), or a handling alias. An empty handler tells nobody."""
    for step in route.steps:
        if step[2] == "logs-passes" or step[0] == "observed" or (step[0] == "catch" and step[2] == "logs"):
            return False
        if step[0] == "catch" and step[2] == "swallows":
            return True
    return True


def _settled(root, flow: Flow, effects, path: str, lines: list[bytes], tool_id: str) -> Iterator[Finding]:
    for call in walk(root):
        if call.type != "call_expression" or callee(call) != "Promise.allSettled":
            continue
        stmt = _unread(call)
        if stmt is None or _comment_near(stmt, lines):
            continue
        loose = [
            label for item, label in effects
            if any(r.end == "settled" and r.node.id == call.id and _lost(r) for r in flow.effect_routes(item, write_of(item, flow) is not None))
        ]
        if not loose:
            continue
        yield Finding(
            path, call.start_point.row + 1, call.end_point.row + 1, call.start_point.column + 1, SETTLED,
            f"Promise.allSettled result is never read, so a failed {_shown(loose)} is lost and the caller sees success; "
            f"check each result's status, or use Promise.all",
            "warning", tool_id,
        )


# -- parent-then-children ------------------------------------------------------

_LOOPS = frozenset({"for_statement", "for_in_statement", "while_statement", "do_statement"})
_ITERATORS = frozenset({"map", "forEach", "flatMap"})
_PARENT_OPS = frozenset({"create", "insert"})
_CHILD_OPS = frozenset({"create", "createMany", "createManyAndReturn", "insert", "upsert"})
_EXITS = frozenset({"return_statement", "throw_statement", "break_statement", "continue_statement"})


def _iterated_callback(fn) -> bool:
    """``xs.map(fn)``, ``xs.forEach(fn)``, ``xs.flatMap(fn)``: ``fn`` runs once per item."""
    parent, _ = up(fn)
    if parent is None or parent.type != "arguments" or parent.parent is None:
        return False
    target = parent.parent.child_by_field_name("function")
    prop = target.child_by_field_name("property") if target is not None and target.type == "member_expression" else None
    return prop is not None and prop.text.decode() in _ITERATORS


def _owner(call):
    """The function a write belongs to (per-item callbacks belong to their caller), and the
    repetition scopes between them, outermost first: loops, per-item callbacks, ``Promise.all``."""
    cur, reps = call.parent, []
    while cur is not None:
        if cur.type in _LOOPS:
            reps.append(cur.id)
        elif cur.type == "call_expression" and callee(cur) == "Promise.all":
            reps.append(cur.id)
        elif cur.type in FUNCTIONS:
            if not _iterated_callback(cur):
                return cur, tuple(reversed(reps))
            reps.append(cur.id)
        cur = cur.parent
    return None, tuple(reversed(reps))


def _aborts(flow: Flow, child, scope) -> bool:
    """A failed ``child`` rejects or throws out of ``scope`` (the transaction's function) before
    anything takes the failure, so the transaction waits for it and rolls back."""
    for r in flow.effect_routes(child, True):
        for step in r.steps:
            if step[0] == "fn" and step[1].id == scope.id:
                return True
            if is_stop(step):
                break
    return False


def _branches(node) -> dict:
    """For each ``if``, ``?:`` or ``switch`` above ``node``: which branch it is in."""
    out = {}
    child, cur = node, node.parent
    while cur is not None:
        if cur.type == "if_statement":
            cons, alt = cur.child_by_field_name("consequence"), cur.child_by_field_name("alternative")
            if cons is not None and cons.id == child.id:
                out[cur.id] = ("then", child)
            elif alt is not None and alt.id == child.id:
                out[cur.id] = ("else", child)
        elif cur.type == "ternary_expression":
            yes, no = cur.child_by_field_name("consequence"), cur.child_by_field_name("alternative")
            if yes is not None and yes.id == child.id:
                out[cur.id] = ("then", child)
            elif no is not None and no.id == child.id:
                out[cur.id] = ("else", child)
        elif cur.type in ("switch_case", "switch_default") and cur.parent is not None:
            out[cur.parent.id] = (cur.id, cur)
        child, cur = cur, cur.parent
    return out


def _ends(block) -> bool:
    """The block's last statement leaves it: ``return``, ``throw``, ``break``, ``continue``."""
    stmts = [n for n in block.named_children if n.type != "comment"]
    if not stmts:
        return False
    last = stmts[-1]
    if last.type == "statement_block":
        return _ends(last)
    return last.type in _EXITS


def _exclusive(a, b) -> bool:
    """``a`` and ``b`` cannot both run: different branches of one ``if`` or ``?:``, or
    ``switch`` cases where a case from the earlier one up to the later one does not fall through."""
    left, right = _branches(a), _branches(b)
    for key, (side, node) in left.items():
        if key not in right or right[key][0] == side:
            continue
        other = right[key][1]
        if node.type in ("switch_case", "switch_default"):
            first, last = (node, other) if node.start_byte < other.start_byte else (other, node)
            cases = [c for c in node.parent.named_children if first.start_byte <= c.start_byte < last.start_byte]
            if any(_ends(c) for c in cases):
                return True
            continue
        return True
    return False


def _left_before(parent, child) -> bool:
    """The block holding ``parent`` leaves the function (``return``/``throw``) before ``child`` can run.
    A ``catch`` or ``finally`` of a ``try`` around that block still runs."""
    cur = parent.parent
    while cur is not None and cur.type not in FUNCTIONS:
        if cur.type == "statement_block" and not (cur.start_byte <= child.start_byte < cur.end_byte):
            stmts = [n for n in cur.named_children if n.type != "comment" and n.start_byte > parent.end_byte]
            if any(n.type in ("return_statement", "throw_statement") for n in stmts) and not _after_try(cur, child):
                return True
        cur = cur.parent
    return False


def _after_try(block, child) -> bool:
    """``child`` sits in the ``catch`` or ``finally`` of a ``try`` whose body holds ``block``."""
    cur = block
    while cur.parent is not None and cur.parent.type not in FUNCTIONS:
        t = cur.parent
        if t.type == "try_statement" and t.child_by_field_name("body").id == cur.id:
            for part in (t.child_by_field_name("handler"), t.child_by_field_name("finalizer")):
                if part is not None and part.start_byte <= child.start_byte < part.end_byte:
                    return True
        cur = t
    return False


def _receiver(call, flow: Flow):
    """The binding that stores the call's result (``const doc = await ...``), and the names it binds."""
    cur = call
    while cur.parent is not None:
        p = cur.parent
        if p.type in ("await_expression", "parenthesized_expression", "non_null_expression", "member_expression", "call_expression"):
            cur = p
        elif p.type == "binary_expression" and p.child_by_field_name("operator").text in (b"??", b"||") and p.child_by_field_name("right").id == cur.id:
            cur = p  # `found ?? await prisma.doc.create(...)`
        elif p.type == "ternary_expression" and p.child_by_field_name("condition").id != cur.id:
            cur = p
        else:
            break
    parent = cur.parent
    # `doc ??= await prisma.doc.create(...)` is find-or-create too.
    nullish = parent is not None and parent.type == "augmented_assignment_expression" and parent.child_by_field_name("operator").text in (b"??=", b"||=")
    if parent is None or (parent.type not in ("variable_declarator", "assignment_expression") and not nullish):
        return set()
    target = parent.child_by_field_name("name") or parent.child_by_field_name("left")
    if target is None:
        return set()
    idents = [target] if target.type == "identifier" else pattern_names(target)
    return {b for b in (flow.binding(n) for n in idents) if b is not None}


def _always_after(node, parent) -> bool:
    """``node`` runs whenever the code after ``parent`` does: no branch, loop or function between them."""
    cur = node.parent
    conditional = FUNCTIONS | _LOOPS | {"if_statement", "else_clause", "switch_case", "switch_default", "ternary_expression", "catch_clause", "binary_expression"}
    while cur is not None and not (cur.start_byte <= parent.start_byte and parent.end_byte <= cur.end_byte):
        if cur.type in conditional:
            return False
        cur = cur.parent
    return True


def _reassigned(bound: set, flow: Flow, parent, child) -> bool:
    """A binding that holds the parent is assigned again on every path from ``parent`` to ``child``."""
    for b in bound:
        for ref in b.refs:
            up_ = ref.parent
            if up_ is None or up_.type != "assignment_expression" or up_.child_by_field_name("left").id != ref.id:
                continue
            if parent.end_byte <= up_.start_byte < child.start_byte and _always_after(up_, parent):
                return True
    return False


def _uses(node, bound: set, flow: Flow) -> bool:
    """``node`` reads a binding that holds the parent: not a parameter or another binding with that spelling."""
    return any(n.type in ("identifier", "shorthand_property_identifier") and flow.binding(n) in bound for n in [node, *walk(node)])


def _parent_then_children(root, flow: Flow, path: str, tool_id: str) -> Iterator[Finding]:
    writes: dict[int, tuple] = {}
    for call in walk(root):
        if call.type != "call_expression":
            continue
        write = write_of(call, flow)
        if write is None:
            continue
        owner, reps = _owner(call)
        if owner is not None:
            writes.setdefault(owner.id, (owner, []))[1].append((call, write, reps))
    for owner, calls in writes.values():
        calls.sort(key=lambda c: c[0].start_byte)
        for parent, (model, op), reps in calls:
            if op not in _PARENT_OPS:
                continue
            bound = _receiver(parent, flow)
            if not bound:
                continue
            scope = flow.tx_scope(parent)
            kid = next(
                (
                    (c, w) for c, w, kid_reps in calls
                    if c.start_byte > parent.end_byte and w[1] in _CHILD_OPS and w[0] != model
                    and len(kid_reps) > len(reps) and kid_reps[: len(reps)] == reps
                    and _uses(query(c), bound, flow)
                    and not _reassigned(bound, flow, parent, c)
                    and not _exclusive(parent, c) and not _left_before(parent, c)
                    and not (scope is not None and _aborts(flow, c, scope))
                ),
                None,
            )
            if kid is None:
                continue
            child, (kid_model, kid_op) = kid
            yield Finding(
                path, parent.start_point.row + 1, parent.end_point.row + 1, parent.start_point.column + 1, PARENT,
                f"`{model}.{op}`, then `{kid_model}.{kid_op}` once per item (line {child.start_point.row + 1}), outside a "
                f"transaction: when a child write fails the `{model}` row stays without its children; "
                f"wrap them in a transaction or use a nested create",
                "warning", tool_id,
            )


# -- silent-catch-effect -------------------------------------------------------

_REQ = frozenset({b"req", b"request"})
_RES = frozenset({b"res", b"reply", b"response"})


def _param_names(fn) -> list[bytes]:
    params = fn.child_by_field_name("parameters") or fn.child_by_field_name("parameter")
    if params is None:
        return []
    if params.type == "identifier":
        return [params.text]
    out = []
    for p in params.named_children:
        pattern = p.child_by_field_name("pattern") or p
        out.append(pattern.text if pattern.type == "identifier" else b"")
    return out


def _no_response(statement) -> Optional[bytes]:
    """In a ``(req, res)`` handler that answers only inside ``statement``'s ``try`` block: the response
    name. An answer (``res.*`` or ``next()``) in its ``finally``, after it, or before it on every path
    that reaches it may answer the request."""
    fn = function_of(statement)
    if fn is None or fn.type == "program":
        return None
    names = _param_names(fn)
    res = next((n for n in names if n in _RES), None)
    if res is None or not any(n in _REQ for n in names):
        return None
    answers = {res, b"next"} if b"next" in names else {res}
    block = statement.child_by_field_name("body") if statement.type == "try_statement" else statement
    for n in walk(fn):
        if n.type != "call_expression" or block.start_byte <= n.start_byte < block.end_byte:
            continue
        target = n.child_by_field_name("function")
        h = target
        while h is not None and h.type in ("member_expression", "call_expression"):
            h = h.child_by_field_name("object") or h.child_by_field_name("function")
        if h is None or h.text not in answers:
            continue
        if n.start_byte >= block.end_byte or dominates(n, statement):
            return None  # a response or a `next()` handoff may answer the request
    return res


def _quiet_after(node, comments: dict[int, list], lines: list[bytes]) -> bool:
    """No comment on the rest of the line after ``node`` (``catch {} // ignore`` explains itself),
    and no best-effort note on the next line that ends the block (a note followed by code is about that code)."""
    row = node.end_point.row
    if any(c.start_point.column >= node.end_point.column for c in comments.get(row, [])):
        return False
    for c in comments.get(row + 1, []):
        if lines[row + 1][: c.start_point.column].strip() or not _BEST_EFFORT.search(c.text.decode("utf-8", "ignore")):
            continue
        after = c.next_named_sibling
        while after is not None and after.type == "comment":
            after = after.next_named_sibling
        if after is None:
            return False
    return True


def _in_cleanup(node) -> bool:
    """Inside a ``finally``, or a ``catch`` that rethrows: cleanup after a failure that is already
    on its way out. A ``catch`` that does not rethrow is a fallback, not cleanup."""
    cur = node.parent
    while cur is not None and cur.type not in FUNCTIONS:
        if cur.type == "finally_clause":
            return True
        if cur.type == "catch_clause":
            body, fn = cur.child_by_field_name("body"), function_of(cur)
            return body is not None and fn is not None and rethrows(body, fn)
        cur = cur.parent
    return False


def _discarded(call) -> bool:
    """The value of ``call`` is thrown away: the whole of an expression statement, maybe awaited."""
    cur = call
    while True:
        parent, _ = up(cur)
        if parent is not None and parent.type in ("await_expression", "unary_expression") and not (parent.type == "unary_expression" and not parent.text.startswith(b"void")):
            cur = parent
            continue
        return parent is not None and parent.type == "expression_statement"


def _silent(root, flow: Flow, effects, path: str, lines: list[bytes], tool_id: str) -> Iterator[Finding]:
    comments: dict[int, list] = {}
    for c in walk(root):
        if c.type == "comment":
            comments.setdefault(c.start_point.row, []).append(c)
    for node in walk(root):
        hidden, statement = [], None
        if node.type == "catch_clause":
            body = node.child_by_field_name("body")
            if body is None or body.named_children or not _quiet_after(body, comments, lines):
                continue
            statement, at = node.parent, node
            # The rejections that land in this catch, with nothing before it taking them.
            hidden = [
                label for call, label in effects
                if any(r.end == "try" and r.node.id == statement.id and first_stop(r) is None for r in flow.effect_routes(call, write_of(call, flow) is not None))
            ]
        elif node.type == "call_expression":
            target = node.child_by_field_name("function")
            prop = target.child_by_field_name("property") if target is not None and target.type == "member_expression" else None
            if prop is None or prop.text != b"catch" or flow.verdict(handler_of(node)) != "swallows":
                continue
            if not _discarded(node) or not _quiet_after(node, comments, lines):
                continue
            args = node.child_by_field_name("arguments")
            if args is None or not args.named_children or b"/" in args.text:
                continue
            statement, at = _enclosing_statement(node), node
            hidden = [
                label for call, label in effects
                if any((stop := first_stop(r)) is not None and stop[1].id == node.id for r in flow.effect_routes(call, write_of(call, flow) is not None))
            ]
        if not hidden or statement is None or _in_cleanup(at):
            continue
        message = f"empty catch hides a failed {_shown(hidden)}: nothing is logged, shown or returned"
        res = _no_response(statement)
        if res is not None:
            message += f", and the handler sends no response through `{res.decode()}`, so the request hangs"
        yield Finding(
            path, at.start_point.row + 1, at.end_point.row + 1, at.start_point.column + 1, SILENT,
            f"{message}; log or rethrow it, or say in a comment why the failure is safe to ignore",
            "warning", tool_id,
        )


def check_source(path: str, source: bytes, tool_id: str) -> list[Finding]:
    if b"allSettled" not in source and b"create" not in source and b"insert" not in source and b"catch" not in source:
        return []
    root = _parser(path).parse(source).root_node
    lines = source.split(b"\n")
    flow = Flow(root)
    effects = _effects(root, flow)
    findings = [
        *_settled(root, flow, effects, path, lines, tool_id),
        *_parent_then_children(root, flow, path, tool_id),
        *_silent(root, flow, effects, path, lines, tool_id),
    ]
    findings.sort(key=lambda f: (f.line, f.column, f.rule))
    return findings


class EffectsTool(Tool):
    rules = RULES

    def __init__(self, root: Path, files: Optional[list[str]] = None) -> None:
        super().__init__(
            id="srcly-effects",
            tool="srcly-effects",
            label="srcly effect rules",
            source="srcly defaults",
            root=root,
            extensions=(".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"),
            timeout=timeout_for("srcly-effects"),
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
