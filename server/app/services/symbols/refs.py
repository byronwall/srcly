"""`srcly refs`: every declaration a name or id matches, and what references each one.

The terminal view of the symbol index (`/api/symbols/*`): an agent uses it to
map callers before it moves or deletes a symbol. A name matches every
declaration with that name, so copies of one type in several files show
side by side.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List

from app.services.symbols.index import SymbolIndex, build_symbol_index
from app.services.symbols.model import Reference, Symbol


def match(idx: SymbolIndex, query: str) -> List[Symbol]:
    """`file#Qualified`, `file::Qualified`, else every symbol whose name or qualified name equals the query."""
    q = query.strip()
    sym_id = q.replace("::", "#", 1)
    if sym_id in idx.symbols:
        return [idx.symbols[sym_id]]
    hits = [s for s in idx.symbols.values() if s.kind != "module" and q in (s.name, s.qualified)]
    return sorted(hits, key=lambda s: (not s.exported, idx.is_test(s), s.file, s.line))


def _incoming(idx: SymbolIndex, sym: Symbol, tests: bool) -> List[dict]:
    return _rows(idx, [idx.references[i] for i in idx.inc.get(sym.id, [])], tests)


def _through(idx: SymbolIndex, sym: Symbol, tests: bool) -> List[dict]:
    """The uses of each declared member that the symbol stands in for: they can run it, or another implementation."""
    found = [
        {"member": m.name, "file": m.file, "line": m.line, "implementations": m.implementations, "references": _rows(idx, refs, tests)}
        for m, refs in idx.through_of(sym.id)
    ]
    return [t for t in found if t["references"]]


def _rows(idx: SymbolIndex, references: List[Reference], tests: bool) -> List[dict]:
    rows = []
    for r in references:
        src = idx.symbols.get(r.source)
        file = src.file if src else r.source.partition("#")[0]
        is_test = bool(src and idx.is_test(src))
        if is_test and not tests:
            continue
        rows.append(
            {
                "source": r.source,
                "file": file,
                "line": r.line,
                "kind": r.kind,
                "resolution": r.resolution,
                "test": is_test,
            }
        )
    return sorted(rows, key=lambda row: (row["test"], row["file"], row["line"], row["kind"]))


def build(idx: SymbolIndex, query: str, tests: bool = True) -> dict:
    found = match(idx, query)
    return {
        "query": query,
        "root": str(idx.root),
        # Who bound the TypeScript names: the engine's checker, or tree-sitter with the reason.
        "binder": idx.binder,
        "binderReason": idx.binder_reason,
        "declarations": [
            {
                "id": s.id,
                "name": s.name,
                "kind": s.kind,
                "file": s.file,
                "line": s.line,
                "exported": s.exported,
                "refs": idx.refs_of(s),
                "references": _incoming(idx, s, tests),
                "through": _through(idx, s, tests),
            }
            for s in found
        ],
        "suggestions": [] if found else [h.id for h in idx.search(query, limit=8)],
    }


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _bound_by(payload: dict) -> str:
    if payload.get("binder", "tree-sitter") == "checker":
        return "bound by the TypeScript checker"
    return f"bound by tree-sitter names ({payload.get('binderReason') or 'no checker'})"


def render(payload: dict, limit: int) -> str:
    decls = payload["declarations"]
    if not decls:
        lines = [f"No symbol is named {payload['query']!r}."]
        if payload["suggestions"]:
            lines.append("Did you mean: " + ", ".join(payload["suggestions"]))
        return "\n".join(lines)
    how = _bound_by(payload)
    out = [f"{payload['query']}: {_count(len(decls), 'declaration')} · {how}"]
    for d in decls:
        flag = "exported" if d["exported"] else "not exported"
        out.append("")
        out.append(f"## {d['file']}:{d['line']} · {d['kind']} {d['id'].partition('#')[2]} ({flag})")
        refs = d["references"]
        if refs:
            out.append(f"{_count(len(refs), 'reference')} from {_count(len({r['source'] for r in refs}), 'symbol')}:")
            out += _listed(refs, limit)
        elif d["through"]:
            out.append("No direct references.")
        else:
            out.append("No references." if d["refs"] == "none" else "No references outside tests.")
        for t in d["through"]:
            out += ["", _reached(t), *_listed(t["references"], limit)]
    return "\n".join(out)


def _reached(through: dict) -> str:
    n = through["implementations"]
    # A count of what the index sees, never "the only one": a value such as `{ run: imported }` is not in it.
    others = "" if n == 1 else f", as {n - 1} other{'s do' if n > 2 else ' does'}"
    return (
        f"Reached through `{through['member']}` ({through['file']}:{through['line']}), which it implements{others}. "
        f"{_count(len(through['references']), 'reference')} to that member, where only the type is known, so any implementation may run:"
    )


def _listed(refs: List[dict], limit: int, more: str = "") -> List[str]:
    """One line for each referencing symbol, the first ``limit``."""
    by_source: Dict[str, List[dict]] = defaultdict(list)
    for r in refs:
        by_source[r["source"]].append(r)
    out = []
    for source, rows in list(by_source.items())[:limit]:
        kinds = ", ".join(sorted({f"{r['kind']} {r['resolution']}" for r in rows}))
        where = ", ".join(str(r["line"]) for r in rows)
        out.append(f"- {rows[0]['file']}:{where} {source.partition('#')[2] or '(module)'} · {kinds}{' [test]' if rows[0]['test'] else ''}")
    if len(by_source) > limit:
        out.append(f"- … {len(by_source) - limit} more symbols{more}")
    return out


def _index(root: Path) -> SymbolIndex:
    from app.services.dataflow.engine import EngineRegistry

    # The checker binds TypeScript names when Node and the engine are there; this run's engine closes with it.
    # The cache answers from the index an earlier command saved, while nothing it was built from changed.
    registry = EngineRegistry()
    try:
        return build_symbol_index(root, binder="checker", registry=registry)
    finally:
        registry.close_all()


def files(payload: dict) -> set[str]:
    """The declaring files and every file that references them or can reach them: what a change to the symbols touches."""
    decls = payload["declarations"]
    return {d["file"] for d in decls} | {r["file"] for d in decls for r in [*d["references"], *(r for t in d["through"] for r in t["references"])]}


def payload_of(root: Path, file: str, name: str, line: int, idx: SymbolIndex | None = None) -> dict | None:
    """
    The ``build`` payload for the declaration of ``name`` whose name is on ``file:line``
    (``root``-relative), so ``impact`` lists and joins what ``refs`` does. The index starts a
    declaration at its decorators, so the match is the innermost same-named declaration whose span
    holds the line. None when the index has none.
    """
    idx = idx or _index(root)
    found = _match(idx.symbols.values(), file, name, line)
    return None if found is None else build(idx, found.id)


def _match(symbols: Iterable[Symbol], file: str, name: str, line: int) -> Symbol | None:
    """The innermost declaration of ``name`` in ``file`` whose span holds ``line``."""
    spans = [s for s in symbols if s.file == file and s.name == name and s.kind != "module" and s.line <= line <= s.end_line]
    return max(spans, key=lambda s: s.line) if spans else None


def declared(root: Path, file: str, name: str, line: int) -> bool:
    """
    Whether the index declares ``name`` on ``file:line`` (``root``-relative), so ``payload_of`` can find
    it. It reads that one file with the index's own extractor, without building the repo-wide index:
    ``impact`` asks it before it pays for ``payload_of``.
    """
    path = root / file
    if path.suffix == ".py":
        from app.services.symbols.python import extract_py

        parts, _ = extract_py(root, [path])
    else:
        from app.services.symbols.typescript import extract_ts

        parts, _ = extract_ts(root, [path])
    return _match((s for part in parts for s in part.symbols), file, name, line) is not None


def files_of(root: Path, file: str, name: str, line: int, idx: SymbolIndex | None = None) -> set[str] | None:
    """``files`` of ``payload_of``: the declaring file and every file that references the declaration."""
    payload = payload_of(root, file, name, line, idx)
    return None if payload is None else files(payload)


MORE = " (`srcly refs` lists them all)"


def render_references(payload: dict, limit: int) -> str:
    """The references of ``payload``'s one declaration as an ``impact`` section: production first, tests counted."""
    rows = [r for d in payload["declarations"] for r in d["references"]]
    prod = [r for r in rows if not r["test"]]
    lines = ["", f"## References ({len(prod)} outside tests, {len(rows) - len(prod)} in tests; each row says how it was bound, paths from {payload['root']})"]
    lines += _listed(prod, limit, MORE) or ["- none outside tests"]
    for t in [t for d in payload["declarations"] for t in d["through"]]:
        # Production rows only, as above.
        prod = [r for r in t["references"] if not r["test"]]
        if prod:
            lines += ["", _reached({**t, "references": prod}), *_listed(prod, limit, MORE)]
    return "\n".join(lines) + "\n"


def run(root: Path, query: str, fmt: str = "md", limit: int = 20, tests: bool = True) -> str:
    idx = _index(root)
    payload = build(idx, query, tests=tests)
    if not payload["declarations"]:
        return json.dumps(payload, indent=2) if fmt == "json" else render(payload, limit)
    from app.services import affected

    joined = affected.join(idx.root, files(payload))
    payload.update(joined)
    if fmt == "json":
        return json.dumps(payload, indent=2)
    return render(payload, limit) + "\n\n" + affected.render(joined, listed="references it")
