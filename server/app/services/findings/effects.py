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
from app.services.findings.tools import Tool, ToolTimeout, timeout_for

SETTLED = "settled-result-ignored"
PARENT = "parent-then-children"
SILENT = "silent-catch-effect"
RULES = (SETTLED, PARENT, SILENT)

_FUNCTIONS = frozenset({
    "arrow_function", "function_expression", "function", "function_declaration",
    "generator_function_declaration", "method_definition",
})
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


def _walk(node, stop=frozenset()) -> Iterator:
    """Descendants of ``node``, not entering nodes whose type is in ``stop``."""
    stack = list(node.children)
    while stack:
        n = stack.pop()
        yield n
        if n.type not in stop:
            stack.extend(n.children)


def callee(call) -> str:
    """A call's callee as plain text: ``prisma?.user.create`` → ``prisma.user.create``."""
    fn = call.child_by_field_name("function")
    if fn is None:
        return ""
    return re.sub(r"\s+|!", "", fn.text.decode("utf-8", "replace")).replace("?.", ".")


def write_of(call) -> Optional[tuple[str, str]]:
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
        head = _head(call)
        if not m or head is None or not _tx_client(head):
            return None
    if m.group(1):
        return m.group(1), m.group(2)
    if m.group(3):
        args = call.child_by_field_name("arguments")
        table = args.named_children[0].text.decode("utf-8", "replace") if args is not None and args.named_children else "?"
        return table, m.group(3)
    return "raw SQL", "raw"


def effect(call) -> Optional[str]:
    """What a call does outside the process: ``write user.create``, ``call fetch``, or None."""
    write = write_of(call)
    if write is not None:
        return f"write {write[0]}.{write[1]}" if write[1] != "raw" else "write raw SQL"
    text = callee(call)
    if "(" not in text and "[" not in text and _EXTERNAL.search(text):
        return f"call {text}"
    return None


_TRANSPARENT = frozenset({"parenthesized_expression", "non_null_expression"})
_PROMISE_METHODS = (b"then", b"catch", b"finally")


def _up(node):
    """The parent of ``node``, skipping parentheses and ``!``, with the child it came from."""
    cur = node
    while cur.parent is not None and cur.parent.type in _TRANSPARENT:
        cur = cur.parent
    return cur.parent, cur


def _method_call(node, names=_PROMISE_METHODS):
    """``node.<name>(...)`` for one of ``names``: (the call, the name), else (None, None)."""
    parent, child = _up(node)
    if parent is None or parent.type != "member_expression":
        return None, None
    obj, prop = parent.child_by_field_name("object"), parent.child_by_field_name("property")
    outer = parent.parent
    if obj is None or obj.id != child.id or prop is None or prop.text not in names:
        return None, None
    if outer is None or outer.type != "call_expression":
        return None, None
    return outer, prop.text


def _query(call):
    """The executable query a call starts: ``db.insert(t).values(row)``, up to any ``.then``/``.catch``/``.finally``."""
    cur = call
    while True:
        parent, child = _up(cur)
        if parent is None or parent.type != "member_expression" or parent.child_by_field_name("object").id != child.id:
            return cur
        prop, outer = parent.child_by_field_name("property"), parent.parent
        if prop is None or prop.text in _PROMISE_METHODS or outer is None or outer.type != "call_expression":
            return cur
        cur = outer


def _chain(call) -> list:
    """The query, then each ``.then``/``.catch``/``.finally`` call on it: ``fetch(u).catch(f)``."""
    out = [_query(call)]
    while True:
        outer, _ = _method_call(out[-1])
        if outer is None:
            return out
        out.append(outer)


def _does_something(catch_call) -> bool:
    """``.catch(h)`` where ``h`` is not empty: not ``() => {}``, ``() => null`` or ``() => undefined``."""
    args = catch_call.child_by_field_name("arguments")
    handler = args.named_children[0] if args is not None and args.named_children else None
    if handler is None or handler.type in ("undefined", "null") or handler.text in (b"undefined", b"null"):
        return False
    if handler.type not in ("arrow_function", "function_expression", "function"):
        return True
    body = handler.child_by_field_name("body")
    if body is None:
        return False
    if body.type == "statement_block":
        return any(n.type != "comment" for n in body.named_children)
    return body.text.strip(b"() ") not in (b"null", b"undefined", b"{}", b"[]", b"false", b"void 0")


