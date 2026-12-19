"""
``srcly trace`` and ``srcly impact``: the data-flow engine from a terminal.

The CLI starts the engine itself (no web server), anchors at a symbol or a
position, and prints the engine's own answer as compact markdown: origins,
ends, a short path per pair, every stop, and the functions crossed. The status
is always printed; ``ok`` means proven. Nothing here adds facts the engine did
not give.
"""

from __future__ import annotations

import heapq
import json
import os
import re
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

from app.services import affected
from app.services.dataflow import availability
from app.services.dataflow.engine import EngineError, EngineRegistry
from app.services.symbols import refs

TS_SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
TS_ROOT_FILES = ("tsconfig.json", "jsconfig.json", "package.json")
PY_ROOT_FILES = ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "manage.py")
# A path longer than this inside one function folds to its first and last steps.
FOLD_STEPS = 6
# The web view folds a function at 40 boxes.
FOLD_BOXES = 40
STOP_KINDS = ("boundary", "frontier")
MORE = "(`--all` for every row, `--format json` for the full result)"
PRIMITIVES = {"string", "number", "boolean", "bigint", "symbol", "undefined", "null", "str", "int", "float", "bool", "None"}


CLI_QUERY_TIMEOUT = 120.0
"""Seconds of engine silence one `srcly trace` or `srcly impact` query may take, at least."""


class TraceError(Exception):
    """A failure the CLI prints and exits on. ``status`` 2 is an ambiguous or bad request, 1 any other."""

    def __init__(self, message: str, status: int = 1, code: str = ""):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


# -- where to run ---------------------------------------------------------------


def parse_target(text: str) -> tuple[Path, Optional[int], Optional[int]]:
    """``path[:line[:col]]``."""
    match = re.match(r"^(.*?)(?::(\d+))?(?::(\d+))?$", text)
    assert match
    line = int(match[2]) if match[2] else None
    col = int(match[3]) if match[3] else None
    return Path(match[1]).resolve(), line, col


def language_of(file: Path) -> str:
    if file.suffix == ".py":
        return "python"
    if file.name.endswith(TS_SUFFIXES) and not file.name.endswith(".d.ts"):
        return "typescript"
    raise TraceError(f"{file.name}: unsupported language. Trace reads TypeScript, TSX, JavaScript and Python files.")


def find_root(file: Path, root: Optional[str]) -> Path:
    """``--root``, else the nearest folder above ``file`` with a project file for its language."""
    if root:
        found = Path(root).resolve()
        if not file.is_relative_to(found):
            raise TraceError(f"{file} is outside --root {found}")
        return found
    names = PY_ROOT_FILES if file.suffix == ".py" else TS_ROOT_FILES
    for folder in file.parents:
        if any((folder / name).is_file() for name in names):
            return folder
    raise TraceError(f"{file} is outside a project: no {' or '.join(names)} in a folder above it. Pass --root.")


class Session:
    """One engine for one root, closed on exit."""

    def __init__(self, root: Path, language: str):
        self.root = root
        self.registry = EngineRegistry()
        # A command-line run has one person waiting for one answer, and one query on a large project
        # takes longer than the app's 30 s. The limit is for silence, and it grows with the project.
        self.timeout = max(CLI_QUERY_TIMEOUT, 0.25 * availability.count_source_files(root, language=language))
        found = self.registry.probe(root)
        if not found.available:
            raise TraceError(f"Data flow not analyzed ({found.reason}): {found.message}")
        if found.language != language:
            raise TraceError(
                f"{root} is analyzed as {found.language}, but the file is {language}. Pass --root with the file's own project folder."
            )

    def query(self, op: str, params: dict) -> dict:
        try:
            return self.registry.query(self.root, op, params, timeout=self.timeout)
        except EngineError as exc:
            raise TraceError(f"Data flow not analyzed ({exc.code}): {exc.message}", code=exc.code) from None

    def close(self) -> None:
        self.registry.close_all()


