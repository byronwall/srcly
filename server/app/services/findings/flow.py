"""One bounded promise-flow pass per file, shared by the effect rules and await-in-loop.

The pass does three jobs on a tree-sitter tree:

- ``Scopes`` resolves each identifier to its lexical binding: block scopes,
  hoisted ``var`` and function names, parameters and patterns, ``catch`` and
  loop variables, imports. A name it cannot bind (a global) has no binding.
- ``Flow.routes(node)`` follows a promise, or a sync throw, from where it is
  made to where it ends. A route ends in a ``Promise.allSettled`` call
  (``settled``), in a ``try`` whose ``catch`` takes the throw (``try``), in a
  dropped value (``dropped``: an expression statement, ``void``, a ``forEach``
  callback, an awaited array), or where the pass loses it (``unknown``: passed
  to an unknown function, stored in an object, too deep). On the way it keeps
  the steps it passed: each ``.catch`` with what its handler does, each
  function it left, each ``await``, and each sibling use of a ``const`` alias
  that handles the failure first (``observed``).
- ``dominates(a, b)``: ``a`` runs on every path that reaches ``b``.
  ``tx_scope(call)``: the function whose transaction a write runs in.

A rule reads its answer from the routes. A route that ends in ``unknown``
connects nothing, so a rule reports nothing from it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterator, Optional

FUNCTIONS = frozenset({
    "arrow_function", "function_expression", "function", "function_declaration",
    "generator_function_declaration", "generator_function", "method_definition",
})
_TRANSPARENT = frozenset({"parenthesized_expression", "non_null_expression", "as_expression", "satisfies_expression"})
_PROMISE_METHODS = (b"then", b"catch", b"finally")
_LIMIT = 24  # steps through bindings and functions before a route is lost
_MAX_ROUTES = 64

# A transaction call: native (`prisma.$transaction`, `db.transaction`), a helper, or a database batch.
NATIVE_TX = re.compile(r"(?:\$transaction|\.transaction)$")
TX_CALL = re.compile(
    r"(?:\$transaction|\.transaction|[wW]ithTransaction|[aA]tomically|runInTransaction)$"
    r"|(?:^|\.)(?:prisma|db|database|defaultDb)\.batch$"
)
_TX_TYPE = re.compile(r"Transaction|\bTx\b")
_TX_NAME = re.compile(r"tx|trx")


def walk(node, stop=frozenset()) -> Iterator:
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


def up(node):
    """The parent of ``node``, skipping parentheses, ``!`` and casts, with the child it came from."""
    cur = node
    while cur.parent is not None and cur.parent.type in _TRANSPARENT:
        cur = cur.parent
    return cur.parent, cur


def function_of(node):
    cur = node.parent
    while cur is not None and cur.type not in FUNCTIONS and cur.type != "program":
        cur = cur.parent
    return cur


def is_async(fn) -> bool:
    return any(c.type == "async" for c in fn.children)


def method_call(node, names=_PROMISE_METHODS):
    """``node.<name>(...)`` for one of ``names``: (the call, the name), else (None, None)."""
    parent, child = up(node)
    if parent is None or parent.type != "member_expression":
        return None, None
    obj, prop = parent.child_by_field_name("object"), parent.child_by_field_name("property")
    outer = parent.parent
    if obj is None or obj.id != child.id or prop is None or prop.text not in names:
        return None, None
    if outer is None or outer.type != "call_expression" or outer.child_by_field_name("function").id != parent.id:
        return None, None
    return outer, prop.text


def query(call):
    """The executable query a call starts: ``db.insert(t).values(row)``, up to any ``.then``/``.catch``/``.finally``."""
    cur = call
    while True:
        parent, child = up(cur)
        if parent is None or parent.type != "member_expression" or parent.child_by_field_name("object").id != child.id:
            return cur
        prop, outer = parent.child_by_field_name("property"), parent.parent
        if prop is None or prop.text in _PROMISE_METHODS or outer is None or outer.type != "call_expression":
            return cur
        cur = outer


def chain(call) -> list:
    """The query, then each ``.then``/``.catch``/``.finally`` call on it: ``fetch(u).catch(f)``."""
    out = [query(call)]
    while True:
        outer, _ = method_call(out[-1])
        if outer is None:
            return out
        out.append(outer)


def head(call):
    """The identifier a call's member path starts from: ``tx`` in ``tx.doc.create``."""
    node = call.child_by_field_name("function")
    while node is not None and node.type in ("member_expression", "call_expression", "non_null_expression", "parenthesized_expression"):
        node = node.child_by_field_name("object") or node.child_by_field_name("function") or (node.named_children[0] if node.named_children else None)
    return node if node is not None and node.type == "identifier" else None