def _catches(chain) -> bool:
    for link in chain[1:]:
        fn = link.child_by_field_name("function")
        prop = fn.child_by_field_name("property") if fn is not None and fn.type == "member_expression" else None
        if prop is not None and prop.text == b"catch" and _does_something(link):
            return True
    return False


def _function_of(node):
    cur = node.parent
    while cur is not None and cur.type not in _FUNCTIONS and cur.type != "program":
        cur = cur.parent
    return cur


def _value_up(node):
    """The parent that takes ``node``'s value, through parentheses, ``!`` and either arm of ``?:``."""
    cur = node
    while True:
        parent, child = _up(cur)
        if parent is not None and parent.type == "ternary_expression" and child.id != parent.child_by_field_name("condition").id:
            cur = parent
            continue
        return parent, child


def _awaited(node) -> Optional[object]:
    """The ``await`` that takes ``node``'s value, else None."""
    parent, _ = _value_up(node)
    return parent if parent is not None and parent.type == "await_expression" else None


_SCOPES = frozenset({"statement_block", "program", "class_body", "switch_body"})


def resolve(ident) -> Optional[object]:
    """The nearest visible ``const``/``let``/``var`` declarator of an identifier, or None (a parameter, an import, unknown)."""
    name = ident.text
    cur = ident.parent
    while cur is not None:
        if cur.type in _FUNCTIONS:
            params = cur.child_by_field_name("parameters") or cur.child_by_field_name("parameter")
            if params is not None and any(
                n.type in ("identifier", "shorthand_property_identifier_pattern") and n.text == name for n in [params, *_walk(params)]
            ):
                return None
        if cur.type == "for_in_statement":
            left = cur.child_by_field_name("left")
            if left is not None and any(
                n.type in ("identifier", "shorthand_property_identifier_pattern") and n.text == name for n in [left, *_walk(left)]
            ):
                return None
        if cur.type in _SCOPES or cur.type in ("for_statement", "for_in_statement"):
            found = None
            for stmt in cur.named_children:
                if stmt.type not in ("lexical_declaration", "variable_declaration") or stmt.start_byte > ident.start_byte:
                    continue
                for decl in stmt.named_children:
                    target = decl.child_by_field_name("name") if decl.type == "variable_declarator" else None
                    if target is None:
                        continue
                    bound = [target] if target.type == "identifier" else [
                        n for n in _walk(target) if n.type in ("identifier", "shorthand_property_identifier_pattern")
                    ]
                    if any(n.text == name for n in bound):
                        found = decl
            if found is not None:
                return found
        cur = cur.parent
    return None


def _const_alias(node) -> Optional[object]:
    """``const job = <node>``: the declarator, when ``node`` is the whole initializer."""
    parent, _ = _up(node)
    if parent is None or parent.type != "variable_declarator":
        return None
    name, decl = parent.child_by_field_name("name"), parent.parent
    if name is None or name.type != "identifier" or decl is None or not decl.text.startswith(b"const"):
        return None
    return parent


_BRANCHING = frozenset({"if_statement", "ternary_expression", "switch_case", "switch_default", "catch_clause"})


def _always(node, scope) -> bool:
    """``node`` runs on every path through ``scope``: no ``if``, ``?:``, ``switch`` case, ``&&``/``||``/``??`` above it."""
    cur = node.parent
    while cur is not None and cur.id != scope.id:
        if cur.type in _BRANCHING:
            return False
        if cur.type == "binary_expression":
            op = cur.child_by_field_name("operator")
            if op is not None and op.text in (b"&&", b"||", b"??"):
                return False
        cur = cur.parent
    return True


