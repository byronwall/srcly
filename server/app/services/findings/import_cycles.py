"""srcly's ``import-cycle`` rule: files that import each other in a loop when they load.

A cycle makes load order decide whether an import is defined yet (``undefined`` at import time in
JavaScript, a partly loaded module in Python), and it ties the files together so none can move or be
tested alone. The rule takes the value imports of ``services/deps``' graph (``collect_edges``) and
finds each strongly connected component of 2 or more files (Tarjan). It leaves out:

- type imports (``import type``, or names used only as types): the build drops them;
- lazy imports (an ``import()``, ``require`` or Python ``import`` inside a function, or an ``import()``
  the file does not await): they load after the file, which is how a cycle is broken on purpose;
- test and fixture files, and packages outside the repo.

An import through a barrel (``index.ts``, a Python package's ``__init__``) loads the barrel and then
the file that declares the name: it is an edge to each.

One finding per cycle, on the cut a person makes. A cut is one import (every statement of a file
that loads the same module), or every import of one file from inside the cycle: "move these names
out of that file". Cuts rank by, in order:

1. Kept imports last: a TypeScript import whose names the file reads while it loads (a chart
   definition that registers its component), a re-export (``export { A } from``, or ``export { A }``
   of an import) and a side-effect or awaited ``import()``. These are the file's structure.
2. An import against ``[layers]`` first: a file of a layer that ``srcly.toml`` lists above another's
   imports a file of that lower layer (``lib`` importing a UI file).
3. Fewest files left in cycles, then fewest import statements removed, then the first by path and line.

A cycle has bug stakes when one of its TypeScript files reads an imported name while it loads and a
file of the cycle declares that name with ``const``, ``let``, ``var``, ``class`` or ``enum``: when the
declaring file loads first, the name is not set yet (native ESM throws, a bundle reads ``undefined``).
A ``function`` declaration is hoisted, so reading one is safe; a name whose declaration the rule
cannot see claims nothing. Code under an entry-point check (``if (import.meta.url === …)``,
``require.main === module``) runs only when the file is the entry point, after its imports load, so
its reads count as later. A plain flag test (``process.argv.includes(…)``) can pass in an imported
file, so its body still runs while the file loads.

Removing an import removes every statement of that file that loads the same module, and with them
every other file those statements load. The message shows the shortest loop through the cut, the
imported names it removes and where they are read, and lists the files. Python imports have no
name facts, so their cuts rank by 3 only.
"""

from __future__ import annotations

import re
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from tree_sitter import Node

from app.services import srcly_config
from app.services.deps.common import is_test_path, walk_source_files
from app.services.deps.graph import collect_edges
from app.services.deps.typescript_deps import _TYPE_NODES, TS_EXTENSIONS, TsFileInfo, parse_ts_file
from app.services.findings.model import Finding
from app.services.findings.tools import RepoTool, ToolTimeout, timeout_for

RULE = "import-cycle"
EXTENSIONS = tuple(sorted(TS_EXTENSIONS | {".py"}))
_FIXTURES = re.compile(r"(^|/)(fixtures?|__fixtures__)/")
LISTED = 12  # files named in a message; a bigger cycle says how many more
NAMED = 6  # imported names a message lists; more say how many more


@dataclass
class Edge:
    """One import statement from ``source`` that loads a file of the cycle."""

    source: Path
    line: int
    spec: str
    # imported name → (file that declares it, its name there); empty for Python
    names: dict[str, tuple[Path, Optional[str]]] = field(default_factory=dict)


Graph = dict[Path, dict[Path, list[Edge]]]  # file → file it loads → the imports that load it, by line
Pair = tuple[Path, Path]


def kept(repo: Path, p: Path) -> bool:
    """Not a test or fixture file."""
    rel = p.relative_to(repo).as_posix()
    return not is_test_path(rel) and not _FIXTURES.search(rel)