def handler_of(call):
    """The handler a ``.catch(h)`` or ``.then(f, h)`` passes, or None."""
    fn = call.child_by_field_name("function")
    prop = fn.child_by_field_name("property") if fn is not None and fn.type == "member_expression" else None
    args = call.child_by_field_name("arguments")
    named = [a for a in (args.named_children if args is not None else []) if a.type != "comment"]
    if prop is not None and prop.text == b"catch":
        return named[0] if named else None
    if prop is not None and prop.text == b"then" and len(named) > 1:
        return named[1]
    return None


def own(node, fn) -> bool:
    """``node`` belongs to ``fn`` itself, not to a function nested in it."""
    return function_of(node) is not None and function_of(node).id == fn.id


def rethrows(block, fn) -> bool:
    """A ``throw`` or ``Promise.reject(...)`` in ``block`` that belongs to ``fn``."""
    for n in [block, *walk(block)]:
        if n.type == "throw_statement" and own(n, fn):
            return True
        if n.type == "call_expression" and callee(n) == "Promise.reject" and own(n, fn):
            return True
    return False


# -- scopes --------------------------------------------------------------------


@dataclass(eq=False)
class Binding:
    name: bytes
    node: object  # the identifier that binds the name
    decl: object  # the variable_declarator, parameter, catch clause, function or import
    kind: str  # const, let, var, param, catch, function, import
    fn: object  # the function or program that owns it
    whole: bool  # the name is the whole target, not part of a pattern
    refs: list


def pattern_names(p) -> list:
    """The identifiers a binding pattern binds: ``{ a, b: c, ...d }`` → ``a``, ``c``, ``d``."""
    if p is None:
        return []
    t = p.type
    if t in ("identifier", "shorthand_property_identifier_pattern"):
        return [p]
    if t in ("required_parameter", "optional_parameter"):
        return pattern_names(p.child_by_field_name("pattern"))
    if t == "pair_pattern":
        return pattern_names(p.child_by_field_name("value"))
    if t in ("object_assignment_pattern", "assignment_pattern"):
        return pattern_names(p.child_by_field_name("left"))
    if t in ("object_pattern", "array_pattern", "rest_pattern"):
        return [n for c in p.named_children for n in pattern_names(c)]
    return []


def _params(fn) -> list:
    params = fn.child_by_field_name("parameters") or fn.child_by_field_name("parameter")
    if params is None:
        return []
    return [params] if params.type == "identifier" else [p for p in params.named_children if p.type != "comment"]


def _unwrap(stmt):
    return stmt.child_by_field_name("declaration") or stmt if stmt.type == "export_statement" else stmt