def _in_handled_try(node) -> bool:
    """``node`` sits in a ``try`` block whose ``catch`` does something, in the same function."""
    cur = node
    while cur is not None and cur.type not in _FUNCTIONS and cur.type != "program":
        parent = cur.parent
        if parent is not None and parent.type == "try_statement" and cur.type == "statement_block":
            handler = parent.child_by_field_name("handler")
            body = handler.child_by_field_name("body") if handler is not None else None
            if body is not None and any(n.type != "comment" for n in body.named_children):
                return True
        cur = parent
    return False


def _handled(call) -> bool:
    """The call's rejection is handled by the item itself.

    A ``.catch(h)`` that does something, on the query or on a ``const`` alias
    of it that runs on every path; or an ``await`` of it inside a ``try`` whose
    ``catch`` does something, in the same function. ``return db.x()`` without
    ``await`` leaves the ``try`` before the promise rejects, so that ``try``
    does not count.
    """
    chain = _chain(call)
    if _catches(chain):
        return True
    top = chain[-1]
    held = _awaited(top)
    if held is not None:
        return _in_handled_try(held)
    alias = _const_alias(top)
    scope = _function_of(top)
    if alias is None or scope is None:
        return False
    for n in _walk(scope, _FUNCTIONS):
        if n.type != "identifier" or n.start_byte <= alias.end_byte or resolve(n) is None or resolve(n).id != alias.id:
            continue
        if not _always(n, scope):
            continue
        if _catches([n, *_chain(n)[1:]]):
            return True
        wait = _awaited(n)
        if wait is not None and _in_handled_try(wait):
            return True
    return False


def _invoked(fn) -> bool:
    """A function the batch runs: a callback passed to a call (``ids.map(fn)``), or one called in place."""
    parent, child = _up(fn)
    if parent is None:
        return False
    if parent.type == "arguments":
        return True
    return parent.type == "call_expression" and parent.child_by_field_name("function").id == child.id


_FEEDS = frozenset({"await_expression", "return_statement", "variable_declarator", "array", "arguments", "spread_element"})


def _feeds_item(top) -> bool:
    """Inside an item function, the promise can reach the item: awaited, returned, stored or passed on,
    also as the value side of ``&&``, ``||`` or ``??``. A detached ``void fetch(u)`` or bare
    ``fetch(u);`` cannot change the item's status."""
    parent, child = _value_up(top)
    while parent is not None and parent.type == "binary_expression" and parent.child_by_field_name("right").id == child.id:
        op = parent.child_by_field_name("operator")
        if op is None or op.text not in (b"&&", b"||", b"??"):
            break
        parent, child = _value_up(parent)
    if parent is None:
        return False
    if parent.type in _FEEDS:
        return True
    return parent.type == "arrow_function" and parent.child_by_field_name("body").id == child.id


def _in_memory(call) -> bool:
    """``db.delete(k)`` where ``db`` is a local ``new Map()``, object or array, not a database client."""
    head = call.child_by_field_name("function")
    while head is not None and head.type in ("member_expression", "non_null_expression"):
        head = head.child_by_field_name("object") or (head.named_children[0] if head.named_children else None)
    decl = resolve(head) if head is not None and head.type == "identifier" else None
    value = decl.child_by_field_name("value") if decl is not None else None
    if value is None:
        return False
    if value.type == "new_expression":
        ctor = value.child_by_field_name("constructor")
        return ctor is not None and ctor.text in (b"Map", b"Set", b"WeakMap", b"WeakSet")
    return value.type == "array"


def _items(node, root) -> Iterator:
    """Effect calls under ``node`` that make an item promise for the batch.

    A call inside a nested function counts when that function runs as a
    callback or in place and the call's promise can reach the item; a call
    awaited outside any function runs before the batch.
    """
    for call in [node, *_walk(node)]:
        if call.type != "call_expression" or not effect(call) or _in_memory(call):
            continue
        cur, in_fn = (call.parent if call.id != root.id else None), False
        ok = True
        while cur is not None and cur.id != root.id:
            if cur.type in _FUNCTIONS:
                if not _invoked(cur):
                    ok = False
                    break
                in_fn = True
            cur = cur.parent
        top = _chain(call)[-1]
        if ok and not in_fn and _awaited(top) is not None:
            ok = False
        if ok and in_fn and not _feeds_item(top):
            ok = False
        if ok:
            yield call