def graph(repo: Path, files: list[Path]) -> Graph:
    """Value imports between repo files, tests left out."""
    edges, _ = collect_edges(repo, files)
    merged: dict[tuple[Path, Path, int], Edge] = {}
    for e in edges:
        if e.type_only or e.lazy or not isinstance(e.target, Path):
            continue
        # The barrel the import names (`index.ts`, a package's `__init__.py`) loads first, then the file.
        for target in [*e.through[:1], e.target]:
            if target != e.source and kept(repo, e.source) and kept(repo, target):
                edge = merged.setdefault((e.source, target, e.line), Edge(e.source, e.line, e.spec))
                if e.source.suffix in TS_EXTENSIONS:
                    for name in e.symbols:
                        edge.names.setdefault(name, (e.target, e.target_symbol))
    g: Graph = {}
    for (source, target, _line), edge in sorted(merged.items(), key=lambda kv: kv[0][2]):
        g.setdefault(source, {}).setdefault(target, []).append(edge)
    return g


def components(nodes: list[Path], out: dict[Path, list[Path]]) -> list[list[Path]]:
    """Strongly connected components of 2 or more nodes (Tarjan, without recursion)."""
    index: dict[Path, int] = {}
    low: dict[Path, int] = {}
    on: set[Path] = set()
    stack: list[Path] = []
    found: list[list[Path]] = []
    for start in nodes:
        if start in index:
            continue
        work = [(start, iter(out.get(start, ())))]
        index[start] = low[start] = len(index)
        stack.append(start)
        on.add(start)
        while work:
            v, it = work[-1]
            w = next(it, None)
            if w is not None:
                if w not in index:
                    index[w] = low[w] = len(index)
                    stack.append(w)
                    on.add(w)
                    work.append((w, iter(out.get(w, ()))))
                elif w in on:
                    low[v] = min(low[v], index[w])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[v])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                if len(comp) > 1:
                    found.append(sorted(comp))
    return found


# --- where a TypeScript file reads what it imports -------------------------------------------------

_FUNCTIONS = {
    "function_declaration",
    "generator_function_declaration",
    "function_expression",
    "function",
    "generator_function",
    "arrow_function",
    "method_definition",
}
# A condition true only when the file is the program's entry point.
_ENTRY_GUARD = re.compile(r"import\.meta\.(url|main)\b|require\.main\b")  # not a bare process.argv flag test
_KEPT_KINDS = {"side_effect": "a side-effect import", "dynamic": "an import() or require() that runs while the file loads", "reexport": "a re-export", "reexport_ns": "a re-export", "reexport_all": "a re-export"}


@dataclass
class Reads:
    """One import statement of a TypeScript file (by line and specifier), and how the file reads it."""

    kinds: set[str] = field(default_factory=set)
    load: dict[str, int] = field(default_factory=dict)  # imported name ("*": all) → first line read while the file loads
    later: set[str] = field(default_factory=set)  # imported names ("*": all) read inside a function
    exported: set[str] = field(default_factory=set)  # imported names the file re-exports (`export { A }`)


