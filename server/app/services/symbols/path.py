"""``srcly path``: what an MCP tool (or any function) reaches, and the call chains a question is about.

An agent knows the tool name and its question before it has read any code, so those are the only
inputs. The entry is the function named, or the registration call that holds the quoted tool name
(``tools.write("notes_create", {...}, async (input) => ...)``): the calls made between the name and
the end of that call are the handler's first hop, whether the handler is a named function or an
inline arrow. The chains are static and shortest-first, so they can skip the branch a real input
takes; the output says so.
"""

import math
import re
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.services.symbols.flows import CallGraph
from app.services.symbols.index import SymbolIndex
from app.services.symbols.refs import match

ENTRY = "\0entry"  # the registration span, when the entry is a tool name
EXCERPT = 15  # lines of the last function in a chain
TOP = 2  # chains printed for a question

# Words that say who asks or how, not what the code does: "what does the agent get back".
STOP = set(
    """a an and are as at be by call called caller calls do does each for from get gets happen happens
    how in is it its mcp no not of on or return returns server that the this to tool tools was what
    when which with agent agents""".split()
)


def words(text: str) -> List[str]:
    """Lowercase words of ``text``, identifiers split at camelCase and ``_``, a plural ``s`` dropped."""
    out = []
    for part in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", text):
        w = part.lower()
        if len(w) > 3 and w.endswith("s"):
            w = w[:-1]
        if len(w) > 1 and w not in STOP:
            out.append(w)
    return out


class Source:
    """Source lines read once per file."""

    def __init__(self, root: Path):
        self.root = root
        self._lines: Dict[str, List[str]] = {}

    def lines(self, file: str) -> List[str]:
        if file not in self._lines:
            try:
                self._lines[file] = (self.root / file).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                self._lines[file] = []
        return self._lines[file]

    def show(self, file: str, a: int, b: int) -> str:
        text = self.lines(file)
        return "\n".join(f"{i:5d}  {text[i - 1]}" for i in range(max(a, 1), min(b, len(text)) + 1))


FUNCS = {"arrow_function", "function_expression", "function", "lambda"}
CALLS = {"call_expression", "call"}
STRINGS = {"string", "template_string"}


def _parse(file: str, text: str):
    from tree_sitter import Parser

    if file.endswith(".py"):
        from app.services.python.python_analysis import PYTHON_LANGUAGE as lang
    else:
        from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE

        lang = TSX_LANGUAGE if file.endswith((".tsx", ".jsx", ".js", ".mjs", ".cjs")) else TYPESCRIPT_LANGUAGE
    return Parser(lang).parse(text.encode("utf-8")).root_node