def _unread(call) -> Optional[object]:
    """The statement that throws the batch result away, or None when something may read it.

    Passes through ``await``, ``void``, parentheses, ``!``, a ``.finally(f)``,
    a ``.catch(f)`` (it passes the settled array on), a ``.then(f)`` whose
    ``f`` takes no parameter, and the left side of a comma.
    """
    cur = call
    while True:
        parent, child = _up(cur)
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
        outer, name = _method_call(cur)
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
    if body is not None and any(n.type == "identifier" and n.text == b"arguments" for n in _walk(body)):
        return False
    # `results => report(results)`: a bare arrow parameter is the identifier itself.
    names = [params] if params.type == "identifier" else [n for n in _walk(params) if n.type == "identifier"]
    if params.type != "identifier" and any(p.type != "required_parameter" or (p.child_by_field_name("pattern") or p).type != "identifier" for p in params.named_children):
        return False  # destructuring or a rest parameter reads the value
    used = {n.text for n in _walk(body) if n.type in ("identifier", "shorthand_property_identifier")} if body is not None else set()
    return not any(n.text in used for n in names)


def _enclosing_statement(node):
    cur = node
    while cur is not None and not cur.type.endswith("statement"):
        cur = cur.parent
    return cur


def _comment_near(stmt, source_lines: list[bytes]) -> bool:
    """A best-effort comment inside the statement, after it on its last line, or on the lines just above it."""
    if any(n.type == "comment" and _BEST_EFFORT.search(n.text.decode("utf-8", "replace")) for n in _walk(stmt)):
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


def _settled(root, path: str, lines: list[bytes], tool_id: str) -> Iterator[Finding]:
    for call in _walk(root):
        if call.type != "call_expression" or callee(call) != "Promise.allSettled":
            continue
        stmt = _unread(call)
        if stmt is None or _comment_near(stmt, lines):
            continue
        args = call.child_by_field_name("arguments")
        sources = [args]
        # `const jobs = urls.map(...); await Promise.allSettled(jobs)`: read that declaration's initializer too.
        names = [arg for arg in args.named_children if arg.type == "identifier"]
        names += [el for arg in args.named_children if arg.type == "array" for el in arg.named_children if el.type == "identifier"]
        for arg in names:
            decl = resolve(arg)
            value = decl.child_by_field_name("value") if decl is not None and decl.parent.text.startswith(b"const") else None
            if value is not None:
                sources.append(value)
        loose = [effect(n) for src in sources for n in _items(src, src) if not _handled(n)]
        if not loose:
            continue
        shown = ", ".join(f"`{w.split(' ', 1)[1]}`" for w in dict.fromkeys(loose))
        yield Finding(
            path, call.start_point.row + 1, call.end_point.row + 1, call.start_point.column + 1, SETTLED,
            f"Promise.allSettled result is never read, so a failed {shown} is lost and the caller sees success; "
            f"check each result's status, or use Promise.all",
            "warning", tool_id,
        )


# -- parent-then-children ------------------------------------------------------

_LOOPS = frozenset({"for_statement", "for_in_statement", "while_statement", "do_statement"})
_ITERATORS = frozenset({"map", "forEach", "flatMap"})
_TX_CALL = re.compile(r"(?:\$transaction|\.transaction|\.batch|[wW]ithTransaction|[aA]tomically|runInTransaction)$")
_TX_NAME = re.compile(r"^(?:tx|trx|transaction)$")
_PARENT_OPS = frozenset({"create", "insert"})
_CHILD_OPS = frozenset({"create", "createMany", "createManyAndReturn", "insert", "upsert"})
_EXITS = frozenset({"return_statement", "throw_statement", "break_statement", "continue_statement"})


def _iterated_callback(fn) -> bool:
    """``xs.map(fn)``, ``xs.forEach(fn)``, ``xs.flatMap(fn)``: ``fn`` runs once per item."""
    parent, _ = _up(fn)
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
        elif cur.type in _FUNCTIONS:
            if not _iterated_callback(cur):
                return cur, tuple(reversed(reps))
            reps.append(cur.id)
        cur = cur.parent
    return None, tuple(reversed(reps))