def reads(info: TsFileInfo) -> dict[tuple[int, str], Reads]:
    """Each import statement's reads: while the file loads, or only inside functions and instance fields.

    Code runs while the file loads when it is at module level, in a function called where it is written
    (``(() => X)()``), or in a top-level function of the file that such code calls by name (``const r =
    entries()``), and so on through the functions those call. A function passed to another call
    (``register(() => X)``) or called as a method counts as later, though it may run at once: the rule
    cannot see into it."""
    out: dict[tuple[int, str], Reads] = {}
    owner: dict[str, tuple[Reads, str]] = {}  # local name → its statement, imported name
    for imp in info.imports:
        if imp.lazy:
            continue
        r = out.setdefault((imp.line, imp.source), Reads())
        r.kinds.add(imp.kind)
        if imp.kind in ("static", "namespace") and not imp.type_only:
            for n in imp.names:
                if not n.type_only:
                    owner[n.local] = (r, n.imported)
    if not owner or info.tree_root is None:
        return out
    found: list[tuple[Reads, str, int, Optional[int]]] = []  # (statement, imported name, line, function it is in)
    calls: dict[Optional[int], set[str]] = {}  # function (None: module level) → names it calls
    # (node, under a type, the function the code runs in: None at module level, -1 in an instance field)
    stack: list[tuple[Node, bool, Optional[int]]] = [(info.tree_root, False, None)]
    while stack:
        node, in_type, ctx = stack.pop()
        t = node.type
        if t == "import_statement" or (t == "export_statement" and node.child_by_field_name("source") is not None):
            continue
        if t == "export_clause":  # `export { A }` names a binding; it reads nothing
            for s in node.named_children:
                hit = owner.get(_text(s.child_by_field_name("name"))) if s.type == "export_specifier" else None
                if hit:
                    hit[0].exported.add(hit[1])
            continue
        in_type = in_type or t in _TYPE_NODES
        if t in _FUNCTIONS and not _called_here(node):
            ctx = node.id
        elif t == "if_statement" and _ENTRY_GUARD.search(_text(node.child_by_field_name("condition"))):
            then = node.child_by_field_name("consequence")  # runs only when the file is the entry point
            stack.extend((c, in_type, then.id if then is not None and c.id == then.id else ctx) for c in node.children)
            continue
        elif t in ("public_field_definition", "field_definition") and not any(c.type == "static" for c in node.children):
            ctx = -1
        if t == "call_expression" and not in_type and (callee := node.child_by_field_name("function")) is not None and callee.type == "identifier":
            calls.setdefault(ctx, set()).add(_text(callee))
        if t in ("identifier", "shorthand_property_identifier") and not in_type and (hit := owner.get(_text(node))):
            r, name = hit
            parent = node.parent
            if name == "*" and parent is not None and parent.type == "member_expression" and parent.child_by_field_name("object") == node:
                name = _text(parent.child_by_field_name("property")) or "*"  # `ns.attr` reads attr
            found.append((r, name, node.start_point[0] + 1, ctx))
            continue
        stack.extend((c, in_type, ctx) for c in node.children)
    # The file's own top-level functions that run while it loads: called at module level, and so on.
    body = {name: fn.id for name, fn in _top_functions(info).items()}
    running: set[Optional[int]] = {None}
    todo = [None]
    while todo:
        for name in calls.get(todo.pop(), ()):
            if (fn := body.get(name)) is not None and fn not in running:
                running.add(fn)
                todo.append(fn)
    for r, name, line, ctx in sorted(found, key=lambda f: f[2]):
        if ctx in running:
            r.load.setdefault(name, line)
        else:
            r.later.add(name)
    return out


def _top_functions(info: TsFileInfo) -> dict[str, Node]:
    """The file's top-level functions by name: a function declaration, or a variable bound to a function."""
    out = {}
    for name, node in info.decl_nodes.items():
        if node.type in ("function_declaration", "generator_function_declaration"):
            out[name] = node
        elif node.type == "variable_declarator" and (value := node.child_by_field_name("value")) is not None and value.type in _FUNCTIONS:
            out[name] = value
    return out


def _called_here(fn: Node) -> bool:
    """A function called where it is written (``(() => X)()``): its body runs when the line does."""
    node, parent = fn, fn.parent
    while parent is not None and parent.type == "parenthesized_expression":
        node, parent = parent, parent.parent
    callee = parent.child_by_field_name("function") if parent is not None and parent.type == "call_expression" else None
    return callee is not None and callee.id == node.id


def _text(n: Optional[Node]) -> str:
    return n.text.decode("utf-8", "replace") if n is not None and n.text is not None else ""


@dataclass
class Facts:
    """What an import of the cycle is to the file that writes it."""

    kept: str = ""  # why a person keeps it: "a re-export", a load read, ...; "" when it can go
    names: list[str] = field(default_factory=list)  # imported names, declared names for a default
    load: dict[str, int] = field(default_factory=dict)  # names read while the file loads → line
    later: bool = False  # every name is read only inside functions


def facts(edges: list[Edge], table: Optional[dict[tuple[int, str], Reads]]) -> Facts:
    """The facts of one file's imports of one other file. ``table``: its ``reads``; None for Python."""
    out = Facts()
    if table is None:
        return out
    read_later = True
    for e in edges:
        r = table.get((e.line, e.spec))
        if r is None:
            read_later = False
            continue
        if kind := next((k for k in sorted(r.kinds) if k in _KEPT_KINDS), None):
            out.kept = out.kept or _KEPT_KINDS[kind]
        for name, (_file, declared) in e.names.items():
            shown = declared or name if name == "default" else name
            if shown not in out.names:
                out.names.append(shown)
            line = r.load.get(name) or r.load.get("*")
            if line is not None:
                out.load.setdefault(shown, line)
            elif name not in r.later and "*" not in r.later:
                read_later = False
        if any(n in r.exported for n in e.names):  # `export { A }` of an import is public API, used here or not
            out.kept = out.kept or "a re-export"
    if out.load:
        out.kept = out.kept or "read while the file loads"
    out.later = read_later and bool(out.names) and not out.load and not out.kept
    out.names.sort()  # the graph's names come from sets: their order changes from run to run
    return out