class Scopes:
    """Every identifier's lexical binding, built in one walk of the file."""

    def __init__(self, root) -> None:
        self.of: dict[int, Binding] = {}
        self._binders: set[int] = set()
        self._build(root)

    def binding(self, ident) -> Optional[Binding]:
        return self.of.get(ident.id) if ident is not None else None

    def _declare(self, env: dict, names, decl, kind: str, fn, whole: bool) -> None:
        for n in names:
            b = Binding(n.text, n, decl, kind, fn, whole, [])
            env[n.text] = b
            self._binders.add(n.id)
            self.of[n.id] = b

    def _declarations(self, env: dict, stmts, fn) -> None:
        """Lexical names declared directly in a block: ``let``/``const``, function names, imports."""
        for raw in stmts:
            stmt = _unwrap(raw)
            if stmt.type == "lexical_declaration":
                kind = stmt.child_by_field_name("kind")
                self._declarator(env, stmt, kind.text.decode() if kind is not None else "let", fn)
            elif stmt.type in ("function_declaration", "generator_function_declaration"):
                name = stmt.child_by_field_name("name")
                if name is not None:
                    self._declare(env, [name], stmt, "function", fn, True)
            elif stmt.type == "import_statement":
                for n in walk(stmt):
                    if n.type == "import_specifier":
                        name = n.child_by_field_name("alias") or n.child_by_field_name("name")
                        if name is not None and name.type == "identifier":
                            self._declare(env, [name], n, "import", fn, True)
                    elif n.type in ("import_clause", "namespace_import"):
                        self._declare(env, [c for c in n.named_children if c.type == "identifier"], n, "import", fn, True)

    def _declarator(self, env: dict, stmt, kind: str, fn) -> None:
        for d in stmt.named_children:
            if d.type == "variable_declarator":
                target = d.child_by_field_name("name")
                self._declare(env, pattern_names(target), d, kind, fn, target is not None and target.type == "identifier")

    def _hoist_vars(self, env: dict, body, fn) -> None:
        for n in [body, *walk(body, FUNCTIONS)]:
            if n.type == "variable_declaration":
                self._declarator(env, n, "var", fn)

    def _build(self, root) -> None:
        top: dict = {}
        self._hoist_vars(top, root, root)
        self._declarations(top, root.named_children, root)
        stack = [(c, [top], root) for c in reversed(root.children)]
        while stack:
            node, envs, fn = stack.pop()
            t = node.type
            if t in ("identifier", "shorthand_property_identifier"):
                if node.id not in self._binders:
                    for env in reversed(envs):
                        b = env.get(node.text)
                        if b is not None:
                            self.of[node.id] = b
                            b.refs.append(node)
                            break
                continue
            inner, owner = envs, fn
            if t in FUNCTIONS:
                env: dict = {}
                owner = node
                if t in ("function_expression", "function", "generator_function"):
                    name = node.child_by_field_name("name")
                    if name is not None:
                        self._declare(env, [name], node, "function", node, True)
                for p in _params(node):
                    self._declare(env, pattern_names(p) if p.type != "identifier" else [p], p, "param", node, p.type == "identifier" or (p.child_by_field_name("pattern") is not None and p.child_by_field_name("pattern").type == "identifier"))
                body = node.child_by_field_name("body")
                if body is not None:
                    self._hoist_vars(env, body, node)
                    if body.type == "statement_block":
                        self._declarations(env, body.named_children, node)
                inner = [*envs, env]
            elif t in ("statement_block", "switch_body", "class_body") and not (node.parent is not None and node.parent.type in FUNCTIONS):
                env = {}
                stmts = [s for c in node.named_children for s in (c.named_children if c.type in ("switch_case", "switch_default") else [c])]
                self._declarations(env, stmts, fn)
                inner = [*envs, env]
            elif t == "for_statement":
                env = {}
                init = node.child_by_field_name("initializer")
                if init is not None and init.type == "lexical_declaration":
                    kind = init.child_by_field_name("kind")
                    self._declarator(env, init, kind.text.decode() if kind is not None else "let", fn)
                inner = [*envs, env]
            elif t == "for_in_statement":
                env = {}
                kind = node.child_by_field_name("kind")
                if kind is not None:
                    self._declare(env, pattern_names(node.child_by_field_name("left")), node, kind.text.decode(), fn, True)
                inner = [*envs, env]
            elif t == "catch_clause":
                env = {}
                param = node.child_by_field_name("parameter")
                self._declare(env, pattern_names(param), node, "catch", fn, param is not None and param.type == "identifier")
                inner = [*envs, env]
            for c in reversed(node.children):
                stack.append((c, inner, owner))
        for b in set(self.of.values()):
            b.refs.sort(key=lambda n: n.start_byte)


# -- dominance -----------------------------------------------------------------


def _conditional(node, child) -> bool:
    """Entering ``child`` from ``node`` may be skipped on some path."""
    t = node.type
    if t in FUNCTIONS or t in ("else_clause", "switch_case", "switch_default", "catch_clause"):
        return True
    if t == "if_statement":
        cond = node.child_by_field_name("condition")
        return cond is None or cond.id != child.id
    if t == "ternary_expression":
        cond = node.child_by_field_name("condition")
        return cond is None or cond.id != child.id
    if t == "binary_expression":
        op, right = node.child_by_field_name("operator"), node.child_by_field_name("right")
        return op is not None and op.text in (b"&&", b"||", b"??") and right is not None and right.id == child.id
    if t in ("for_statement", "for_in_statement", "while_statement"):
        body = node.child_by_field_name("body")
        return body is not None and body.id == child.id
    return False


