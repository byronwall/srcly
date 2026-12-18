"""
A concept's footprint: the code a change to some symbols or capabilities reaches, measured, not guessed.

``measure`` is the one place this is decided. ``srcly capabilities footprint --symbols A,B`` prints it, and a
journeys proposal's ``concepts:`` and ``touches:`` are measured by the same call, so the two never disagree.

- A **symbol** (``file::Name``, ``file#Name`` or a bare name) reaches its declaring file and every file that
  references it, from srcly's symbol index (``srcly refs``): the TypeScript checker binds the names when Node and
  the engine are there, else tree-sitter does, and the answer says which. A bare name matches every declaration
  with that name.
- A **capability** reaches the code files it and its descendants claim (``entry`` and ``implementation``).
- The union is one set of files. Its LOC and complexity are the scan's whole-file measures (the files are what a
  change opens, not lines allocated to one owner), the capabilities that claim any of them, and the tests to run
  (``affected.join``: linked, importing, mocking, or referencing a symbol directly).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from app.services import affected
from app.services.symbols import refs as refs_mod
from app.services.symbols.index import SymbolIndex


def split(text: str) -> List[str]:
    """``A, B ,C`` → ``[A, B, C]``; empty pieces dropped."""
    return [p.strip() for p in str(text).split(",") if p.strip()]


def index(root: Path, registry=None) -> SymbolIndex:
    """The symbol index with the checker binding TypeScript names when it can (the server's engine by default)."""
    from app.services.symbols.index import build_symbol_index

    return build_symbol_index(root, binder="checker", registry=registry)


def _subtree(cmap, cid: str) -> List[str]:
    out, todo = [], [cid]
    while todo:
        x = todo.pop(0)
        if x in out or x not in cmap.nodes:
            continue
        out.append(x)
        todo.extend(cmap.nodes[x].children)
    return out


def _symbol(idx: SymbolIndex, query: str) -> Dict[str, Any]:
    payload = refs_mod.build(idx, query)
    decls = payload["declarations"]
    rows = [r for d in decls for r in d["references"]]
    prod = [r for r in rows if not r["test"]]
    return {
        "query": query,
        "found": bool(decls),
        "declarations": [{"id": d["id"], "file": d["file"], "line": d["line"], "kind": d["kind"]} for d in decls],
        # Reference sites outside tests, one per file and line.
        "lines": len({(r["file"], r["line"]) for r in prod}),
        "files": sorted({d["file"] for d in decls if not _test_decl(idx, d)} | {r["file"] for r in prod}),
        "test_files": sorted({r["file"] for r in rows if r["test"]} | {d["file"] for d in decls if _test_decl(idx, d)}),
        "suggestions": payload["suggestions"],
    }


def _test_decl(idx: SymbolIndex, decl: Dict[str, Any]) -> bool:
    sym = idx.symbols.get(decl["id"])
    return bool(sym and idx.is_test(sym))


def _sizes(root: Path, files: Iterable[str], sizes) -> Dict[str, Any]:
    """LOC and complexity summed over the files the scan measures; ``unmeasured`` lists the rest (never counted as 0)."""
    files = sorted(set(files))
    got = [sizes[f] for f in files if f in sizes]
    cx = [s["complexity"] for s in got if s.get("complexity") is not None]
    return {
        "loc": sum(int(s["loc"] or 0) for s in got) if got else (0 if not files else None),
        "complexity": sum(cx) if cx else None,
        "unmeasured": [f for f in files if f not in sizes],
    }


def measure(
    root: Path,
    symbols: Iterable[str] = (),
    capabilities: Iterable[str] = (),
    *,
    idx: Optional[SymbolIndex] = None,
    sizes=None,
    cmap: Any = None,
    imported: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """
    The footprint of ``symbols`` and ``capabilities`` in the repo at ``root`` (its Git root): one row for each, and
    ``total`` for their union. ``idx``, ``sizes``, ``cmap`` (``affected.load_map``) and ``imported``
    (``affected.importers`` over a superset of the files) let a caller that measures several sets read each once.
    """
    root = root.resolve()
    symbols = [s.strip() for s in symbols if str(s).strip()]
    capabilities = [c.strip() for c in capabilities if str(c).strip()]
    if sizes is None:
        from app.services.capabilities.check import eligible_sizes

        sizes = eligible_sizes(root)
    if cmap is None:
        cmap = affected.load_map(root)
    nodes = None if cmap is None or isinstance(cmap, BaseException) else cmap

    sym_rows: List[Dict[str, Any]] = []
    if symbols:
        idx = idx or index(root)
        sym_rows = [_symbol(idx, q) for q in symbols]
    cap_rows: List[Dict[str, Any]] = []
    for cid in capabilities:
        if nodes is None or cid not in nodes.nodes:
            near = []
            if nodes is not None:
                import difflib

                near = difflib.get_close_matches(cid, sorted(nodes.nodes), n=1, cutoff=0.5)
            cap_rows.append({"id": cid, "found": False, "map": nodes is not None, "suggestions": near})
            continue
        tree = _subtree(nodes, cid)
        files = sorted({p for c in tree for p in nodes.nodes[c].code_paths()})
        cap_rows.append({"id": cid, "found": True, "title": nodes.nodes[cid].title, "subtree": tree[1:], "files": files})

    code = sorted({f for r in sym_rows for f in r["files"]} | {f for r in cap_rows for f in r.get("files", [])})
    tests_listed = sorted({f for r in sym_rows for f in r["test_files"]})
    for r in sym_rows + cap_rows:
        if r["found"]:
            r.update(_sizes(root, r["files"], sizes))
            block = affected.capabilities(root, r["files"], cmap=cmap) if cmap is not None else None
            r["capabilities"] = [t["id"] for t in block["touched"]] if block and block["status"] == "ok" else []
    joined = affected.join(root, code + tests_listed, cmap=cmap, imported=imported)
    caps = joined["capabilities"]
    touched = []
    if caps and caps["status"] == "ok":
        for t in caps["touched"]:
            touched.append({"id": t["id"], "title": t["title"], "files": t["files"], **_sizes(root, t["files"], sizes)})
    total = {
        "files": code,
        **_sizes(root, code, sizes),
        "tests": joined["tests"],
        "capabilities": touched,
        "capability_count": len(nodes.nodes) if nodes is not None else None,
        "unclaimed": caps["unclaimed"] if caps and caps["status"] == "ok" else [],
    }
    out: Dict[str, Any] = {"root": str(root), "symbols": sym_rows, "capabilities": cap_rows, "total": total}
    if symbols and idx is not None:
        out["binder"] = idx.binder
        out["binderReason"] = idx.binder_reason
    return out


def bound_by(payload: Dict[str, Any]) -> str:
    """Who bound the symbol names, in words."""
    if "binder" not in payload:
        return ""
    return refs_mod._bound_by({"binder": payload["binder"], "binderReason": payload.get("binderReason")})


def _count(n: int, noun: str) -> str:
    return refs_mod._count(n, noun)


def _loc(row: Dict[str, Any]) -> str:
    if row.get("loc") is None:
        return "LOC not measured"
    extra = f", {len(row['unmeasured'])} not measured" if row.get("unmeasured") else ""
    return f"{row['loc']:,} LOC{extra}"


def headline(payload: Dict[str, Any]) -> str:
    """One line: files, LOC, tests and capabilities of the union."""
    t = payload["total"]
    caps = len(t["capabilities"])
    of = f" of {t['capability_count']}" if t.get("capability_count") is not None else ""
    return (
        f"{_count(len(t['files']), 'code file')}, {_loc(t)} · {_count(len(t['tests']), 'test file')} to run · "
        f"{caps}{of} capabilities"
    )


def render(payload: Dict[str, Any], *, files: int = 40) -> str:
    """The text ``srcly capabilities footprint`` prints."""
    out: List[str] = []
    how = bound_by(payload)
    out.append(f"Footprint · {headline(payload)}" + (f" · {how}" if how else ""))
    for r in payload["symbols"]:
        out.append("")
        if not r["found"]:
            hint = f"; did you mean {', '.join(r['suggestions'][:4])}?" if r["suggestions"] else ""
            out.append(f"## {r['query']}: no declaration{hint}")
            continue
        where = ", ".join(f"{d['file']}:{d['line']} {d['kind']}" for d in r["declarations"])
        many = f" ({len(r['declarations'])} declarations; name one as file::Name)" if len(r["declarations"]) > 1 else ""
        out.append(f"## {r['query']}: {where}{many}")
        out.append(
            f"{_count(r['lines'], 'reference line')} outside tests in {_count(len(r['files']), 'code file')} ({_loc(r)}) · "
            f"{_count(len(r['test_files']), 'test file')} reference it"
        )
        if r["capabilities"]:
            out.append(f"Capabilities: {', '.join(r['capabilities'])}")
    for r in payload["capabilities"]:
        out.append("")
        if not r["found"]:
            why = "the repo has no docs/capabilities" if not r.get("map") else "not in docs/capabilities"
            hint = f"; did you mean {r['suggestions'][0]}?" if r.get("suggestions") else ""
            out.append(f"## capability {r['id']}: {why}{hint}")
            continue
        sub = f" with {', '.join(r['subtree'])}" if r["subtree"] else ""
        out.append(f"## capability {r['id']} {r['title']}{sub}")
        out.append(f"{_count(len(r['files']), 'code file')} ({_loc(r)})")
    t = payload["total"]
    if t["capabilities"]:
        out += ["", "## Capabilities that claim these files", ""]
        for c in sorted(t["capabilities"], key=lambda c: (-len(c["files"]), c["id"])):
            out.append(f"- `{c['id']}` {c['title']}: {_count(len(c['files']), 'file')}, {_loc(c)}")
        out += [f"- unclaimed: `{f}`" for f in t["unclaimed"]]
    if t["files"]:
        out += ["", f"## Code files ({len(t['files'])})", ""]
        out += [f"- `{f}`" for f in t["files"][:files]]
        if len(t["files"]) > files:
            out.append(f"- … {len(t['files']) - files} more (--format json lists them all)")
    out += ["", affected.render({"capabilities": None, "tests": t["tests"]}, listed="references it").rstrip()]
    return "\n".join(out)


def run(root: Path, symbols: List[str], capabilities: List[str], fmt: str = "text") -> str:
    import json

    from app.services.dataflow.engine import EngineRegistry

    # A CLI run's engine closes with it, as `srcly refs` does.
    registry = EngineRegistry()
    asked = root.resolve()
    try:
        root, _ = affected.git_root(asked, [])
        idx = index(root, registry) if symbols else None
        payload = measure(root, symbols, capabilities, idx=idx)
    finally:
        registry.close_all()
    if fmt == "json":
        return json.dumps(payload, indent=2)
    # Names and paths are read from the repository root, as the symbol index and the capability map write them.
    note = f"Paths are from the repository root, {root}, not {asked}.\n" if root != asked else ""
    return note + render(payload)