def late(info: TsFileInfo, name: Optional[str]) -> Optional[str]:
    """What ``name`` is ("a const", "the default export") when the file declares it so that it is not set
    until its line runs: ``const``, ``let``, ``var``, ``class``, ``enum``, or ``export default <expression>``.
    None for a hoisted ``function`` or a declaration the parser did not record."""
    node = info.decl_nodes.get(name) if name else None
    if node is None:
        default_value = name == "default" and any(d.name == "default" and d.kind == "value" for d in info.declarations)
        return "the default export" if default_value else None
    if node.type == "variable_declarator":
        keyword = _text(node.parent.children[0]) if node.parent is not None and node.parent.children else ""
        return f"a {keyword}" if keyword in ("const", "let", "var") else None
    return {"class_declaration": "a class", "abstract_class_declaration": "a class", "enum_declaration": "an enum"}.get(node.type)


def moves_clean(info: TsFileInfo, names: list[str], cyclic: set[str]) -> bool:
    """Whether the declarations ``names`` of a file, with the file's own declarations they use, read none of
    ``cyclic`` (the locals of its imports that load the cycle): moved to a file of their own, they leave it."""
    seen: set[str] = set()
    todo = list(names)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        node = info.decl_nodes.get(name)
        if node is None:
            return False  # not declared here (a barrel's name, an expression default): cannot say
        stack = [(node, False)]
        while stack:
            n, in_type = stack.pop()
            in_type = in_type or n.type in _TYPE_NODES
            if n.type in ("identifier", "shorthand_property_identifier") and not in_type:
                text = _text(n)
                if text in cyclic:
                    return False
                if text in info.decl_nodes:
                    todo.append(text)
            stack.extend((c, in_type) for c in n.children)
    return True


# --- choosing the cut ------------------------------------------------------------------------------


def _statements(g: Graph, v: Path, w: Path) -> list[Edge]:
    """Every edge of the statements from ``v`` that load ``w``: one statement can load several files."""
    lines = {e.line for e in g[v][w]}
    return [e for es in g[v].values() for e in es if e.line in lines]


def _dropped(g: Graph, cut: Pair) -> set[Pair]:
    """The file pairs that go once the import statements from ``cut[0]`` of ``cut[1]`` are removed.

    One statement can load several files (``from pkg import a, b`` loads ``pkg/__init__``, ``a`` and
    ``b``), so a pair goes when all of its statements are among those removed.
    """
    v, w = cut
    lines = {e.line for e in g[v][w]}
    return {(v, x) for x, es in g[v].items() if all(e.line in lines for e in es)}


def _left(comp: list[Path], g: Graph, cut: tuple[Pair, ...]) -> int:
    """Files still in cycles once the import statements of every pair in ``cut`` are removed."""
    members = set(comp)
    drop = set().union(*(_dropped(g, p) for p in cut))
    out = {v: [w for w in g[v] if w in members and (v, w) not in drop] for v in comp}
    return sum(len(c) for c in components(comp, out))


def _loop(comp: list[Path], g: Graph, cut: Pair) -> list[Path]:
    """The shortest loop through ``cut``: its source, its target, ..., back to its source."""
    source, target = cut
    members = set(comp)
    prev = {target: None}
    queue = deque([target])
    while queue:
        v = queue.popleft()
        if v == source:
            break
        for w in sorted(g[v]):
            if w in members and w not in prev:
                prev[w] = v
                queue.append(w)
    path = [source]
    v = prev[source]
    while v is not None:
        path.append(v)
        v = prev[v]
    return [source, *reversed(path[1:]), source]