def dominates(a, b) -> bool:
    """``a`` runs before ``b`` on every path that reaches ``b``, in one function."""
    if a.end_byte > b.start_byte:
        return False
    above_b = set()
    cur = b
    while cur is not None:
        above_b.add(cur.id)
        cur = cur.parent
    child, cur = a, a.parent
    while cur is not None and cur.id not in above_b:
        if _conditional(cur, child):
            return False
        child, cur = cur, cur.parent
    return cur is not None


# -- promise routes ------------------------------------------------------------


@dataclass(frozen=True)
class Route:
    end: str  # settled, try, dropped, unknown
    node: object  # the allSettled call or the try statement; None otherwise
    steps: tuple  # (kind, node, verdict): catch/observed/fn/await/rethrow


def is_stop(step) -> bool:
    """The step takes the failure: a ``.catch`` that logs or swallows it, or a handling alias.
    A handler that logs and rethrows (``logs-passes``) tells someone but passes the failure on."""
    return step[0] == "observed" or (step[0] == "catch" and step[2] in ("logs", "swallows"))


def first_stop(route: Route):
    """The first step that takes the failure, or None."""
    return next((step for step in route.steps if is_stop(step)), None)


# A call that only resets local state before a rethrow: ``cache.delete(k)``, ``setBusy(false)``.
_CLEANUP = re.compile(r"(?:^|\.)(?:(?:delete|clear|set|reset|remove|abort)(?:[A-Z]\w*)?)$")


def _told_and_passed(body, fn) -> bool:
    """A handler body that rethrows tells someone first: it makes a call that is not cleanup.
    An assignment, ``delete``, or a cache reset such as ``cache.delete(k)`` tells nobody."""
    if body.type != "statement_block":
        return False
    return any(
        n.type == "call_expression" and own(n, fn) and callee(n) != "Promise.reject" and not _CLEANUP.search(callee(n))
        for n in walk(body)
    )