def _walk(node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


def _lines(node) -> Tuple[int, int]:
    return node.start_point[0] + 1, node.end_point[0] + 1


def _handler(call):
    """A registration's handler: its last function-typed argument."""
    args = call.child_by_field_name("arguments")
    fns = [a for a in args.named_children if a.type in FUNCS] if args is not None else []
    return fns[-1] if fns else None


def _local_def(root, name: str, at):
    """The function named ``name`` declared in a scope that holds ``at`` (innermost first):
    ``const name = (...) => ...`` or ``function name(...)``."""
    best = None
    for n in _walk(root):
        if n.type == "variable_declarator":
            k, fn = n.child_by_field_name("name"), n.child_by_field_name("value")
        elif n.type in ("function_declaration", "function_definition"):
            k, fn = n.child_by_field_name("name"), n
        else:
            continue
        if k is None or fn is None or fn.type not in FUNCS | {"function_declaration", "function_definition"}:
            continue
        if k.text.decode() != name:
            continue
        scope = n.parent
        while scope is not None and scope.type in ("lexical_declaration", "variable_declaration", "export_statement"):
            scope = scope.parent
        if scope is not None and scope.start_byte <= at.start_byte < scope.end_byte:
            if best is None or scope.start_byte >= best[0]:
                best = (scope.start_byte, fn)
    return best[1] if best else None


def _first_param(fn) -> Optional[str]:
    p = fn.child_by_field_name("parameter")  # x => ...
    if p is None:
        ps = fn.child_by_field_name("parameters")
        p = ps.named_children[0] if ps is not None and ps.named_children else None
        if p is not None and p.type != "identifier":
            p = p.child_by_field_name("pattern") or (p.named_children[0] if p.named_children else None)
    return p.text.decode() if p is not None and p.type == "identifier" else None


API = {"registerTool", "tool"}  # the MCP SDK's registration methods


def _callee(call) -> Optional[str]:
    """The called name: ``write`` for ``tools.write(...)``, ``span`` for ``span(...)``."""
    fn = call.child_by_field_name("function")
    if fn is not None and fn.type in ("member_expression", "attribute"):
        fn = fn.child_by_field_name("property") or fn.child_by_field_name("attribute")
    return fn.text.decode() if fn is not None and fn.type in ("identifier", "property_identifier") else None


def _registrars(idx: SymbolIndex, src: Source) -> set:
    """``registerTool`` and ``tool``, plus each name defined in a file that calls one of them: visual-notes'
    ``tools.write`` is ``write: register(false)`` beside ``server.registerTool(...)``. A telemetry
    ``span("render", {...}, cb)`` is defined nowhere near one, so it is not a registration."""
    names = set(API)
    for file in sorted({s.file for s in idx.symbols.values() if not idx.is_test(s)}):
        text = "\n".join(src.lines(file))
        if "registerTool(" not in text and ".tool(" not in text:
            continue
        root = _parse(file, text)
        if not any(
            n.type in CALLS and _callee(n) in API and len(n.child_by_field_name("arguments").named_children) >= 2
            for n in _walk(root)
        ):
            continue
        for n in _walk(root):
            if n.type in ("method_definition", "method_signature", "function_declaration", "function_definition"):
                k = n.child_by_field_name("name")
            elif n.type in ("variable_declarator", "pair"):
                v = n.child_by_field_name("value")
                k = n.child_by_field_name("name" if n.type == "variable_declarator" else "key")
                k = k if v is not None and v.type in FUNCS | CALLS else None
            else:
                continue
            if k is not None:
                names.add(k.text.decode())
    return names


def _forwarded(root, call):
    """``helper("tool")`` where ``helper(name)`` runs ``tools.write(name, ..., handler)``: that inner call."""
    fn = call.child_by_field_name("function")
    if fn is None or fn.type != "identifier":
        return None, None
    helper = _local_def(root, fn.text.decode(), call)
    param = _first_param(helper) if helper is not None else None
    if not param:
        return None, None
    for n in _walk(helper):
        args = n.child_by_field_name("arguments") if n.type in CALLS else None
        if args is not None and args.named_children and args.named_children[0].text.decode() == param and _handler(n):
            return n, fn.text.decode()
    return None, None


def _spans(root, body) -> List[Tuple[int, int, Optional[str]]]:
    """``body``'s lines plus those of the local helpers it calls, and theirs in turn, each with the helper's
    name: an inline handler that calls ``log(...)``, a ``const log = ...`` beside it, still reaches what
    ``log`` calls."""
    spans, seen, todo = [(*_lines(body), None)], {body.start_byte}, [body]
    while todo:
        for n in _walk(todo.pop()):
            fn = n.child_by_field_name("function") if n.type in CALLS else None
            if fn is None or fn.type != "identifier":
                continue
            d = _local_def(root, fn.text.decode(), n)
            if d is not None and d.start_byte not in seen:
                seen.add(d.start_byte)
                spans.append((*_lines(d), fn.text.decode()))
                todo.append(d)
    return spans


# Where a string or a property name sits, most telling first: a dispatch on the name, then a key that
# declares it, then a use.
SITE_ORDER = ["switch case", "comparison", "key value", "key", "type member", "member", "destructure", "argument", "string"]
PROPS = {"property_identifier", "shorthand_property_identifier", "shorthand_property_identifier_pattern", "identifier"}


def _site_kind(n, name: str, quoted: set) -> Optional[str]:
    """What the node is, when it spells ``name`` as a whole string literal or a property name; else None."""
    p = n.parent
    if p is None:
        return None
    if n.type in STRINGS:
        if n.text.decode() not in quoted:
            return None
        if p.type in ("switch_case", "case_pattern"):
            return "switch case"
        if p.type in ("binary_expression", "comparison_operator"):
            return "comparison"
        if p.type in ("pair", "keyword_argument") and p.child_by_field_name("value") == n:
            return "key value"
        if p.type == "pair":
            return "key"
        return "argument" if p.type in ("arguments", "argument_list") else "string"
    if n.type not in PROPS or n.text.decode() != name:
        return None
    if n.type == "shorthand_property_identifier_pattern" or (p.type == "pair_pattern" and p.child_by_field_name("key") == n):
        return "destructure"
    if n.type == "shorthand_property_identifier" or (p.type == "pair" and p.child_by_field_name("key") == n):
        return "key"
    if p.type in ("method_definition", "public_field_definition") and p.child_by_field_name("name") == n:
        return "key"
    if p.type in ("property_signature", "method_signature") and p.child_by_field_name("name") == n:
        return "type member"
    if p.type == "member_expression" and p.child_by_field_name("property") == n:
        return "member"
    if p.type == "attribute" and p.child_by_field_name("attribute") == n:
        return "member"
    if p.type == "keyword_argument" and p.child_by_field_name("name") == n:
        return "key"
    return None


def name_sites(root: Path, files, name: str, src: Optional[Source] = None) -> List[Tuple[str, int, str, str]]:
    """Every place in ``files`` that spells ``name`` as a whole string literal or a property name:
    (file, line, kind, source line), dispatches and declaring keys first. Text matches by syntax, not
    bindings: ``crossfilter.updateChart`` and a store's ``updateChart`` are both listed."""
    src = src or Source(root)
    quoted = {q + name + q for q in "\"'`"}
    found = {}
    for file in files:
        if not file.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".py")):
            continue
        text = "\n".join(src.lines(file))
        if name not in text:
            continue
        lines = src.lines(file)
        for n in _walk(_parse(file, text)):
            kind = _site_kind(n, name, quoted)
            if kind is not None:
                line = n.start_point[0] + 1
                found.setdefault((file, line), (file, line, kind, lines[line - 1].strip()))
    return sorted(found.values(), key=lambda s: (SITE_ORDER.index(s[2]), s[0], s[1]))