def _head(call):
    """The identifier a call's member path starts from: ``tx`` in ``tx.doc.create``."""
    head = call.child_by_field_name("function")
    while head is not None and head.type in ("member_expression", "call_expression", "non_null_expression", "parenthesized_expression"):
        head = head.child_by_field_name("object") or head.child_by_field_name("function") or (head.named_children[0] if head.named_children else None)
    return head if head is not None and head.type == "identifier" else None


_NATIVE_TX = re.compile(r"(?:\$transaction|\.transaction)$")


def _tx_callback(tx_call):
    """The function passed to a transaction call, if any: ``$transaction(async (tx) => ...)``."""
    args = tx_call.child_by_field_name("arguments")
    return next((a for a in (args.named_children if args is not None else []) if a.type in _FUNCTIONS), None)


def _tx_client(ident) -> bool:
    """``ident`` is the client parameter of a transaction callback: ``t`` in ``db.transaction(async (t) => ...)``."""
    cur = ident.parent
    while cur is not None:
        if cur.type in _FUNCTIONS and ident.text in _params(cur):
            parent, _ = _up(cur)
            outer = parent.parent if parent is not None and parent.type == "arguments" else None
            return outer is not None and _TX_CALL.search(callee(outer)) is not None
        cur = cur.parent
    return False


def _transaction(call) -> Optional[int]:
    """The transaction a write runs in, as a node id, or None.

    Inside a native interactive transaction (``$transaction(async (tx) => ...)``,
    ``db.transaction(async (t) => ...)``) a write counts only when it uses that
    callback's client, at any depth. A helper (``withTransaction(async () =>
    ...)``, ``.batch``) and the array form (``$transaction([...])``,
    ``$transaction(xs.map(...))``) wrap every write in them. A ``tx``/``trx``
    parameter of an enclosing function is the caller's transaction. A write in
    a ``forEach`` callback is not awaited, so it can outlive the transaction.
    """
    head = _head(call)
    cur = call.parent
    while cur is not None:
        if cur.type in _FUNCTIONS:
            parent, _ = _up(cur)
            outer = parent.parent if parent is not None and parent.type == "arguments" else None
            target = outer.child_by_field_name("function") if outer is not None else None
            prop = target.child_by_field_name("property") if target is not None and target.type == "member_expression" else None
            if prop is not None and prop.text == b"forEach":
                return None
            if head is not None and _TX_NAME.match(head.text.decode()) and head.text in _params(cur):
                return cur.id
        if cur.type == "call_expression" and _TX_CALL.search(callee(cur)):
            cb = _tx_callback(cur)
            if cb is None or not (cb.start_byte <= call.start_byte < cb.end_byte):
                return cur.id  # the array form
            params = [p for p in _params(cb) if p]
            if not params:
                return None if _NATIVE_TX.search(callee(cur)) else cur.id
            return cur.id if head is not None and head.text in params else None
        cur = cur.parent
    return None