class Flow:
    def __init__(self, root) -> None:
        self.root = root
        self.scopes = Scopes(root)
        self._memo: dict[tuple, list] = {}

    def binding(self, ident) -> Optional[Binding]:
        return self.scopes.binding(ident)

    # -- handlers --

    def verdict(self, handler) -> str:
        """What a promise handler does with the failure: ``logs``, ``swallows`` or ``passes`` it on."""
        if handler is None or handler.type in ("undefined", "null") or handler.text in (b"undefined", b"null", b"void 0"):
            return "passes"
        fn = handler
        if handler.type == "identifier":
            b = self.binding(handler)
            fn = None
            if b is not None and b.kind == "function":
                fn = b.decl
            elif b is not None and b.kind == "const" and b.whole:
                value = b.decl.child_by_field_name("value")
                fn = value if value is not None and value.type in FUNCTIONS else None
            if fn is None:
                return "logs"  # an outside function: assume it does something
        if fn.type not in FUNCTIONS:
            return "logs"
        body = fn.child_by_field_name("body")
        if body is None:
            return "swallows"
        if rethrows(body, fn):
            return "logs-passes" if _told_and_passed(body, fn) else "passes"
        if body.type == "statement_block":
            return "logs" if any(n.type != "comment" for n in body.named_children) else "swallows"
        if body.type == "call_expression" and callee(body) == "Promise.reject":
            return "passes"
        return "swallows" if body.text.strip(b"() ") in (b"null", b"undefined", b"{}", b"[]", b"false", b"void 0") else "logs"

    def try_verdict(self, try_stmt) -> str:
        handler = try_stmt.child_by_field_name("handler")
        body = handler.child_by_field_name("body") if handler is not None else None
        if body is None:
            return "passes"
        return "logs" if any(n.type != "comment" for n in body.named_children) else "swallows"

    def observes(self, ref) -> bool:
        """A use of an alias that handles the failure: ``job.catch(log)``, or ``await job`` in a ``try`` that logs."""
        links = chain(ref)
        for link in links[1:]:
            v = self.verdict(handler_of(link)) if handler_of(link) is not None or callee(link).endswith(".catch") else "passes"
            if v in ("logs", "logs-passes"):
                return True
            if v == "swallows":
                return False
        parent, child = up(links[-1])
        if parent is None or parent.type != "await_expression":
            return False
        try_stmt = self._catching_try(parent)
        return try_stmt is not None and self.try_verdict(try_stmt) == "logs"

    def _catching_try(self, node):
        cur = node
        while cur.parent is not None and cur.parent.type not in FUNCTIONS and cur.parent.type != "program":
            parent = cur.parent
            if parent.type == "try_statement" and parent.child_by_field_name("body").id == cur.id and parent.child_by_field_name("handler") is not None:
                return parent
            cur = parent
        return None

    # -- routes --

    def routes(self, node, mode: str = "promise") -> list[Route]:
        key = (node.id, mode)
        if key not in self._memo:
            out: list[Route] = []
            self._go(node, mode, (), out, 0)
            self._memo[key] = out
        return self._memo[key]

    def effect_routes(self, call, sync_ok: bool = False) -> list[Route]:
        """Routes of an effect call: from its query, as a promise. With ``sync_ok`` (a Drizzle
        write), a builder chain that ends in ``.run()``, ``.all()`` or ``.get()`` outside an async
        function is a sync query that throws in place. ``axios.get(u)`` is no builder chain."""
        top = query(call)
        if not sync_ok or top.id == call.id:
            return self.routes(top)
        fn = top.child_by_field_name("function")
        prop = fn.child_by_field_name("property") if fn is not None and fn.type == "member_expression" else None
        owner = function_of(top)
        if prop is not None and prop.text in (b"run", b"all", b"get") and owner is not None and owner.type in FUNCTIONS and not is_async(owner):
            return self.routes(top, "throw")
        return self.routes(top)

    def _end(self, out, end, node, steps) -> None:
        if len(out) < _MAX_ROUTES:
            out.append(Route(end, node, steps))

    def _go(self, node, mode: str, steps: tuple, out: list, depth: int) -> None:
        if depth > _LIMIT or len(out) >= _MAX_ROUTES:
            return self._end(out, "unknown", None, steps)
        if mode == "throw":
            return self._throw(node, steps, out, depth)
        cur = node
        while True:
            parent, child = up(cur)
            if parent is None:
                return self._end(out, "unknown", None, steps)
            t = parent.type
            if t == "ternary_expression" and parent.child_by_field_name("condition").id != child.id:
                cur = parent
                continue
            if t == "binary_expression" and parent.child_by_field_name("right").id == child.id and parent.child_by_field_name("operator").text in (b"&&", b"||", b"??"):
                cur = parent
                continue
            if t == "await_expression":
                if mode == "array":
                    return self._end(out, "dropped", parent, steps)  # awaiting an array does not wait for its promises
                return self._go(parent, "throw", (*steps, ("await", parent, None)), out, depth)
            if t == "member_expression":
                outer, name = method_call(cur)
                if outer is None or mode != "promise":
                    return self._end(out, "unknown", None, steps)
                if name == b"catch" or (name == b"then" and handler_of(outer) is not None):
                    steps = (*steps, ("catch", outer, self.verdict(handler_of(outer))))
                cur = outer
                continue
            if t == "return_statement":
                return self._leave(function_of(parent), mode, steps, out, depth)
            if t in FUNCTIONS and parent.child_by_field_name("body") is not None and parent.child_by_field_name("body").id == child.id:
                return self._leave(parent, mode, steps, out, depth)
            if t == "array":
                if mode != "promise":
                    return self._end(out, "unknown", None, steps)
                mode, cur = "array", parent
                continue
            if t == "spread_element" and mode == "array" and parent.parent is not None and parent.parent.type == "array":
                cur = parent.parent
                continue
            if t == "arguments" and parent.parent is not None and parent.parent.type in ("call_expression", "new_expression"):
                call = parent.parent
                name = callee(call)
                if name == "Promise.allSettled":
                    return self._end(out, "settled", call, steps)
                if name in ("Promise.all", "Promise.race", "Promise.any"):
                    mode, cur = "promise", call
                    continue
                if mode == "array" and NATIVE_TX.search(name):
                    mode, cur = "promise", call  # `$transaction([...])` runs and waits for each query
                    steps = (*steps, ("fn", call, None))
                    continue
                return self._end(out, "unknown", None, steps)
            if t == "variable_declarator" and parent.child_by_field_name("value") is not None and parent.child_by_field_name("value").id == child.id:
                name = parent.child_by_field_name("name")
                b = self.binding(name) if name is not None and name.type == "identifier" else None
                if b is None:
                    return self._end(out, "unknown", None, steps)
                return self._bound(b, b.refs, mode, steps, out, depth)
            if t in ("assignment_expression", "augmented_assignment_expression") and parent.child_by_field_name("right").id == child.id:
                # `p = fetch(u)` and `await (p ??= fetch(u))`: the promise goes to the name's later uses
                # and is also the expression's own value.
                left = parent.child_by_field_name("left")
                b = self.binding(left) if left is not None and left.type == "identifier" else None
                if b is not None:
                    self._bound(b, [r for r in b.refs if r.start_byte > parent.end_byte], mode, steps, out, depth)
                cur = parent
                continue
            if t == "expression_statement":
                return self._end(out, "dropped", parent, steps)
            if t == "unary_expression" and parent.text.startswith(b"void"):
                return self._end(out, "dropped", parent, steps)
            if t == "sequence_expression":
                if parent.named_children[-1].id != child.id:
                    return self._end(out, "dropped", parent, steps)
                cur = parent
                continue
            return self._end(out, "unknown", None, steps)

    def _bound(self, b: Binding, refs: list, mode: str, steps: tuple, out: list, depth: int) -> None:
        """A promise stored in a name: follow each use. A use that a handling use runs before is observed."""
        uses = [r for r in refs if not _written(r)]
        if not uses:
            return self._end(out, "dropped", b.decl, steps)
        handlers = [h for h in uses if self.observes(h)]
        for use in uses:
            seen = next((h for h in handlers if h.id != use.id and dominates(h, use)), None)
            self._go(use, mode, (*steps, ("observed", seen, None)) if seen is not None else steps, out, depth + 1)

    def _throw(self, node, steps: tuple, out: list, depth: int) -> None:
        """A sync throw at ``node``: to the ``try`` around it, or out of its function."""
        cur = node
        while True:
            parent = cur.parent
            if parent is None or parent.type == "program":
                return self._end(out, "unknown", None, steps)
            if parent.type in FUNCTIONS:
                return self._leave(parent, "throw", steps, out, depth)
            if parent.type == "try_statement" and parent.child_by_field_name("body").id == cur.id:
                handler = parent.child_by_field_name("handler")
                if handler is not None:
                    body = handler.child_by_field_name("body")
                    fn = function_of(parent)
                    if body is None or fn is None or not rethrows(body, fn):
                        return self._end(out, "try", parent, steps)
                    steps = (*steps, ("rethrow", parent, "logs-passes" if _told_and_passed(body, fn) else "passes"))
            cur = parent

    def _leave(self, fn, mode: str, steps: tuple, out: list, depth: int) -> None:
        """The failure leaves ``fn``: an async function rejects, a sync one throws or returns the promise."""
        if fn is None or fn.type not in FUNCTIONS:
            return self._end(out, "unknown", None, steps)
        steps = (*steps, ("fn", fn, None))
        if is_async(fn):
            if mode == "array":
                return self._end(out, "unknown", None, steps)
            mode = "promise"
        sites = self._fn_values(fn)
        if not sites:
            return self._end(out, "unknown", None, steps)
        for site in sites:
            self._call_site(site, mode, steps, out, depth + 1)

    def _fn_values(self, fn) -> list:
        """Where a function's value sits: the function itself, or each use of its name."""
        if fn.type in ("function_declaration", "generator_function_declaration"):
            b = self.binding(fn.child_by_field_name("name"))
            return list(b.refs) if b is not None else []
        if fn.type == "method_definition":
            return []
        parent, child = up(fn)
        if parent is not None and parent.type == "variable_declarator" and parent.child_by_field_name("value").id == child.id:
            b = self.binding(parent.child_by_field_name("name"))
            return list(b.refs) if b is not None else []
        return [fn]

    def _call_site(self, site, mode: str, steps: tuple, out: list, depth: int) -> None:
        parent, child = up(site)
        if parent is None:
            return self._end(out, "unknown", None, steps)
        if parent.type == "call_expression" and parent.child_by_field_name("function").id == child.id:
            return self._go(parent, mode, steps, out, depth)  # called in place, or by name
        if parent.type != "arguments" or parent.parent is None or parent.parent.type != "call_expression":
            return self._end(out, "unknown", None, steps)
        call = parent.parent
        target = call.child_by_field_name("function")
        prop = target.child_by_field_name("property") if target is not None and target.type == "member_expression" else None
        name = prop.text if prop is not None else b""
        if TX_CALL.search(callee(call)):
            return self._go(call, mode, steps, out, depth)
        if name in (b"map", b"flatMap"):
            return self._go(call, "array" if mode == "promise" else mode, steps, out, depth)
        if name in _PROMISE_METHODS:
            return self._go(call, "promise", steps, out, depth)
        if name in (b"forEach", b"filter", b"some", b"every", b"find", b"findIndex", b"reduce"):
            if mode == "throw":
                return self._go(call, "throw", steps, out, depth)
            return self._end(out, "dropped", call, steps)  # nobody waits for these callbacks' promises
        return self._end(out, "unknown", None, steps)

    # -- transactions --

    def tx_scope(self, call):
        """The function whose transaction a write runs in, or None.

        A write on a transaction client (see ``is_tx_client``) runs in the
        function that owns that client: the transaction callback, or a function
        that takes the caller's client. A helper callback (``withTransaction(async
        () => ...)``, ``db.batch``) holds every write in it. Inside a native
        callback, a write on the root client is outside the transaction.
        """
        b = self.binding(head(call))
        if b is not None and b.kind == "param" and self.is_tx_client(b):
            return b.fn
        cur = call.parent
        while cur is not None:
            if cur.type in FUNCTIONS:
                site = tx_call_of(cur)
                if site is not None and not NATIVE_TX.search(callee(site)):
                    return cur
            cur = cur.parent
        return None

    def is_tx_client(self, b: Binding) -> bool:
        """A parameter that holds a transaction client: the client a transaction call passes its
        callback, a parameter typed as one and nothing else (no union, no default, not optional),
        or an untyped parameter named ``tx``/``trx``. A delegate destructured from a transaction
        callback's client (``async ({ row: table }) => ...``) is one too. A local, a loop or catch
        variable, or another destructured name is not."""
        if b.kind != "param":
            return False
        params = _params(b.fn)
        first = tx_call_of(b.fn) is not None and params and params[0].id == b.decl.id
        if not b.whole:
            return bool(first) and _top_property(b.node, b.decl)
        if first:
            return True
        p = b.decl
        if p.type == "optional_parameter" or p.child_by_field_name("value") is not None:
            return False
        typ = p.child_by_field_name("type") if p.type != "identifier" else None
        if typ is not None:
            text = typ.text.decode("utf-8", "replace")
            return _TX_TYPE.search(text) is not None and "|" not in text
        return _TX_NAME.fullmatch(b.name.decode("utf-8", "replace")) is not None


def _top_property(ident, param) -> bool:
    """``ident`` is bound by a property of the parameter's own object pattern, not a nested one:
    ``row`` and ``table`` in ``{ row, user: table }``."""
    node = ident.parent if ident.parent is not None and ident.parent.type == "pair_pattern" else ident
    pattern = param.child_by_field_name("pattern") if param.type in ("required_parameter", "optional_parameter") else param
    return node.parent is not None and pattern is not None and node.parent.id == pattern.id and pattern.type == "object_pattern"


def tx_call_of(fn):
    """The transaction call that ``fn`` is the callback of, or None."""
    parent, _ = up(fn)
    call = parent.parent if parent is not None and parent.type == "arguments" else None
    return call if call is not None and call.type == "call_expression" and TX_CALL.search(callee(call)) else None


def _written(ident) -> bool:
    """The identifier is the target of an assignment, not a read."""
    parent = ident.parent
    return parent is not None and parent.type in ("assignment_expression", "augmented_assignment_expression") and parent.child_by_field_name("left").id == ident.id
