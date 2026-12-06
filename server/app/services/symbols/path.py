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


def _call_span(text: List[str], line: int, col: int) -> Optional[Tuple[int, int]]:
    """Lines of the call whose arguments hold the literal at ``line``:``col`` (1-based line). Walks
    back to the unclosed ``(`` and forward to its match, skipping strings and comments."""
    flat = "\n".join(text)
    starts = [0]
    for t in text:
        starts.append(starts[-1] + len(t) + 1)
    at = starts[line - 1] + col

    def scan(lo: int, hi: int):
        """Yields (index, char) for the code characters of flat[lo:hi]."""
        i, quote = lo, None
        while i < hi:
            c = flat[i]
            if quote:
                if c == "\\":
                    i += 2
                    continue
                if c == quote:
                    quote = None
            elif c in "\"'`":
                quote = c
            elif flat.startswith("//", i):
                i = flat.find("\n", i)
                i = hi if i < 0 else i
                continue
            elif flat.startswith("/*", i):
                i = flat.find("*/", i + 2)
                i = hi if i < 0 else i + 2
                continue
            else:
                yield i, c
            i += 1

    # The enclosing "(": the last one before the literal that is still open there.
    depth: List[int] = []
    for i, c in scan(starts[max(line - 40, 0)], at):
        if c in "([{":
            depth.append(i if c == "(" else -1)
        elif c in ")]}" and depth:
            depth.pop()
    opens = [i for i in depth if i >= 0]
    if not opens:
        return None
    open_at = opens[-1]
    level = 0
    for i, c in scan(open_at, len(flat)):
        if c in "([{":
            level += 1
        elif c in ")]}":
            level -= 1
            if level == 0:
                end = flat.count("\n", 0, i) + 1
                return flat.count("\n", 0, open_at) + 1, end
    return None


def registrations(idx: SymbolIndex, graph: CallGraph, src: Source, name: str) -> List[dict]:
    """Each non-test call that names ``name`` as a quoted literal and makes calls inside itself."""
    lit = re.compile(r"[\"'`]" + re.escape(name) + r"[\"'`]")
    S = idx.symbols
    found = []
    for file in sorted({s.file for s in S.values() if not idx.is_test(s)}):
        text = src.lines(file)
        for n, line in enumerate(text, 1):
            m = lit.search(line)
            if not m:
                continue
            span = _call_span(text, n, m.start())
            if not span:
                continue
            a, b = span
            holders = [s for s in S.values() if s.file == file and s.line <= n <= s.end_line and s.kind != "module"]
            units = {graph.unit_of(s.id) for s in holders} - {None}
            calls = sorted(
                {(lines[0], callee) for u in units for callee in graph.calls.get(u, ()) for lines in [[l for l in graph.sites[(u, callee)] if a <= l <= b]] if lines}
            )
            if calls:
                found.append({"file": file, "line": n, "end": b, "calls": [(c, l) for l, c in calls]})
    return found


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
    if funcs:
        entry = funcs[0]
        first = [(c, graph.sites[(entry, c)][0], S[entry].file) for c in graph.calls.get(entry, ())]
        label = f"{S[entry].qualified} ({S[entry].file}:{S[entry].line})"
        others = [f"{S[u].qualified} ({S[u].file}:{S[u].line})" for u in funcs[1:]]
    else:
        regs = registrations(idx, graph, src, name)
        if not regs:
            near = ", ".join(h.id for h in idx.search(name, limit=8, include_tests=False))
            return f"No function named {name!r} and no call registers it as a quoted name." + (f" Close names: {near}." if near else "")
        reg = regs[0]
        entry = ENTRY
        first = [(c, line, reg["file"]) for c, line in reg["calls"]]
        label = f"the `{name}` registration ({reg['file']}:{reg['line']}-{reg['end']})"
        others = [f"{r['file']}:{r['line']}" for r in regs[1:]]

    hops: Dict[str, int] = {}
    parent: Dict[str, Optional[str]] = {}
    q = deque()
    for c, _, _ in first:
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
    first_line = {c: (line, f) for c, line, f in reversed(first)}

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
        line, file = first_line[chain[0]]
        out.append(f"{label} calls {S[chain[0]].qualified} at line {line}:")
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