def _params(fn) -> list[bytes]:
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
    ``switch`` cases where the earlier one does not fall through."""
    left, right = _branches(a), _branches(b)
    for key, (side, node) in left.items():
        if key not in right or right[key][0] == side:
            continue
        other = right[key][1]
        if node.type in ("switch_case", "switch_default"):
            first = node if node.start_byte < other.start_byte else other
            if _ends(first):
                return True
            continue
        return True
    return False


def _left_before(parent, child) -> bool:
    """The block holding ``parent`` leaves the function (``return``/``throw``) before ``child`` can run."""
    cur = parent.parent
    while cur is not None and cur.type not in _FUNCTIONS:
        if cur.type == "statement_block" and not (cur.start_byte <= child.start_byte < cur.end_byte):
            stmts = [n for n in cur.named_children if n.type != "comment" and n.start_byte > parent.end_byte]
            if any(n.type in ("return_statement", "throw_statement") for n in stmts):
                return True
        cur = cur.parent
    return False


def _receiver(call):
    """The declarator or assignment that stores the call's result: ``const doc = await ...``."""
    cur = call
    while cur.parent is not None:
        up = cur.parent
        if up.type in ("await_expression", "parenthesized_expression", "non_null_expression", "member_expression", "call_expression"):
            cur = up
        elif up.type == "binary_expression" and up.child_by_field_name("operator").text in (b"??", b"||") and up.child_by_field_name("right").id == cur.id:
            cur = up  # `found ?? await prisma.doc.create(...)`
        elif up.type == "ternary_expression" and up.child_by_field_name("condition").id != cur.id:
            cur = up
        else:
            break
    parent = cur.parent
    # `doc ??= await prisma.doc.create(...)` is find-or-create too.
    nullish = parent is not None and parent.type == "augmented_assignment_expression" and parent.child_by_field_name("operator").text in (b"??=", b"||=")
    if parent is None or (parent.type not in ("variable_declarator", "assignment_expression") and not nullish):
        return None, set()
    target = parent.child_by_field_name("name") or parent.child_by_field_name("left")
    if target is None:
        return None, set()
    names = {n.text for n in [target, *_walk(target)] if n.type in ("identifier", "shorthand_property_identifier_pattern")}
    if parent.type == "variable_declarator":
        return parent, names
    # `doc = await prisma.doc.create(...)` stores into a `let` declared earlier.
    first = target if target.type == "identifier" else None
    return (resolve(first) if first is not None else None), names


_CONDITIONAL = frozenset({
    "if_statement", "else_clause", "switch_case", "switch_default", "ternary_expression", "catch_clause",
    "for_statement", "for_in_statement", "while_statement", "do_statement", "binary_expression",
    "arrow_function", "function_expression", "function_declaration", "method_definition",
})


def _always_after(node, parent) -> bool:
    """``node`` runs whenever the code after ``parent`` does: no branch, loop or function between them."""
    cur = node.parent
    while cur is not None and not (cur.start_byte <= parent.start_byte and parent.end_byte <= cur.end_byte):
        if cur.type in _CONDITIONAL:
            return False
        cur = cur.parent
    return True


def _reassigned(names: set[bytes], decl, scope, parent, child) -> bool:
    """The same binding as ``decl`` is assigned again on every path from ``parent`` to ``child``."""
    for n in _walk(scope):
        if n.type == "assignment_expression" and parent.end_byte <= n.start_byte < child.start_byte:
            left = n.child_by_field_name("left")
            if left is None or left.type != "identifier" or left.text not in names or not _always_after(n, parent):
                continue
            found = resolve(left)
            if decl is None or found is None or found.id == decl.id:
                return True
    return False


def _uses(node, decl, names: set[bytes]) -> bool:
    """``node`` reads a name bound to ``decl``: not a parameter or another declaration with that spelling."""
    for n in [node, *_walk(node)]:
        if n.type in ("identifier", "shorthand_property_identifier") and n.text in names:
            found = resolve(n)
            if decl is not None and found is not None and found.id == decl.id:
                return True
    return False


