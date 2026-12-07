"""srcly's effect rules: writes and outside calls whose failure the code hides.

``settled-result-ignored``: ``Promise.allSettled(...)`` as a statement, and an
item writes to a database or calls an outside service. ``allSettled`` never
rejects, so when nothing reads its result a failed write is lost and the
caller answers "success". Left alone when every write or outside call in it
sits in its own ``try`` whose ``catch`` does something, or sits on a
``.catch(...)`` that does, or a comment marks the work as best effort.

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
RULES = (SETTLED,)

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


def effect(call) -> Optional[str]:
    """What a call does outside the process: ``write user.create``, ``call fetch``, or None.

    Only a plain member path names a client: ``stripe.x.create(d).catch`` is a
    promise method on a call result, not a second Stripe call.
    """
    text = callee(call)
    if "(" in text or "[" in text:
        return None
    m = _WRITE.search(text)
    if m:
        if m.group(1):
            return f"write {m.group(1)}.{m.group(2)}"
        if m.group(3):
            args = call.child_by_field_name("arguments")
            table = args.named_children[0].text.decode("utf-8", "replace") if args is not None and args.named_children else "?"
            return f"write {table}.{m.group(3)}"
        return "write raw SQL"
    if _EXTERNAL.search(text):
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
            if params is not None and any(n.type == "identifier" and n.text == name for n in [params, *_walk(params)]):
                return None
        if cur.type in _SCOPES or cur.type in ("for_statement", "for_in_statement"):
            found = None
            for stmt in cur.named_children:
                if stmt.type not in ("lexical_declaration", "variable_declaration") or stmt.start_byte > ident.start_byte:
                    continue
                for decl in stmt.named_children:
                    target = decl.child_by_field_name("name") if decl.type == "variable_declarator" else None
                    if target is not None and target.type == "identifier" and target.text == name:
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


def check_source(path: str, source: bytes, tool_id: str) -> list[Finding]:
    if b"allSettled" not in source:
        return []
    root = _parser(path).parse(source).root_node
    lines = source.split(b"\n")
    findings = list(_settled(root, path, lines, tool_id))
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