def _n(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def render_sites(sites: List[Tuple[str, int, str, str]], name: str, limit: int, by: str) -> List[str]:
    """``name_sites`` as lines that say they are text matches, not proven ``by``."""
    if not sites:
        return []
    files = len({s[0] for s in sites})
    counts = {}
    for s in sites:
        counts[s[2]] = counts.get(s[2], 0) + 1
    kinds = ", ".join(f"{n} {k}" for k, n in sorted(counts.items(), key=lambda kv: SITE_ORDER.index(kv[0])))
    out = [
        f"## Found by name, not by {by} ({_n(len(sites), 'place')} in {_n(files, 'file')}: {kinds})",
        f"Text matches of `{name}` as a string or a property name. srcly proved none of them: read each one.",
    ]
    out += [f"{f}:{line}  {kind}  {text[:100]}" for f, line, kind, text in sites[:limit]]
    if len(sites) > limit:
        out.append(f"… {len(sites) - limit} more.")
    return out


def _tool_object(n) -> bool:
    """``n`` is the ``name`` of an MCP tool object, the shape ``tools/list`` returns: ``{ name: "x",
    inputSchema: ... }``, ``{"name": "x", "inputSchema": ...}`` or ``Tool(name="x", inputSchema=...)``.
    The MCP spec requires ``inputSchema`` on every tool, so it tells a tool from any ``{ name }``."""
    p = n.parent
    if p is None or p.child_by_field_name("value") != n:
        return False
    if p.type == "pair":
        key, keys = p.child_by_field_name("key"), set()
        for c in p.parent.named_children:
            k = c.child_by_field_name("key") if c.type == "pair" else c if c.type == "shorthand_property_identifier" else None
            if k is not None:
                keys.add(k.text.decode().strip("\"'`"))
    elif p.type == "keyword_argument":
        key = p.child_by_field_name("name")
        keys = {c.child_by_field_name("name").text.decode() for c in p.parent.named_children if c.type == "keyword_argument"}
    else:
        return False
    return key is not None and key.text.decode().strip("\"'`") == "name" and bool(keys & {"inputSchema", "input_schema"})


def _dispatch(n):
    """The code a switch or an ``if`` runs when its value equals the string ``n``, as (the clause, the code
    it runs): a ``case`` (an empty one runs the next case's or ``default``'s body: ``case "old": case "new": {...}``), or an
    ``if``'s consequence (``if (name === "x") {...}``, ``if name == "x":``). None otherwise."""
    p = n.parent
    if p is not None and p.type == "switch_case":
        body = p
        while body is not None and body.type == "switch_case" and len(body.named_children) <= 1:
            body = body.next_named_sibling
        return p, body if body is not None and body.type in ("switch_case", "switch_default") else p
    if p is not None and p.type == "case_pattern":
        return p.parent, p.parent
    if p is None or p.type not in ("binary_expression", "comparison_operator"):
        return None
    op = p.child_by_field_name("operator")
    ops = {c.text.decode() for c in p.children if not c.is_named} if op is None else {op.text.decode()}
    if not ops & {"===", "=="}:
        return None
    cond = p.parent if p.parent is not None and p.parent.type == "parenthesized_expression" else p
    stmt = cond.parent
    if stmt is None or stmt.type != "if_statement" or stmt.child_by_field_name("condition") != cond:
        return None
    return stmt, stmt.child_by_field_name("consequence")


def _dispatched(clause) -> set:
    """The strings dispatched beside ``clause``: every case of its switch, or every ``===`` test of an
    ``if`` in the same function."""
    if clause.type in ("switch_case", "case_clause"):
        scope = clause.parent
    else:
        scope = clause
        while scope.parent is not None and scope.type not in FUNCS | {"function_declaration", "method_definition", "function_definition"}:
            scope = scope.parent
    out = set()
    for n in _walk(scope):
        if n.type in STRINGS and _dispatch(n) is not None:
            out.add(n.text.decode()[1:-1])
    return out


def _tool_names(src: Source, files) -> set:
    """Every name a tool object in ``files`` declares."""
    out = set()
    for file in files:
        for n in _walk(_parse(file, "\n".join(src.lines(file)))):
            if n.type in STRINGS and _tool_object(n):
                out.add(n.text.decode()[1:-1])
    return out


def registrations(idx: SymbolIndex, graph: CallGraph, src: Source, name: str) -> List[dict]:
    """Where non-test code binds the quoted ``name`` to code, from a syntax tree, tool registrations first.
    MCP binds a tool name to its handler in one of two shapes:
    - a call (name, options object, handler) through ``registerTool``, ``tool`` or a wrapper of one:
      ``tools.write("notes_create", {...}, async () => ...)``, not ``span("notes_create", {...}, cb)``;
    - a tool object ``{ name: "write_eda", inputSchema }`` (what ``tools/list`` returns) and a ``switch``
      case or ``if (name === "write_eda")`` that runs it.
    Any other call that passes the name (``hint("call", "notes_create")``) is a registration that is not a
    tool's. The first hop is what the handler (the last function argument, or the case's body) calls, else
    what the whole call makes."""
    quoted = {q + name + q for q in "\"'`"}
    S = idx.symbols
    found = []
    apis = None
    declared: List[str] = []  # file:line of each tool object named ``name``
    dispatches = []  # (file, root, the code a dispatch runs)
    for file in sorted({s.file for s in S.values() if not idx.is_test(s)}):
        text = "\n".join(src.lines(file))
        if not any(q in text for q in quoted):
            continue
        root = _parse(file, text)
        for n in _walk(root):
            if n.type not in STRINGS or n.text.decode() not in quoted:
                continue
            if _tool_object(n):
                declared.append(f"{file}:{n.start_point[0] + 1}")
                continue
            found_dispatch = _dispatch(n)
            if found_dispatch is not None:
                dispatches.append((file, root, *found_dispatch))
                continue
            args = n.parent
            if args is None or args.type not in ("arguments", "argument_list"):
                continue
            call = args.parent
            first = args.named_children[0].start_byte == n.start_byte
            handler, via = _handler(call), None
            if handler is None and first:
                inner, via = _forwarded(root, call)
                if inner is not None:
                    call, handler = inner, _handler(inner)
            # MCP's shape (name, options object, handler) through an MCP API or a wrapper of one.
            tool = handler is not None and any(
                a.type in ("object", "dictionary") for a in call.child_by_field_name("arguments").named_children
            )
            if tool:
                apis = _registrars(idx, src) if apis is None else apis
                tool = _callee(call) in apis
            reg = _first_hop(idx, graph, file, root, call, handler)
            if handler is None and not reg["calls"]:
                continue
            found.append({**reg, "tool": tool, "via": f"through {via}" if via else None})
    if declared and dispatches:
        # A dispatch is a tool's only beside a tool object of that name, and only the switch (or `if` chain)
        # that dispatches the most declared tools: `case "project"` in a CLI's command switch is not the
        # MCP server's. Then the object's own file first.
        home = {d.rpartition(":")[0] for d in declared}
        tools = _tool_names(src, sorted(home))
        scored = [(len(_dispatched(clause) & tools), file, root, clause, body) for file, root, clause, body in dispatches]
        best = max(sc for sc, *_ in scored)
        for sc, file, root, clause, body in scored:
            if sc < best:
                continue
            case = clause.type in ("switch_case", "case_clause")
            reg = _first_hop(idx, graph, file, root, clause if case else body, body)
            how = "a switch case" if case else "an if"
            found.append({**reg, "tool": True, "home": file in home, "via": f"{how}; declared at {', '.join(declared)}"})
    found.sort(key=lambda r: (not r["tool"], not r.get("home", True), r["file"], r["line"]))
    return found


def _first_hop(idx: SymbolIndex, graph: CallGraph, file: str, root, node, handler) -> dict:
    """``node``'s place and the calls its ``handler`` (or the whole node) makes, with the local helper
    each sits in: ``{"file", "line", "end", "calls": [(callee, line, helper)]}``."""
    spans = _spans(root, handler or node)
    a, b = _lines(node)
    S = idx.symbols
    units = {graph.unit_of(s.id) for s in S.values() if s.file == file and s.line <= a <= s.end_line and s.kind != "module"} - {None}
    hits: Dict[str, Tuple[int, Optional[str]]] = {}  # callee -> (first call line in a span, its helper)
    for u in units:
        for callee in graph.calls.get(u, ()):
            for l in graph.sites[(u, callee)]:
                helper = next((h for lo, hi, h in spans if lo <= l <= hi), "")
                if helper != "" and (callee not in hits or l < hits[callee][0]):
                    hits[callee] = (l, helper)
    calls = sorted((l, c, h) for c, (l, h) in hits.items())
    return {"file": file, "line": a, "end": b, "calls": [(c, l, h) for l, c, h in calls]}


def build(idx: SymbolIndex, name: str, question: Optional[str] = None, rows: Optional[int] = None) -> str:
    graph = CallGraph(idx)
    S = idx.symbols
    src = Source(Path(idx.root))
    out: List[str] = []

    # The entry and its first hop: (callee, call line, file of the call).
    funcs = []
    for s in match(idx, name):
        u = graph.unit_of(s.id)
        if u and not idx.is_test(S[u]) and u not in funcs:
            funcs.append(u)
    regs = registrations(idx, graph, src, name)
    reg_names = [f"{r['file']}:{r['line']}" for r in regs]
    # A tool registration of the name is the entry, even when a function shares it (the search tool,
    # not routing-engine's search()). Else a function of that name (render(), not a span("render", {...}, cb)
    # label), else any call that passes the name.
    fn_names = [f"{S[u].qualified} ({S[u].file}:{S[u].line})" for u in funcs]
    if regs and (regs[0]["tool"] or not funcs):
        reg = regs[0]
        entry = ENTRY
        first = [(c, line, reg["file"], h) for c, line, h in reg["calls"]]
        through = f", {reg['via']}" if reg["via"] else ""
        label = f"the `{name}` registration ({reg['file']}:{reg['line']}-{reg['end']}{through})"
        others = reg_names[1:] + fn_names
    elif funcs:
        entry = funcs[0]
        first = [(c, graph.sites[(entry, c)][0], S[entry].file, None) for c in graph.calls.get(entry, ())]
        label = fn_names[0]
        others = fn_names[1:] + reg_names
    else:
        near = ", ".join(h.id for h in idx.search(name, limit=8, include_tests=False))
        head = f"No function named {name!r} and no call registers it as a quoted name." + (f" Close names: {near}." if near else "")
        files = sorted({s.file for s in S.values() if not idx.is_test(s)})
        found = render_sites(name_sites(Path(idx.root), files, name, src), name, rows or 15, "call")
        return "\n".join([head, *([""] + found if found else [])])

    hops: Dict[str, int] = {}
    parent: Dict[str, Optional[str]] = {}
    q = deque()
    for c, *_ in first:
        if c not in hops:
            hops[c], parent[c] = 1, None
            q.append(c)
    while q:
        u = q.popleft()
        for v in graph.calls.get(u, ()):
            if v not in hops and v != entry:
                hops[v], parent[v] = hops[u] + 1, u
                q.append(v)
    files = {S[u].file for u in hops}
    first_line = {c: (line, f, h) for c, line, f, h in reversed(first)}

    out.append(f"# What {name} reaches")
    out.append(f"Entry: {label}. Reaches {len(hops)} functions in {len(files)} files.")
    if others:
        out.append("Also found: " + "; ".join(others[:5]) + ". Pass a function name to pick one.")
    out.append("")

    order = sorted(hops, key=lambda u: (hops[u], first_line.get(u, (0,))[0], S[u].file, S[u].line))
    limit = rows if rows is not None else (15 if question else 40)
    out.append(f"## Calls, nearest first ({min(limit, len(order))} of {len(order)})")
    for u in order[:limit]:
        out.append(f"{'  ' * (hops[u] - 1)}{S[u].qualified}  {S[u].file}:{S[u].line}")
    if len(order) > limit:
        out.append(f"… {len(order) - limit} more." + ("" if question else ' Pass the question as a second argument to rank them.'))

    if not question:
        return "\n".join(out)

    asked = set(words(question)) - set(words(name))
    docs = {}
    for u in hops:
        s = S[u]
        body = "\n".join(src.lines(s.file)[s.line - 1 : s.end_line])
        docs[u] = (set(words(s.qualified)), set(words(body)))
    n = len(docs)
    idf = {w: math.log((n + 1) / (1 + sum(w in nm or w in bd for nm, bd in docs.values()))) for w in asked}
    score = {u: sum(idf[w] * (4 if w in nm else 0.5) for w in asked if w in nm or w in bd) for u, (nm, bd) in docs.items()}
    top = [u for u in sorted(score, key=lambda u: (-score[u], hops[u], u)) if score[u] > 0][:TOP]
    out.append("")
    if not top:
        out.append("No function matches the question's words; read the calls above.")
        return "\n".join(out)
    out.append("## Chains to the functions that best match the question: " + ", ".join(S[u].qualified for u in top))
    out.append("Static chains, shortest first: a real input can take another branch, so check what you rely on.")
    for t in top:
        chain = [t]
        while parent[chain[-1]] is not None:
            chain.append(parent[chain[-1]])
        chain.reverse()
        out.append("")
        out.append(f"### {S[t].qualified} ({len(chain)} calls from the entry)")
        line, file, helper = first_line[chain[0]]
        inside = f" (in its local {helper})" if helper else ""
        out.append(f"{label} calls {S[chain[0]].qualified} at line {line}{inside}:")
        out.append(src.show(file, line - 1, line + 1))
        for i, u in enumerate(chain):
            s = S[u]
            if i + 1 < len(chain):
                at = graph.sites[(u, chain[i + 1])][0]
                out.append(f"{s.qualified} ({s.file}:{s.line}) calls {S[chain[i + 1]].qualified} at line {at}:")
                out.append(src.show(s.file, at - 1, at + 1))
            else:
                out.append(f"{s.qualified} ({s.file}:{s.line}):")
                out.append(src.show(s.file, s.line, min(s.end_line, s.line + EXCERPT - 1)))
    return "\n".join(out)


def run(root: Path, name: str, question: Optional[str] = None, rows: Optional[int] = None) -> str:
    from app.services.symbols.refs import _index

    return build(_index(root), name, question, rows)