def _names(names: list[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``, ``a, …, f and 3 more``."""
    if len(names) > NAMED:
        return ", ".join(names[:NAMED]) + f" and {len(names) - NAMED} more"
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def analyze(repo: Path, deadline: float = float("inf"), tool_id: str = RULE) -> tuple[list[Finding], list[Path]]:
    files = walk_source_files(repo, set(EXTENSIONS))
    if time.monotonic() > deadline:
        raise ToolTimeout("while listing files")
    g = graph(repo, files)
    if time.monotonic() > deadline:
        raise ToolTimeout("while building the import graph")
    config = srcly_config.load(repo)
    order = {name: i for i, (name, _globs) in enumerate(config.layers)}
    rel = lambda p: p.relative_to(repo).as_posix()  # noqa: E731
    layer = lambda p: config.layer(rel(p)) if order else None  # noqa: E731
    findings = []
    for comp in components(sorted(g), {v: sorted(ws) for v, ws in g.items()}):
        members = set(comp)
        infos = {p: parse_ts_file(p) for p in comp if p.suffix in TS_EXTENSIONS}
        tables = {p: reads(info) for p, info in infos.items()}
        pairs = sorted(((v, w) for v in comp for w in g[v] if w in members), key=lambda c: (rel(c[0]), g[c[0]][c[1]][0].line, rel(c[1])))
        # A cut removes whole statements, so its facts cover every file each statement loads (a barrel's too).
        fact = {p: facts(_statements(g, *p), tables.get(p[0])) for p in pairs}

        def moved(target: Path, into: tuple[Pair, ...]) -> Optional[list[str]]:
            """The names a group cut moves out of ``target``; None when moving them would not leave the cycle:
            a name declared in another file (``target`` is a barrel), or code that reads the cycle itself."""
            if target not in infos or not all(p[0] in infos for p in into):
                return []  # Python: no names, nothing to check
            names: list[str] = []
            for v, _ in into:
                for e in g[v][target]:
                    for declarer, declared in e.names.values():
                        if declarer != target or declared is None:
                            return None
                        names.append(declared)
            loads = {(e.line, e.spec) for x, es in g.get(target, {}).items() if x in members for e in es}
            cyclic = {n.local for imp in infos[target].imports if (imp.line, imp.source) in loads for n in imp.names}
            return sorted(set(names)) if moves_clean(infos[target], names, cyclic) else None

        def against(p: Pair) -> Optional[tuple[str, str]]:
            """The two layers, when ``p`` goes from a layer to one ``[layers]`` lists below it."""
            a, b = layer(p[0]), layer(p[1])
            return (a, b) if a is not None and b is not None and order[a] < order[b] else None

        # One import, or every import of one file from inside the cycle ("move these names out"), in that order.
        cuts: list[tuple[Pair, ...]] = [(p,) for p in pairs]
        moves: dict[tuple[Pair, ...], list[str]] = {}
        for target in comp:
            into = tuple(p for p in pairs if p[1] == target)
            if len(into) > 1 and (names := moved(target, into)) is not None:
                cuts.append(into)
                moves[into] = names
        best: tuple = ()
        for i, cut in enumerate(cuts):
            if time.monotonic() > deadline:
                raise ToolTimeout("while choosing where to break a cycle")
            left = _left(comp, g, cut)
            key = (any(fact[p].kept for p in cut), not any(against(p) for p in cut), left, sum(len(g[v][w]) for v, w in cut), i)
            if not best or key < best[0]:
                best = (key, cut, left)
        _key, cut, left = best
        first = cut[0]
        imports = [e for p in cut for e in g[p[0]][p[1]]]
        after = "breaks it" if left == 0 else f"leaves {left} of them in cycles"
        # On the import against [layers] when there is one: that is the fault a person fixes.
        wrong = next((p for p in cut if against(p)), None)
        at = g[wrong[0]][wrong[1]][0] if wrong is not None else min(imports, key=lambda e: (rel(e.source), e.line))
        # The loop drawn runs through the import the finding sits on, so its file is in the text.
        loop = _loop(comp, g, next(p for p in cut if at in g[p[0]][p[1]]))
        drawn = " → ".join(rel(p) for p in loop)
        if len(loop) - 1 < len(comp):
            text = f"A {len(loop) - 1}-file loop inside a {len(comp)}-file import cycle: {drawn}. "
        else:
            text = f"{len(comp)} files import each other in a cycle: {drawn}. "
        names = moves[cut] if len(cut) > 1 else fact[first].names
        later = all(fact[p].later for p in cut)
        if len(cut) > 1 and names:
            target = rel(first[1])
            sites = ", ".join(f"{rel(p[0])}:{g[p[0]][p[1]][0].line}" for p in cut)
            own, them = ("its", "it") if len(names) == 1 else ("their", "them")
            text += f"Moving {_names(names)} out of {target} to a file of {own} own {after}: {len(cut)} files import {them} back ({sites})"
            text += f", and read {them} only inside functions. " if later else ". "
        elif len(cut) > 1:
            sites = ", ".join(f"{rel(p[0])}:{g[p[0]][p[1]][0].line}" for p in cut)
            text += f"Removing the imports of {rel(first[1])} ({sites}) {after}. "
        else:
            head, *more = g[first[0]][first[1]]
            also = f" (and the one{'s' if len(more) > 1 else ''} on line{'s' if len(more) > 1 else ''} {', '.join(str(e.line) for e in more)})" if more else ""
            f, reader = fact[first], rel(first[0])
            text += f'Removing the import of "{head.spec}" at {rel(head.source)}:{head.line}{also} {after}. '
            if f.later:
                text += f"It brings in {_names(names)}, which {reader} reads only inside functions. "
            elif f.load:
                text += f"It brings in {_names(names)}, which {reader} reads while it loads (line {min(f.load.values())}). "
            elif f.kept:
                text += f"It is {f.kept}. "
            elif names:
                text += f"It brings in {_names(names)}. "
        if wrong is not None:
            up, down = against(wrong)
            text += f'{rel(wrong[0])} ("{up}") importing {rel(wrong[1])} ("{down}") goes against [layers], which lists "{down}" below "{up}". '
        risks = [
            (rel(v), line, name, kind, rel(declarer))
            for v, w in pairs
            if v in tables
            for e in g[v][w]
            if (r := tables[v].get((e.line, e.spec)))
            for name, (declarer, declared) in e.names.items()
            if (line := r.load.get(name) or r.load.get("*")) and declarer in infos and (kind := late(infos[declarer], declared))
        ]
        if risks:
            reader, line, name, kind, declarer = min(risks)
            more = f"; {len(risks) - 1} more such read{'s' if len(risks) > 2 else ''}" if len(risks) > 1 else ""
            what, it = (f"{kind} of {declarer}", "it") if name == "default" else (f"{name}, {kind} of {declarer},", name)
            text += (
                f"Load-order risk: {reader} reads {what} while it loads (line {line}{more}). "
                f"If {declarer} loads first, {it} is not set yet: native ESM throws, and a bundle reads undefined. "
            )
        shown = ", ".join(rel(p) for p in comp[:LISTED]) + (f" and {len(comp) - LISTED} more" if len(comp) > LISTED else "")
        text += f"Files: {shown}."
        # The finding counts on every import the text names: the loop drawn and the cut.
        named = {(e.source, e.line) for e in imports} | {(v, g[v][w][0].line) for v, w in zip(loop, loop[1:])}
        if risks:
            named.add((repo / reader, line))  # the load-time read the text names
        sites = [{"path": str(p), "line": n} for p, n in sorted(named - {(at.source, at.line)}, key=lambda s: (rel(s[0]), s[1]))]
        findings.append(Finding(str(at.source), at.line, at.line, 1, RULE, text, "warning", tool_id, stakes="bug" if risks else None, sites=sites))
    findings.sort(key=lambda f: (f.path, f.line))
    return findings, files


class ImportCycleTool(RepoTool):
    rules = (RULE,)

    def __init__(self, root: Path) -> None:
        super().__init__(
            id="srcly-import-cycles",
            tool="srcly-import-cycles",
            label="srcly import cycles",
            source="srcly defaults",
            root=root,
            extensions=EXTENSIONS,
            timeout=timeout_for("srcly-import-cycles"),
            # `[layers]` ranks the cut.
            signature_paths=(srcly_config.load(root).repo / srcly_config.FILE_NAME,),
        )

    def check(self):
        deadline = time.monotonic() + self.timeout
        findings, files = analyze(self.repo, deadline, self.id)
        # A cycle that crosses the folder is listed when its finding's import sits inside it.
        checked = [str(p) for p in files if self.inside(p) and kept(self.repo, p)]
        return [f for f in findings if self.inside(f.path)], checked