def _parent_then_children(root, path: str, tool_id: str) -> Iterator[Finding]:
    writes: dict[int, tuple] = {}
    for call in _walk(root):
        if call.type != "call_expression":
            continue
        write = write_of(call)
        if write is None:
            continue
        owner, reps = _owner(call)
        if owner is not None:
            writes.setdefault(owner.id, (owner, []))[1].append((call, write, reps, _transaction(call)))
    for owner, calls in writes.values():
        calls.sort(key=lambda c: c[0].start_byte)
        for parent, (model, op), reps, tx in calls:
            if op not in _PARENT_OPS:
                continue
            decl, names = _receiver(parent)
            if not names:
                continue
            kid = next(
                (
                    (c, w) for c, w, kid_reps, kid_tx in calls
                    if c.start_byte > parent.end_byte and w[1] in _CHILD_OPS and w[0] != model
                    and len(kid_reps) > len(reps) and kid_reps[: len(reps)] == reps
                    and (tx is None or tx != kid_tx)
                    and _uses(_query(c), decl, names)
                    and not _reassigned(names, decl, owner, parent, c)
                    and not _exclusive(parent, c) and not _left_before(parent, c)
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


_PROPAGATING = frozenset({"map", "flatMap", "then"})


def _propagating_callback(fn) -> bool:
    """A callback whose promise its caller passes on: ``xs.map(fn)`` (to ``Promise.all``), ``p.then(fn)``.
    Not ``forEach``, whose callbacks nobody waits for."""
    parent, child = _up(fn)
    if parent is None:
        return False
    if parent.type == "call_expression" and parent.child_by_field_name("function").id == child.id:
        return True  # called in place
    if parent.type != "arguments" or parent.parent is None:
        return False
    target = parent.parent.child_by_field_name("function")
    if target is not None and _NATIVE_TX.search(target.text.decode("utf-8", "ignore")):
        return True  # `prisma.$transaction(async (tx) => ...)` rejects with its callback
    prop = target.child_by_field_name("property") if target is not None and target.type == "member_expression" else None
    return prop is not None and prop.text.decode() in _PROPAGATING


def _passes_on(handler) -> bool:
    """A ``.catch`` handler that rejects again: a ``throw`` in its own body, or ``Promise.reject(...)``.
    A missing or non-function handler passes the rejection through too."""
    if handler is None or handler.type not in _FUNCTIONS:
        return True
    for n in _walk(handler):
        if n.type == "throw_statement" and _function_of(n).id == handler.id:
            return True
        if n.type == "call_expression" and n.child_by_field_name("function").text == b"Promise.reject" and _function_of(n).id == handler.id:
            return True
    return False


def _consumed(chain) -> bool:
    """A ``.catch`` on the promise takes its rejection, unless the handler rejects again."""
    for link in chain[1:]:
        fn = link.child_by_field_name("function")
        prop = fn.child_by_field_name("property") if fn is not None and fn.type == "member_expression" else None
        args = link.child_by_field_name("arguments")
        handler = args.named_children[0] if args is not None and args.named_children else None
        if prop is not None and prop.text == b"catch" and not _passes_on(handler):
            return True
    return False


def _reaches_catch(call, block) -> bool:
    """A rejection of ``call`` reaches the ``catch`` of the ``try`` whose block is ``block``.

    The promise must be awaited inside the block. Inside a callback it must be
    awaited or returned, and the callback's promise passed on (``map``,
    ``then``, called in place) and awaited in turn. A detached ``void fetch()``,
    a ``return fetch()`` without ``await``, a ``forEach`` callback, or a promise
    with its own ``.catch`` never reaches it.
    """
    chain = _chain(call)
    if _consumed(chain):
        return False
    node, awaited = chain[-1], False
    while node is not None and node.id != block.id:
        parent, child = _value_up(node)
        if parent is None:
            return False
        if parent.type == "arguments" and parent.parent is not None and parent.parent.type == "call_expression":
            # `Promise.allSettled([...])` turns a rejection into a result.
            if b"allSettled" in (parent.parent.child_by_field_name("function") or parent).text:
                return False
        if parent.type == "await_expression":
            awaited = True
        elif parent.type in _FUNCTIONS:
            # The promise leaves this function only if awaited in it or returned from it.
            body = parent.child_by_field_name("body")
            if not (awaited or (body is not None and body.id == child.id)):
                return False
            if not _propagating_callback(parent):
                return False
            awaited = False
        elif parent.type == "return_statement" and not awaited:
            # `return await p` rejects here; `return p` hands the promise to the caller.
            fn = _function_of(parent)
            if fn is None or fn.type == "program" or not _propagating_callback(fn):
                return False
            parent, awaited = fn, False
        elif parent.type in ("expression_statement", "variable_declarator") and not awaited:
            return False
        node = parent
    return awaited


def _guarded(block) -> list[str]:
    """Effects whose rejection the ``try`` block's ``catch`` receives."""
    return [effect(call) for call in _walk(block) if call.type == "call_expression" and effect(call) and _reaches_catch(call, block)]


def _no_response(statement) -> Optional[bytes]:
    """In a ``(req, res)`` handler that calls ``res.*`` only inside ``statement``'s ``try`` block: the
    response name. A response before the ``try``, in its ``finally`` or after it may answer the request."""
    fn = _function_of(statement)
    if fn is None or fn.type == "program":
        return None
    names = _params(fn)
    res = next((n for n in names if n in _RES), None)
    if res is None or not any(n in _REQ for n in names):
        return None
    answers = {res, b"next"} if b"next" in names else {res}
    block = statement.child_by_field_name("body") if statement.type == "try_statement" else statement
    for n in _walk(fn):
        if n.type == "call_expression" and not (block.start_byte <= n.start_byte < block.end_byte):
            target = n.child_by_field_name("function")
            head = target
            while head is not None and head.type in ("member_expression", "call_expression"):
                head = head.child_by_field_name("object") or head.child_by_field_name("function")
            if head is not None and head.text in answers:
                return None  # a response or a `next()` handoff may answer the request
    return res


def _quiet_after(node, comments: dict[int, list], lines: list[bytes]) -> bool:
    """No comment on the rest of the line after ``node`` (``catch {} // ignore`` explains itself),
    and no best-effort note on the next line."""
    row = node.end_point.row
    if any(c.start_point.column >= node.end_point.column for c in comments.get(row, [])):
        return False
    after = comments.get(row + 1, [])
    return not any(not lines[row + 1][: c.start_point.column].strip() and _BEST_EFFORT.search(c.text.decode("utf-8", "ignore")) for c in after)


def _in_cleanup(node) -> bool:
    """Inside a ``catch`` or ``finally`` block: cleanup after a failure that is already on its way out."""
    cur = node.parent
    while cur is not None and cur.type not in _FUNCTIONS:
        if cur.type in ("catch_clause", "finally_clause"):
            return True
        cur = cur.parent
    return False


def _discarded(call) -> bool:
    """The value of ``call`` is thrown away: the whole of an expression statement, maybe awaited."""
    cur = call
    while True:
        parent, _ = _up(cur)
        if parent is not None and parent.type in ("await_expression", "unary_expression") and not (parent.type == "unary_expression" and not parent.text.startswith(b"void")):
            cur = parent
            continue
        return parent is not None and parent.type == "expression_statement"


def _silent(root, path: str, lines: list[bytes], tool_id: str) -> Iterator[Finding]:
    comments: dict[int, list] = {}
    for c in _walk(root):
        if c.type == "comment":
            comments.setdefault(c.start_point.row, []).append(c)
    for node in _walk(root):
        hidden, statement = [], None
        if node.type == "catch_clause":
            body = node.child_by_field_name("body")
            if body is None or body.named_children or not _quiet_after(body, comments, lines):
                continue
            block = node.parent.child_by_field_name("body") if node.parent is not None else None
            hidden = _guarded(block) if block is not None else []
            statement, at = node.parent, node
        elif node.type == "call_expression":
            target = node.child_by_field_name("function")
            prop = target.child_by_field_name("property") if target is not None and target.type == "member_expression" else None
            if prop is None or prop.text != b"catch" or _does_something(node) or not _quiet_after(node, comments, lines):
                continue
            if not _discarded(node):
                continue
            args = node.child_by_field_name("arguments")
            if args is None or not args.named_children or b"/" in args.text:
                continue
            receiver = target.child_by_field_name("object")
            hidden = [w for c in [receiver, *_walk(receiver)] if c.type == "call_expression" for w in [effect(c)] if w]
            statement, at = _enclosing_statement(node), node
        if not hidden or statement is None or _in_cleanup(at):
            continue
        shown = ", ".join(f"`{w.split(' ', 1)[1]}`" for w in dict.fromkeys(hidden))
        message = f"empty catch hides a failed {shown}: nothing is logged, shown or returned"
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
    findings = [
        *_settled(root, path, lines, tool_id),
        *_parent_then_children(root, path, tool_id),
        *_silent(root, path, lines, tool_id),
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