def progress(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


# -- declarations by name (tree-sitter) -------------------------------------------


@dataclass
class Decl:
    name: str
    kind: str
    line: int
    column: int


def _parser(file: Path):
    from tree_sitter import Parser

    if file.suffix == ".py":
        from app.services.python.python_analysis import PYTHON_LANGUAGE

        return Parser(PYTHON_LANGUAGE)
    from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE

    return Parser(TSX_LANGUAGE if file.suffix in (".tsx", ".jsx", ".js", ".mjs", ".cjs") else TYPESCRIPT_LANGUAGE)


def _walk(node) -> Iterable[Any]:
    stack = [node]
    while stack:
        item = stack.pop()
        yield item
        stack.extend(reversed(item.children))


def _inside(node, types: tuple[str, ...]) -> bool:
    parent = node.parent
    while parent is not None:
        if parent.type in types:
            return True
        parent = parent.parent
    return False


def _ts_kind(node) -> Optional[str]:
    parent = node.parent
    if parent is None:
        return None
    ptype = parent.type
    if ptype in ("function_declaration", "generator_function_declaration") and parent.child_by_field_name("name") == node:
        return "function"
    if ptype in ("class_declaration", "abstract_class_declaration") and parent.child_by_field_name("name") == node:
        return "class"
    if ptype == "method_definition" and parent.child_by_field_name("name") == node:
        return "method"
    if ptype == "public_field_definition" and parent.child_by_field_name("name") == node:
        return "field"
    if ptype == "property_signature" and parent.child_by_field_name("name") == node:
        return "type member"
    if ptype == "variable_declarator" and parent.child_by_field_name("name") == node:
        value = parent.child_by_field_name("value")
        return "function" if value is not None and value.type in ("arrow_function", "function_expression", "function") else "variable"
    if ptype in ("required_parameter", "optional_parameter") and parent.child_by_field_name("pattern") == node:
        return "parameter"
    if ptype == "arrow_function" and parent.child_by_field_name("parameter") == node:
        return "parameter"
    if node.type == "shorthand_property_identifier_pattern" or (ptype == "pair_pattern" and parent.child_by_field_name("value") == node):
        return "parameter" if _inside(node, ("formal_parameters",)) else "variable"
    if ptype == "array_pattern":
        return "parameter" if _inside(node, ("formal_parameters",)) else "variable"
    return None


def _py_kind(node) -> Optional[str]:
    parent = node.parent
    if parent is None:
        return None
    ptype = parent.type
    in_class = parent.parent is not None and parent.parent.type == "block" and _inside(parent, ("class_definition",))
    if ptype == "function_definition" and parent.child_by_field_name("name") == node:
        return "method" if in_class else "function"
    if ptype == "class_definition" and parent.child_by_field_name("name") == node:
        return "class"
    if ptype == "parameters" or (ptype in ("typed_parameter", "default_parameter", "typed_default_parameter") and parent.children[0] == node):
        return "parameter"
    if ptype == "assignment" and parent.child_by_field_name("left") == node:
        owner = parent.parent.parent if parent.parent is not None else None
        if owner is not None and owner.type == "block" and owner.parent is not None and owner.parent.type == "class_definition":
            return "field"
        return "variable"
    if ptype == "attribute" and parent.child_by_field_name("attribute") == node:
        grand = parent.parent
        if grand is not None and grand.type == "assignment" and grand.child_by_field_name("left") == parent:
            return "field"
    return None


def _col(lines: list[bytes], point: tuple[int, int]) -> int:
    """tree-sitter's (row, UTF-8 byte column) as the engine's 1-based column, in UTF-16 units (#742)."""
    row, byte = point
    prefix = lines[row][:byte] if row < len(lines) else b""
    return len(prefix.decode("utf-8", "replace").encode("utf-16-le")) // 2 + 1


def declarations(file: Path, name: Optional[str] = None) -> list[Decl]:
    """Where ``name`` (or any name) is declared in ``file``: functions, classes, methods, fields, variables, parameters."""
    source = file.read_bytes()
    tree = _parser(file).parse(source)
    python = file.suffix == ".py"
    lines = source.split(b"\n")
    found: dict[tuple[int, str], Decl] = {}
    for node in _walk(tree.root_node):
        if node.type == "string" and not python:
            # A quoted member name (`'aria-label': string`) names the member without its quotes (#816).
            text = node.text.decode("utf-8", "replace")[1:-1]
        elif node.type in ("identifier", "property_identifier", "type_identifier", "shorthand_property_identifier_pattern"):
            text = node.text.decode("utf-8", "replace")
        else:
            continue
        if name is not None and text != name:
            continue
        kind = _py_kind(node) if python else _ts_kind(node)
        if kind is None or (name is None and kind == "type member"):
            continue
        line = node.start_point[0] + 1
        # One declaration per name and line: `const f = () => …` is one function.
        found.setdefault((line, text), Decl(text, kind, line, _col(lines, node.start_point)))
    return sorted(found.values(), key=lambda d: (d.line, d.column))


def member_reads(file: Path, name: str) -> list[tuple[int, int, int, str, int]]:
    """Every ``x.name`` (``x?.name``) in a TypeScript file: (line, start col, end col, text, the name's col) for a field with no declaration evidence."""
    source = file.read_bytes()
    tree = _parser(file).parse(source)
    lines = source.split(b"\n")
    out = []
    for node in _walk(tree.root_node):
        if node.type != "member_expression":
            continue
        prop = node.child_by_field_name("property")
        if prop is None or prop.text.decode() != name or node.start_point[0] != node.end_point[0]:
            continue
        out.append((node.start_point[0] + 1, _col(lines, node.start_point), _col(lines, node.end_point), node.text.decode(), _col(lines, prop.start_point)))
    return out


# -- anchoring ------------------------------------------------------------------


@dataclass
class Anchor:
    params: dict
    """The ``anchorGraph`` params without the direction."""
    title: str


def ambiguous(file: Path, name: str, found: list[Decl], command: str) -> TraceError:
    lines = [f"`{name}` is declared {len(found)} times in {file.name}. Pick one with a line:", ""]
    lines += [f"- {d.kind} `{d.name}` line {d.line}: `{command} {file}:{d.line} --symbol {d.name}`" for d in found]
    return TraceError("\n".join(lines), status=2)


def resolve(session: Session, file: Path, rel: str, line: Optional[int], col: Optional[int], symbol: Optional[str], command: str) -> Anchor:
    """The anchor for a symbol (by name, with or without a line) or a position."""
    if symbol and line:
        return Anchor({"file": rel, "name": symbol, "line": line}, f"{symbol} ({rel}:{line})")
    if line and col:
        caret = {"startLine": line, "startColumn": col, "endLine": line, "endColumn": col}
        picked = session.query("selectExpression", {"file": rel, "span": caret})
        candidates = [c for c in picked.get("candidates") or [] if c.get("evidence")]
        if not candidates:
            raise TraceError(f"No traceable expression at {rel}:{line}:{col} ({picked.get('reason') or 'no evidence'}).")
        best = candidates[0]
        return Anchor({"file": rel, "span": best["span"], "text": best["text"]}, f"`{best['text']}` ({rel}:{line}:{best['span']['startColumn']})")
    if symbol:
        found = declarations(file, symbol)
        if not found:
            raise TraceError(f"No declaration of `{symbol}` in {rel}. Pass a line (`{rel}:<line> --symbol {symbol}`) to anchor a use.")
        if len(found) > 1:
            raise ambiguous(file, symbol, found, command)
        decl = found[0]
        return Anchor({"file": rel, "name": decl.name, "line": decl.line}, f"{decl.kind} {decl.name} ({rel}:{decl.line})")
    if line:
        found = [d for d in declarations(file) if d.line == line]
        if len(found) == 1:
            decl = found[0]
            return Anchor({"file": rel, "name": decl.name, "line": decl.line}, f"{decl.kind} {decl.name} ({rel}:{decl.line})")
        names = ", ".join(f"`{d.name}` ({d.kind})" for d in found) or "nothing"
        raise TraceError(f"Line {line} declares {names}. Pass --symbol NAME or a column ({rel}:{line}:<col>).", status=2)
    raise TraceError("Pass --symbol NAME, or a position as path:line:col.", status=2)


# -- reading a graph ------------------------------------------------------------


class Graph:
    def __init__(self, result: dict):
        self.result = result
        self.nodes = {n["id"]: n for n in result.get("nodes") or []}
        self.out: dict[str, list[dict]] = {}
        self.into: dict[str, list[dict]] = {}
        for edge in result.get("edges") or []:
            self.out.setdefault(edge["source"], []).append(edge)
            self.into.setdefault(edge["target"], []).append(edge)
        self.anchor = next((n["id"] for n in self.nodes.values() if n["kind"] == "anchor"), None)

    def boxes(self) -> list[dict]:
        return [n for n in self.nodes.values() if n["kind"] != "scope"]

    def origins(self) -> list[dict]:
        """The engine's origins, then upstream literals and parameters nothing flows into (a parameter no caller fills)."""
        named = [n for n in self.boxes() if n["kind"] == "origin"]
        leaves = [
            n for n in self.boxes()
            if n["side"] == "up" and n["kind"] == "value" and n.get("elementKind") in ("literal", "parameter") and not self.into.get(n["id"]) and self.out.get(n["id"])
        ]
        return named + leaves

    def ends(self) -> list[dict]:
        """The engine's terminals, then downstream boxes that flow nowhere (a return no caller reads)."""
        named = [n for n in self.boxes() if n["kind"] == "terminal"]
        leaves = [
            n for n in self.boxes()
            if n["side"] == "down" and n["kind"] in ("value", "transform", "control") and not self.out.get(n["id"]) and n.get("elementKind") == "return"
        ]
        return named + leaves

    def stops(self) -> list[dict]:
        return [n for n in self.boxes() if n["kind"] in STOP_KINDS]

    def calls_of_anchor(self) -> list[dict]:
        """The calls whose callee is the anchor's own value (`runDelete(id)` for `const runDelete = useAction(…)`),
        through the names it is held under. A call that discards its result has no end, but it is still a caller."""
        calls, seen, queue = [], {self.anchor}, deque([self.anchor])
        while queue:
            for edge in self.out.get(queue.popleft(), []):
                node = self.nodes.get(edge["target"])
                if edge["kind"] != "references" or not node or node["id"] in seen or node.get("side") == "up":
                    continue
                seen.add(node["id"])
                if node.get("elementKind") == "call":
                    calls.append(node)
                elif node.get("elementKind") in ("value", "alias"):
                    queue.append(node["id"])
        return calls

    def scopes(self) -> list[dict]:
        return [n for n in self.nodes.values() if n["kind"] == "scope"]

    def reach(self, start: str, proven_only: bool = False) -> set[str]:
        seen = {start}
        queue = deque([start])
        while queue:
            for edge in self.out.get(queue.popleft(), []):
                if proven_only and edge["status"] not in ("proven", "structural"):
                    continue
                if edge["target"] not in seen:
                    seen.add(edge["target"])
                    queue.append(edge["target"])
        return seen

    def path(self, start: str, end: str) -> Optional[list[tuple[Optional[dict], str]]]:
        """The drawn route as (incoming edge, node id) steps, or None. A structural link costs more than a traced one."""
        best = {start: 0}
        back: dict[str, tuple[str, dict]] = {}
        heap = [(0, 0, start)]
        tick = 0
        while heap:
            cost, _, current = heapq.heappop(heap)
            if current == end:
                break
            if cost > best.get(current, cost):
                continue
            # A structural link (a declaration to its own parameter) is syntax, not flow: walk it either way.
            links = [(e, e["target"]) for e in self.out.get(current, [])]
            links += [(e, e["source"]) for e in self.into.get(current, []) if e["status"] == "structural"]
            for edge, target in links:
                # A declaration's own `returns` link is a shortcut with nothing traced on it: take it only when no traced route exists.
                step = cost + (1000 if edge["kind"] == "returns" else 5 if edge["status"] == "structural" else 1)
                if step < best.get(target, step + 1):
                    best[target] = step
                    back[target] = (current, edge)
                    tick += 1
                    heapq.heappush(heap, (step, tick, target))
        if end not in best:
            return None
        steps: list[tuple[Optional[dict], str]] = []
        node = end
        while node != start:
            prev, via = back[node]
            steps.append((via, node))
            node = prev
        steps.append((None, start))
        return list(reversed(steps))

    def hops(self) -> dict[str, int]:
        """Undirected distance of each box from the anchor."""
        if self.anchor is None:
            return {}
        dist = {self.anchor: 0}
        queue = deque([self.anchor])
        while queue:
            current = queue.popleft()
            for edge in self.out.get(current, []) + self.into.get(current, []):
                other = edge["target"] if edge["source"] == current else edge["source"]
                if other not in dist:
                    dist[other] = dist[current] + 1
                    queue.append(other)
        return dist


def where(node: dict) -> str:
    return f"{node['file']}:{node['line']}"


def clip(text: str, size: int = 70) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= size else text[: size - 1] + "…"


def kind_of(node: dict) -> str:
    return node.get("elementKind") or node.get("detail") or node["kind"]


def _capped(items: list, limit: int, render, noun: str) -> list[str]:
    lines = [render(item) for item in items[:limit]]
    if len(items) > limit:
        lines.append(f"- … {len(items) - limit} more {noun} {MORE}")
    return lines


def _step_lines(graph: Graph, steps: list[tuple[Optional[dict], str]]) -> list[str]:
    rows = []
    for edge, node_id in steps:
        node = graph.nodes[node_id]
        op = node["kind"] if edge is None else edge["kind"] + (f" .{edge['label']}" if edge.get("label") else "")
        if edge is not None and edge["status"] not in ("proven", "structural"):
            op += f" ({edge['status']})"
        rows.append((node.get("parent"), f"    {where(node)}  {op}  {clip(node['label'], 60)}"))
    # Fold a long run inside one function to its first and last steps.
    out: list[str] = []
    i = 0
    while i < len(rows):
        j = i
        while j < len(rows) and rows[j][0] == rows[i][0]:
            j += 1
        run = rows[i:j]
        if len(run) > FOLD_STEPS:
            scope = graph.nodes.get(run[0][0] or "", {}).get("label", "?")
            out += [r[1] for r in run[:2]] + [f"    … {len(run) - 4} steps in {scope}"] + [r[1] for r in run[-2:]]
        else:
            out += [r[1] for r in run]
        i = j
    return out


def status_line(result: dict) -> str:
    budget = (result.get("coverage") or {}).get("budget") or {}
    parts = [f"status `{result['outcome']}`"]
    if result.get("reason"):
        parts.append(f"reason `{result['reason']}`")
    parts.append(f"null-proof {'yes' if result.get('nullProof') else 'no'}")
    if budget.get("exhausted"):
        parts.append(f"budget exhausted ({budget.get('used')}/{budget.get('limit')})")
    return " · ".join(parts)


def render_trace(result: dict, title: str, limit: int, depth: Optional[int]) -> str:
    graph = Graph(result)
    anchor = result.get("anchor") or {}
    lines = [f"# Trace {title}", ""]
    lines.append(f"- anchor `{clip(anchor.get('text', ''), 80)}` {anchor.get('file')}:{(anchor.get('span') or {}).get('startLine')} ({anchor.get('typeText') or anchor.get('kind')})")
    lines.append(f"- direction {result.get('direction')} · {status_line(result)}")
    if result["outcome"] in ("unsupported", "not-analyzed", "budget"):
        anchor_node = graph.nodes.get(graph.anchor or "", {})
        lines.append(f"- not traced: {anchor_node.get('note') or result.get('reason') or result['outcome']}")
        return "\n".join(lines) + "\n"
    dist = graph.hops()
    hidden = 0

    def keep(items: list[dict]) -> list[dict]:
        nonlocal hidden
        if depth is None:
            return items
        near = [n for n in items if dist.get(n["id"], 0) <= depth]
        hidden += len(items) - len(near)
        return near

    # Ranked: an origin that is not a literal, and the engine's own ends, first; then the nearest to the anchor.
    # On explorEDA's `boundedDomain` the first 12 of 74 origins were chart literals (`0`, `1`, `"symlog"`).
    origins = sorted(keep(graph.origins()), key=lambda n: (n.get("elementKind") == "literal", dist.get(n["id"], 0)))
    ends = sorted(keep(graph.ends()), key=lambda n: (n["kind"] != "terminal", dist.get(n["id"], 0)))
    stops = sorted(keep(graph.stops()), key=lambda n: dist.get(n["id"], 0))
    row = lambda n: f"- {kind_of(n)} `{clip(n['label'])}` {where(n)}" + ("" if n["status"] == "proven" else f" ({n['status']})")  # noqa: E731
    lines += ["", f"## Origins ({len(origins)})"]
    lines += _capped(origins, limit, row, "origins") or ["- none drawn"]
    lines += ["", f"## Ends ({len(ends)})"]
    lines += _capped(ends, limit, row, "ends") or ["- none drawn"]

    # Every origin→end pair runs through the anchor, so a pair's path is its origin's path in plus its end's path out.
    anchor_id = graph.anchor
    ins = [o for o in origins if o["id"] != anchor_id]
    outs = [e for e in ends if e["id"] != anchor_id]
    pairs = max(len(ins), 1) * max(len(outs), 1) if ins or outs else 0
    lines += ["", f"## Paths ({pairs:,} origin→end pairs: {len(ins)} in × {len(outs)} out; a pair's path is its in, then its out)"]
    previous: list = []
    for label, items, forward in (("in", ins, False), ("out", outs, True)):
        for node in items[:limit]:
            steps = (graph.path(anchor_id, node["id"]) if forward else graph.path(node["id"], anchor_id)) if anchor_id else None
            lines.append(f"- {label}: {clip(node['label'], 50)} {where(node)}")
            if not steps:
                lines.append("    no drawn route joins it to the anchor")
                continue
            # Paths out share their start, paths in their end: print only where one parts from the one before.
            ids = [step[1] for step in (steps if forward else steps[::-1])]
            shared = 0
            while shared < min(len(ids), len(previous)) and ids[shared] == previous[shared]:
                shared += 1
            previous = ids
            if 3 <= shared < len(steps):
                if forward:
                    lines.append(f"    (the first {shared} steps as above)")
                    lines += _step_lines(graph, steps[shared:])
                else:
                    lines += _step_lines(graph, steps[: len(steps) - shared])
                    lines.append(f"    (then the last {shared} steps as above)")
            else:
                lines += _step_lines(graph, steps)
        if len(items) > limit:
            lines.append(f"- … {len(items) - limit} more paths {label} {MORE}")
        previous = []

    lines += ["", f"## Stops ({len(stops)})"]
    stop_row = lambda n: f"- {stop_text(n)}" + (f": {clip(n['note'], 160)}" if n.get("note") else "")  # noqa: E731
    lines += _capped(stops, limit, stop_row, "stops") or ["- none"]

    scopes = graph.scopes()
    counts: dict[str, int] = {}
    for n in graph.boxes():
        counts[n.get("parent") or ""] = counts.get(n.get("parent") or "", 0) + 1
    lines += ["", f"## Functions crossed ({len(scopes)})"]
    scope_row = lambda s: f"- {s.get('role') or 'function'} `{s['label']}` {where(s)} ({counts.get(s['id'], 0)} boxes{', folded' if counts.get(s['id'], 0) > FOLD_BOXES else ''})"  # noqa: E731
    lines += _capped(scopes, limit, scope_row, "functions")
    if hidden:
        lines += ["", f"_{hidden} origins, ends or stops are past --depth {depth} and hidden._"]
    return "\n".join(lines) + "\n"


# -- effects --------------------------------------------------------------------

FAMILY_TITLES = [("input", "Reads"), ("write", "Writes"), ("external", "Calls out"), ("throw", "Throws"), ("timer", "Timers"), ("promise", "Promises")]


def render_effects(result: dict, limit: int) -> str:
    callable_ = result.get("callable") or {}
    head = f"## {callable_.get('kind', 'function')} `{callable_.get('name')}` {callable_.get('file')}:{callable_.get('line')}"
    lines = [head, ""]
    if result["outcome"] in ("unsupported", "not-analyzed"):
        return "\n".join(lines + [f"- not analyzed: {result.get('reason') or result['outcome']}", ""])
    facts, frontiers = result.get("facts") or [], result.get("frontiers") or []
    complete = result.get("coverage") == "complete-for-supported-scope"
    if facts:
        pure = "no"
    elif complete:
        pure = "yes (no effect found, no frontier)"
    else:
        pure = f"not proven ({len(frontiers)} frontiers)"
    lines.append(f"- status `{result['outcome']}` · coverage `{result.get('coverage')}` · pure: {pure}{' · async' if callable_.get('async') else ''}")
    for family, title in FAMILY_TITLES:
        own = [f for f in facts if f["family"] == family]
        if not own:
            continue
        lines.append(f"- {title} ({len(own)}):")
        row = lambda f: f"  - {f['kind']} `{clip(f['label'], 60)}` {f['witness']['file']}:{f['witness']['line']}" + (  # noqa: E731
            f" via {' → '.join(v['callable'] for v in f['via'])}" if f["via"] else ""
        ) + ("" if f["status"] == "proven" else " (partial: named by syntax)") + ("" if f["activation"] == "direct" else f" [{f['activation']}]")
        lines += [("  " + item) if item.startswith("- …") else item for item in _capped(own, limit, row, title.lower())]
    handling = result.get("resultHandling") or []
    if handling:
        lines.append(f"- Promise handling ({len(handling)}): " + ", ".join(f"`{clip(h['callee'], 30)}` {h['handling']} ({h['witness']['line']})" for h in handling[:limit]))
    if frontiers:
        lines.append(f"- Not followed ({len(frontiers)}):")
        row = lambda f: f"  - {f['reason']} `{clip(f['label'], 60)}` {f['witness']['file']}:{f['witness']['line']}"  # noqa: E731
        lines += _capped(frontiers, limit, row, "frontiers")
    if not facts and not frontiers:
        lines.append("- no effects found")
    return "\n".join(lines) + "\n"


def run_effects(session: Session, file: Path, rel: str, line: Optional[int], col: Optional[int], symbol: Optional[str], limit: int, command: str) -> tuple[str, Any]:
    targets: list[tuple[int, Optional[int]]] = []
    if line:
        targets = [(line, col)]
    elif symbol:
        found = [d for d in declarations(file, symbol) if d.kind in ("function", "method")]
        if not found:
            raise TraceError(f"No function or method named `{symbol}` in {rel}.")
        if len(found) > 1:
            raise ambiguous(file, symbol, found, command + " --effects")
        targets = [(found[0].line, found[0].column)]
    else:
        targets = [(d.line, d.column) for d in declarations(file) if d.kind in ("function", "method")]
        if not targets:
            raise TraceError(f"No functions in {rel}.")
    results, seen = [], set()
    for at_line, at_col in targets:
        progress(f"effects at {rel}:{at_line}")
        result = session.query("functionEffects", {"file": rel, "line": at_line, **({"column": at_col} if at_col else {})})
        span = json.dumps((result.get("callable") or {}).get("span"), sort_keys=True)
        if span in seen:
            continue
        seen.add(span)
        results.append(result)
    text = f"# Effects in {rel}\n\n" + "\n".join(render_effects(r, limit) for r in results)
    return text, results


# -- impact ---------------------------------------------------------------------


def _ends_from(graph: Graph, starts: Iterable[str]) -> tuple[list[dict], list[dict], list[dict]]:
    """Ends reached along proven steps only, ends reached only through a partial step, and stops reached either way."""
    proven: set[str] = set()
    every: set[str] = set()
    for start in starts:
        proven |= graph.reach(start, proven_only=True)
        every |= graph.reach(start)
    ends_ids = {n["id"] for n in graph.ends()}
    ends = [graph.nodes[i] for i in proven if i in ends_ids]
    weak = [graph.nodes[i] for i in every - proven if i in ends_ids]
    stops = [graph.nodes[i] for i in every if graph.nodes[i]["kind"] in STOP_KINDS]
    return sorted(ends, key=where), sorted(weak, key=where), sorted(stops, key=where)


def stop_text(n: dict) -> str:
    """A stop's reason, place and what is there; the source line when the engine's label is only its note."""
    label = n["label"]
    if label == n.get("note"):
        try:
            label = Path(n["absPath"]).read_text(encoding="utf-8").splitlines()[n["line"] - 1].strip()
        except (OSError, IndexError):
            pass
    return f"{n.get('reason') or n['kind']} at {where(n)} `{clip(label, 60)}`"


def render_impact_function(graph: Graph, title: str, limit: int) -> str:
    result = graph.result
    ok = result["outcome"] == "ok"
    lines = [f"# Impact of {title}", "", f"- {status_line(result)}"]
    params = [graph.nodes[e["target"]] for e in graph.out.get(graph.anchor, []) if e["kind"] == "parameter"]
    returns = [graph.nodes[e["target"]] for e in graph.out.get(graph.anchor, []) if e["kind"] == "returns"]
    calls = [graph.nodes[e["target"]] for e in graph.out.get(graph.anchor, []) if e["kind"] == "used-by"]
    check: dict[str, str] = {}
    safe: list[str] = []
    # A stop or a partial end → who reaches it.
    unproven: dict[str, list[str]] = {}
    row = lambda n: f"  - {kind_of(n)} `{clip(n['label'])}` {where(n)}" + ("" if n["status"] == "proven" else f" ({n['status']})")  # noqa: E731

    def note(ends: list[dict], weak: list[dict], stops: list[dict], who: str) -> None:
        for n in ends:
            check[where(n)] = f"{kind_of(n)} `{clip(n['label'], 50)}`"
        for n in weak:
            unproven.setdefault(f"reached only through a partial step: {kind_of(n)} at {where(n)} `{clip(n['label'], 50)}`", []).append(who)
        for n in stops:
            unproven.setdefault(stop_text(n), []).append(who)

    lines += ["", f"## Parameters ({len(params)})"]
    for param in params:
        ends, weak, stops = _ends_from(graph, [param["id"]])
        # Fields read off the parameter, not methods called on it.
        reads = [n for n in graph.boxes() if param.get("symbol") and n.get("symbol") == param["symbol"] and n.get("field")]
        fields = sorted({n["field"] for n in reads if "=>" not in (n.get("typeText") or "")})
        props = {e["label"] for e in graph.into.get(param["id"], []) + graph.out.get(param["id"], []) if e["kind"] == "prop-read" and e.get("label")}
        fields += sorted(props - set(fields))
        if {t.strip() for t in (param.get("typeText") or "object").split("|")} <= PRIMITIVES:
            fields = []  # `.split` on a string is a method, not a field the caller passes
        counts = f"{len(ends)} proven ends, {len(weak)} through a partial step, {len(stops)} stops"
        lines.append(f"- `{param['label']}` ({param.get('typeText') or '?'}): {counts}")
        if fields:
            lines.append(f"  - fields read: {', '.join(f'`{f}`' for f in fields)} (a caller may stop passing the others)")
        lines += _capped(ends, limit, row, "ends")
        note(ends, weak, stops, f"parameter `{param['label']}`")
        if ok and not ends and not weak and not stops and not fields:
            safe.append(f"parameter `{param['label']}`: the body reads it nowhere")

    lines += ["", f"## Return ({len(returns)} return statements, {len(calls)} call sites)"]
    ret_ends, ret_weak, ret_stops = _ends_from(graph, [c["id"] for c in calls])
    lines += [f"- reaches {len(ret_ends)} proven ends in callers ({len(ret_weak)} more through a partial step):"]
    lines += _capped(ret_ends, limit, row, "ends")
    note(ret_ends, ret_weak, ret_stops, "return")
    if ok and calls and not ret_ends and not ret_weak and not ret_stops:
        safe.append("return value: no caller's result reaches an end")

    by_file: dict[str, list[str]] = {}
    for call in calls:
        scope = graph.nodes.get(call.get("parent") or "", {})
        by_file.setdefault(call["file"], []).append(f"{scope.get('label', '?')}:{call['line']}")
        check[where(call)] = f"call `{clip(call['label'], 50)}`"
    lines += ["", f"## Callers ({len(calls)})"]
    lines += [f"- {file}: {', '.join(sites)}" for file, sites in sorted(by_file.items())] or ["- none drawn"]
    for n in graph.stops():
        unproven.setdefault(stop_text(n), [])
    listed = [what + (f" (from {', '.join(dict.fromkeys(who))})" if who else "") for what, who in unproven.items()]
    return "\n".join(lines + _verdict(result, check, safe, listed, limit)) + "\n"


def _verdict(result: dict, check: dict[str, str], safe: list[str], unproven: list[str], limit: int) -> list[str]:
    lines = ["", "## Verdict"]
    if result["outcome"] != "ok":
        unproven.insert(0, f"the trace is `{result['outcome']}`, not `ok`: nothing below is safe by proof")
        safe = []
    lines.append(f"- Safe to change ({len(safe)}):")
    lines += [f"  - {s}" for s in safe] or ["  - nothing proven safe"]
    items = sorted(check.items())
    lines.append(f"- Check these {len(items)} places:")
    lines += [f"  - {at} {what}" for at, what in items[: limit * 2]]
    if len(items) > limit * 2:
        lines.append(f"  - … {len(items) - limit * 2} more {MORE}")
    lines.append(f"- Not proven ({len(unproven)}):")
    lines += [f"  - {u}" for u in unproven[: limit * 2]] or ["  - none"]
    if len(unproven) > limit * 2:
        lines.append(f"  - … {len(unproven) - limit * 2} more {MORE}")
    return lines


def render_impact_value(graphs: list[tuple[str, Graph]], title: str, limit: int, bound: Optional[list[dict]] = None) -> tuple[str, bool]:
    """A field, prop or variable: who writes it (upstream) and who reads it (downstream), across one or more read sites,
    and a type member's bound uses beside them. Also whether it drew any writer or reader."""
    lines = [f"# Impact of {title}", ""]
    check: dict[str, str] = {}
    unproven: list[str] = []
    writers: dict[str, str] = {}
    readers: dict[str, str] = {}
    callers: dict[str, str] = {}
    worst = "ok"
    order = ["ok", "assumed", "partial", "unsupported", "budget", "not-analyzed"]
    for site, graph in graphs:
        result = graph.result
        lines.append(f"- {site}: {status_line(result)}")
        if result["outcome"] not in order or order.index(result["outcome"]) > order.index(worst):
            worst = result["outcome"]
        for n in graph.origins():
            if n.get("elementKind") == "parameter":
                continue  # the reading function's own parameter, not a writer
            writers[where(n)] = f"{kind_of(n)} `{clip(n['label'], 50)}`"
        for n in graph.boxes():
            if n["side"] == "up" and any(k in (n.get("elementKind") or "") for k in ("binding", "assignment", "write", "pack")):
                writers[where(n)] = f"{kind_of(n)} `{clip(n['label'], 50)}`"
        for n in graph.ends():
            readers[where(n)] = f"{kind_of(n)} `{clip(n['label'], 50)}`"
        for n in graph.calls_of_anchor():
            callers[where(n)] = f"call `{clip(n['label'], 50)}`"
        for n in graph.stops():
            unproven.append(stop_text(n))
    lines += ["", f"## Writers ({len(writers)})"] + [f"- {at} {what}" for at, what in sorted(writers.items())[:limit]]
    if not writers:
        lines.append("- none drawn")
    lines += ["", f"## Readers ({len(readers)})"] + [f"- {at} {what}" for at, what in sorted(readers.items())[:limit]]
    if not readers:
        lines.append("- none drawn: each call under Callers discards its result or passes it nowhere drawn" if callers else "- none drawn")
    if callers:
        lines += ["", f"## Callers ({len(callers)})"] + [f"- {at} {what}" for at, what in sorted(callers.items())[:limit]]
        if len(callers) > limit:
            lines.append(f"- … {len(callers) - limit} more {MORE}")
    check.update(writers)
    check.update(readers)
    for at, what in callers.items():
        check.setdefault(at, what)  # a reader's row (`external-effect`) says more than `call`
    if bound:
        lines += ["", *_bound_lines(bound, limit)]
        for at, what in _bound_check(bound).items():
            check.setdefault(at, what)
    return "\n".join(lines + _verdict({"outcome": worst}, check, [], unproven, limit)) + "\n", bool(writers or readers or callers)


def member_uses(session: Session, rel: str, name: str, line: int) -> list[dict]:
    """
    Every use the checker binds to the type member ``name`` declared on ``rel:line`` (a field of an
    interface, a store action's entry in its state type): ``{file, line, column, kind, text}``, kind
    ``read``, ``call``, ``write`` or ``type``. A binding, not a traced value: ``s.updateChart`` binds to
    ``DataLayerState.updateChart``; ``crossfilter.updateChart``, another type's member, does not. An object
    literal's ``limits: …`` key is a declaration of its own and is not listed.
    """
    result = session.query("symbolRefs", {})
    wanted = {i for i, t in enumerate(result.get("targets") or []) if t["file"] == rel and t["name"] == name and t["line"] == line and t["scope"] == "member"}
    if not wanted:
        return []
    uses = []
    for f in result.get("files") or []:
        text = (session.root / f["file"]).read_text(encoding="utf-8", errors="replace").splitlines()
        for r in f["refs"]:
            if r.get("clause") or not ({r.get("target"), *(r.get("also") or [])} & wanted):
                continue
            source = text[r["line"] - 1].strip() if r["line"] <= len(text) else ""
            uses.append({"file": f["file"], "line": r["line"], "column": r["column"], "kind": r["kind"], "text": source})
    return sorted(uses, key=lambda u: (u["file"], u["line"], u["column"]))


def _bound_lines(bound: list[dict], limit: int) -> list[str]:
    counts: dict[str, int] = {}
    for b in bound:
        counts[b["kind"]] = counts.get(b["kind"], 0) + 1
    files = len({b["file"] for b in bound})
    kinds = ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
    lines = [
        f"## Uses the checker binds to this member ({len(bound)} in {files} {'file' if files == 1 else 'files'}: {kinds})",
        "TypeScript binds each of these names to this declaration (another type's same-named member is not listed).",
    ]
    lines += [f"- {b['file']}:{b['line']} {b['kind']} `{clip(b['text'], 80)}`" for b in bound[: limit * 2]]
    if len(bound) > limit * 2:
        lines.append(f"- … {len(bound) - limit * 2} more (see `--format json`)")
    return lines


def _bound_check(bound: list[dict]) -> dict[str, str]:
    """One place to check per line, with every kind of use on it (`next.limits = { ...next.limits }` writes and reads)."""
    kinds: dict[str, list[str]] = {}
    text: dict[str, str] = {}
    for b in bound:
        at = f"{b['file']}:{b['line']}"
        kinds.setdefault(at, [])
        if b["kind"] not in kinds[at]:
            kinds[at].append(b["kind"])
        text[at] = b["text"]
    return {at: f"{' and '.join(k)} `{clip(text[at], 50)}`" for at, k in kinds.items()}


def render_member(result: dict, title: str, bound: list[dict], limit: int, trace_one: str) -> str:
    """A type member (a field, a store action's entry in its state type) with no read in its own file to
    trace: the uses the checker binds to it. Each is a place to check; none is a traced value."""
    lines = [f"# Impact of {title}", "", f"- {status_line(result)}", "", *_bound_lines(bound, limit)]
    unproven = [f"bound by name resolution, not traced: what flows through each use is not proven. Trace one: `{trace_one}`"]
    return "\n".join(lines + _verdict({"outcome": "unsupported"}, _bound_check(bound), [], unproven, limit)) + "\n"


def impact_files(root: Path, rel: str, data: Any) -> set[str]:
    """
    The anchor's file and the files ``impact`` lists: a function's call sites, or a value's writers and
    readers. Only files inside ``root``.
    """
    files = {rel}
    for result in data if isinstance(data, list) else [data]:
        graph = Graph(result)
        calls = [graph.nodes[e["target"]] for e in graph.out.get(graph.anchor or "", []) if e["kind"] == "used-by"]
        for n in calls or [*graph.origins(), *graph.ends()]:
            if n.get("file") and (root / n["file"]).is_file():
                files.add(n["file"])
    return files


def _join(root: Path, rel: str, anchor: Anchor, data: Any, scoped: bool, limit: int, extra: frozenset = frozenset()) -> tuple[dict, str]:
    """
    Capabilities touched and tests to run, and the ``References`` section. The trace draws only the
    uses it can prove, so a value it cannot follow (a server function behind ``query()``) reads as
    "Readers (0)"; the references ``srcly refs`` binds by name are listed beside it.
    A declaration joins the files ``srcly refs`` gives for it,
    from the same index root: the Git root, or ``root`` when ``--root`` names it (``refs <query> <folder>``).
    The index is built after the trace's engine has closed. A position, or a name the index does not
    declare on that line, joins the files the impact lists, without building the index.
    """
    progress("capabilities and tests")
    index_root, [at] = (root, [rel]) if scoped else affected.git_root(root, [rel])
    name, line = anchor.params.get("name"), anchor.params.get("line")
    # Only a declaration the index holds has references to look up: a named use (`x.prisma`) skips the
    # repo-wide index. The index's own one-file read decides, so `impact` lists what `refs` does (#689).
    declared = bool(name and line) and refs.declared(index_root, at, name, line)
    found = refs.payload_of(index_root, at, name, line) if declared else None
    # A type member's bound uses (``extra``, ``root``-relative) touch their files too.
    if found is None:
        return affected.join(root, impact_files(root, rel, data) | set(extra)), ""
    _, more = (root, sorted(extra)) if scoped else affected.git_root(root, extra)
    return affected.join(index_root, refs.files(found) | set(more)), refs.render_references(found, limit)


def run_impact(session: Session, file: Path, rel: str, anchor: Anchor, limit: int) -> tuple[str, Any, bool, list[dict]]:
    """The impact text, its data, whether it answers (False for a value with no writer, no reader and
    no bound use drawn, or a trace the engine does not support), and a type member's bound uses."""
    progress(f"impact of {anchor.title}")
    result = session.query("anchorGraph", {**anchor.params, "direction": "both"})
    graph = Graph(result)
    anchor_node = graph.nodes.get(graph.anchor or "", {})
    if anchor_node.get("elementKind") in ("function-entry",) or any(e["kind"] in ("parameter", "returns", "used-by") for e in graph.out.get(graph.anchor or "", [])):
        # The `both` query builds the evidence this one reuses: asking `forward` alone gives fewer callers.
        forward = session.query("anchorGraph", {**anchor.params, "direction": "forward"})
        return render_impact_function(Graph(forward), anchor.title, limit), forward, True, []
    graphs = [(anchor.title, graph)]
    name, at = anchor.params.get("name"), anchor.params.get("line")
    missing = ""
    if result["outcome"] == "unsupported" and name and at and file.suffix != ".py" and any(d.kind == "type member" and d.line == at for d in declarations(file, name)):
        # A member declared in a type has no value of its own. The checker binds its uses in every file
        # (`s.updateChart` to the state type's `updateChart`, not to `crossfilter.updateChart`).
        progress(f"uses the checker binds to {name}")
        try:
            bound = member_uses(session, rel, name, at)
        except TraceError as exc:
            # The trace still answers: the bound uses are a part of their own, named when missing (#817).
            bound, missing = [], f"\n## Uses the checker binds to this member\n- {exc.message}\n"
        if bound:
            # The reads in its own file are traced as before (a props type's `props.label`), the member's
            # own only; the bound uses in every file are listed beside them.
            here = {(b["line"], b["column"]) for b in bound if b["file"] == rel and b["kind"] in ("read", "call")}
            sites = [m for m in member_reads(file, name) if (m[0], m[4]) in here]
            if not sites:
                first = next((b for b in bound if b["kind"] in ("read", "call")), bound[0])
                where_ = os.path.relpath(session.root / first["file"])
                trace_one = f"srcly impact {where_}:{first['line']}:{first['column']}"
                return render_member(result, anchor.title, bound, limit, trace_one), result, True, bound
            graphs = _trace_reads(session, rel, sites, limit, name)
            text, _ = render_impact_value(graphs, anchor.title, limit, bound)
            return text, [g.result for _, g in graphs], True, bound
    if result["outcome"] == "unsupported" and name and file.suffix != ".py":
        # A field or prop declared in a type has no value of its own: trace each `x.name` read instead.
        sites = member_reads(file, name)
        if not sites:
            return render_trace(result, anchor.title, limit, None) + missing, result, False, []
        graphs = _trace_reads(session, rel, sites, limit, name)
    text, drawn = render_impact_value(graphs, anchor.title, limit)
    return text + missing, [g.result for _, g in graphs], drawn, []


def _trace_reads(session: Session, rel: str, sites: list, limit: int, name: str) -> list[tuple[str, Graph]]:
    """Each ``x.name`` read of ``rel``, traced both ways (up to ``limit``)."""
    graphs = []
    for line, start, end, text, _ in sites[:limit]:
        span = {"startLine": line, "startColumn": start, "endLine": line, "endColumn": end}
        graphs.append((f"`{text}` {rel}:{line}", Graph(session.query("anchorGraph", {"file": rel, "span": span, "text": text, "direction": "both"}))))
    if len(sites) > limit:
        progress(f"{len(sites) - limit} more reads of .{name} not traced (--limit)")
    return graphs


def by_name(root: Path, name: str, limit: int) -> tuple[str, list[dict]]:
    """
    The fallback when ``impact`` draws nothing: every non-test place in the Git repository that spells
    ``name`` as a string or a property name (a zustand action read as ``s.updateChart``, a type field read
    as ``axis.limits``). Text matches, labelled so: the engine proved none of them.
    """
    from app.services.compare.git_refs import run_git
    from app.services.deps.common import is_test_path
    from app.services.symbols.path import name_sites, render_sites

    top, _ = affected.git_root(root, [])
    try:
        files = [f for f in run_git(top, "ls-files").splitlines() if not is_test_path(f)]
    except (Exception, SystemExit):
        return "", []
    # The anchor's own package first: a same-named key in another package or in docs is likelier unrelated.
    sub = root.resolve().relative_to(top.resolve()).as_posix() if root.resolve().is_relative_to(top.resolve()) else "."
    inside = "" if sub == "." else sub + "/"
    sites = sorted(name_sites(top, files, name), key=lambda s: not s[0].startswith(inside))
    found = render_sites(sites, name, limit * 2, "proof")
    rows = [{"file": f, "line": line, "kind": kind, "text": text} for f, line, kind, text in sites]
    return ("\n" + "\n".join(found) + "\n" if found else ""), rows


# -- entry ----------------------------------------------------------------------


def run(args) -> int:
    """``srcly trace`` / ``srcly impact``. Prints the result and returns the exit status."""
    impact = args.command == "impact" or getattr(args, "impact", False)
    joined = None
    stopped = None
    effects = getattr(args, "effects", False)
    file, line, col = parse_target(args.target)
    if getattr(args, "every", False):
        args.limit = 10**9
    try:
        if not file.is_file():
            raise TraceError(f"{file} is not a file.")
        language = language_of(file)
        root = find_root(file, args.root)
        rel = file.relative_to(root).as_posix()
        progress(f"Starting the data-flow engine for {root} ({language})…")
        session = Session(root, language)
        try:
            command = f"srcly {'impact' if impact else 'trace'}"
            if effects:
                text, data = run_effects(session, file, rel, line, col, args.symbol, args.limit, "srcly trace")
            else:
                anchor = resolve(session, file, rel, line, col, args.symbol, command)
                if impact:
                    try:
                        text, data, answered, bound = run_impact(session, file, rel, anchor, args.limit)
                    except TraceError as exc:
                        # A file the index reads but the TypeScript program leaves out (#1015): say why the
                        # flow is missing, then list the references the index holds, as `srcly refs` does.
                        if exc.code != "not-found":
                            raise
                        stopped = exc
                        text, data, answered, bound = exc.message + "\n", {"outcome": "not-analyzed"}, True, []
                else:
                    direction = "backward" if args.direction == "back" else args.direction
                    progress(f"tracing {anchor.title} {direction}")
                    data = session.query("anchorGraph", {**anchor.params, "direction": direction})
                    text = render_trace(data, anchor.title, args.limit, args.depth)
        finally:
            session.close()
        if impact and not effects:
            extra = frozenset(b["file"] for b in bound)
            joined, references = _join(root, rel, anchor, data, scoped=args.root is not None, limit=args.limit, extra=extra)
            name = anchor.params.get("name")
            if bound:
                joined = {**joined, "bound": bound}
            if not answered and name:
                found, rows = by_name(root, name, args.limit)
                text += found
                joined = {**joined, "byName": rows}
            text += references + "\n" + affected.render(joined)
            if stopped and not references:
                raise stopped
    except TraceError as exc:
        print(exc.message, file=sys.stderr)
        return exc.status
    outcomes = [d.get("outcome") for d in (data if isinstance(data, list) else [data])]
    if joined is not None:
        data = {**data, **joined} if isinstance(data, dict) else {"traces": data, **joined}
    if args.format == "json":
        print(json.dumps(data, indent=1))
    else:
        print(text, end="")
    # A type member the engine does not trace still answers when the checker binds its uses.
    if all(o in ("unsupported", "not-analyzed", "budget", "stale", "cancelled") for o in outcomes) and not (joined or {}).get("bound"):
        return 1
    return 0
