"""
The symbol reference graph: who calls, instantiates, reads, writes, extends or
names whom, inside and across files. Declarations come from tree-sitter; TypeScript
references are bound by the data-flow engine's checker when it can run, else by
name (tree-sitter). Built once per root, cached by file mtimes, and served as
neighbourhoods, never whole.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from app.models import FlowGroupInfo, FlowItem, FlowMap, FlowRow, FlowTogether, FlowTree, SymbolAt, SymbolGraph, SymbolPath, SymbolSearch, SymbolStats
from app.services import srcly_config
from app.services.symbols import flows as flowsvc
from app.services.symbols.index import build_symbol_index
from app.services.symbols.model import REF_KINDS

router = APIRouter(prefix="/api/symbols", tags=["symbols"])


def _root(path: str | None) -> Path:
    target = Path(path) if path else Path.cwd()
    if not target.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    return target.parent if target.is_file() else target


@router.get("/graph", response_model=SymbolGraph, response_model_exclude_none=True, response_model_by_alias=True)
def get_symbol_graph(
    path: str | None = None,
    at: str = Query(..., description="The focus symbol id: `<file>#<Qualified.name>`, or a file for its module-level code"),
    hops: int = Query(1, ge=1, le=4),
    kinds: str | None = Query(None, description="Comma-separated reference kinds to follow; default all"),
    direction: str = Query("both", pattern="^(both|in|out)$"),
    tests: bool = True,
    members: bool = Query(True, description="Draw the focus's members (a class's methods, a file's top-level symbols) with it"),
    more: str | None = Query(None, description="Comma-separated symbol ids whose own one-hop neighbourhoods join the graph (hops opened in place)"),
):
    """The focus symbol (and its members), every symbol within `hops` references of them, and the references among them."""
    chosen = None
    if kinds:
        chosen = [k for k in kinds.split(",") if k in REF_KINDS]
        if not chosen:
            raise HTTPException(status_code=400, detail=f"kinds must be some of {', '.join(REF_KINDS)}")
    index = build_symbol_index(_root(path), binder="checker")
    opened = [m for m in (more or "").split(",") if m]
    graph = index.neighbourhood(at, hops=hops, kinds=chosen, include_tests=tests, direction=direction, members=members, more=opened)
    if graph is None:
        raise HTTPException(status_code=404, detail=f"No symbol {at!r} in the index")
    return graph


@router.get("/search", response_model=SymbolSearch, response_model_exclude_none=True, response_model_by_alias=True)
def search_symbols(path: str | None = None, q: str = Query("", max_length=200), limit: int = Query(30, ge=1, le=200), tests: bool = True):
    """Symbols whose name, qualified name or file contains `q`, best match first, with their reference counts."""
    index = build_symbol_index(_root(path), binder="checker")
    return SymbolSearch(hits=index.search(q, limit=limit, include_tests=tests), index=index.info())


@router.get("/file", response_model=SymbolSearch, response_model_exclude_none=True, response_model_by_alias=True)
def file_symbols(path: str | None = None, file: str = Query(..., description="Relative to the root")):
    """The symbols one file declares, with export flags and incoming reference counts: the code viewer's outline."""
    index = build_symbol_index(_root(path), binder="checker")
    return SymbolSearch(hits=index.in_file(file.replace("\\", "/").removeprefix("./")), index=index.info())


@router.get("/at", response_model=SymbolAt, response_model_exclude_none=True, response_model_by_alias=True)
def get_symbol_at(
    path: str | None = None,
    file: str = Query(..., description="Relative to the root"),
    line: int = Query(..., ge=1),
    column: int = Query(..., ge=1, description="1-based UTF-16 column"),
    name: str = Query(..., max_length=200, description="The identifier at the position"),
):
    """The symbol bound at a source position: Show references in the code viewer. No symbol is an answer, not a search."""
    index = build_symbol_index(_root(path), binder="checker")
    found, candidates = index.at(file, line, column, name)
    return SymbolAt(id=found, candidates=candidates, index=index.info())


@router.get("/path", response_model=SymbolPath, response_model_exclude_none=True, response_model_by_alias=True)
def get_symbol_path(
    path: str | None = None,
    start: str = Query(..., alias="from", description="A symbol id"),
    end: str = Query(..., alias="to", description="A symbol id"),
    kinds: str | None = Query(None, description="Comma-separated reference kinds to follow; default all"),
    tests: bool = True,
):
    """The shortest chain of references from one symbol to another (forward, else backward), or that there is none."""
    chosen = None
    if kinds:
        chosen = [k for k in kinds.split(",") if k in REF_KINDS]
        if not chosen:
            raise HTTPException(status_code=400, detail=f"kinds must be some of {', '.join(REF_KINDS)}")
    index = build_symbol_index(_root(path), binder="checker")
    result = index.path(start, end, kinds=chosen, include_tests=tests)
    if result is None:
        missing = start if start not in index.symbols else end
        raise HTTPException(status_code=404, detail=f"No symbol {missing!r} in the index")
    return result


@router.get("/stats", response_model=SymbolStats, response_model_exclude_none=True, response_model_by_alias=True)
def get_symbol_stats(path: str | None = None, limit: int = Query(50, ge=1, le=500), hubs: int = Query(30, ge=1, le=200)):
    """Symbols nothing references (private first, then largest), the ones only test files reference, and the top hubs."""
    return build_symbol_index(_root(path), binder="checker").stats(limit=limit, hubs=hubs)


@router.get("/flows", response_model=FlowMap, response_model_exclude_none=True, response_model_by_alias=True)
def get_flows(path: str | None = None, group: str | None = Query(None, description="A group name from `groups`; default the first")):
    """Every flow of one entry group: each entry function and the files its static call tree reaches."""
    root = _root(path)
    index = build_symbol_index(root, binder="checker")
    config = srcly_config.load(root)
    graph = flowsvc.CallGraph(index)
    all_groups = flowsvc.groups(graph, config.flows, rel=config.rel)
    chosen = next((g for g in all_groups if g.name == group), None) if group else None
    if group and chosen is None:
        raise HTTPException(status_code=404, detail=f"No flow group {group!r}")
    # The first group that has a flow, so a configured group with no match doesn't hide the roots.
    counted = [(g, flowsvc.flows_of(graph, g)) for g in all_groups]
    pick = chosen or next((g for g, f in counted if f), all_groups[-1])
    flows = next(f for g, f in counted if g is pick)
    shared = flowsvc.shared_at(len(flows))
    return FlowMap(
        root=str(root),
        group=pick.name,
        groups=[FlowGroupInfo(name=g.name, source=g.source, flows=len(f), dropped=g.dropped) for g, f in counted],
        flows=[FlowItem(id=f.id, name=f.name, file=f.file, line=f.line, functions=f.functions, files=f.files, cut=f.cut) for f in flows],
        depth=flowsvc.DEPTH,
        shared_at=shared,
        together=[FlowTogether(files=files, flows=n) for files, n in flowsvc.together(flows, shared)],
        config_errors=list(config.errors),
        index=index.info(),
    )


@router.get("/flow", response_model=FlowTree, response_model_exclude_none=True, response_model_by_alias=True)
def get_flow(path: str | None = None, id: str = Query(..., description="The entry function's symbol id")):
    """One flow to read: its call tree in call order, each function once, with the lines that make each call."""
    root = _root(path)
    index = build_symbol_index(root, binder="checker")
    graph = flowsvc.CallGraph(index)
    if graph.unit_of(id) != id:
        raise HTTPException(status_code=404, detail=f"No function {id!r} in the index")
    f = graph.walk(id)
    S = index.symbols
    rows = [
        FlowRow(id=r.id, name=S[r.id].name, file=S[r.id].file, line=graph.span(r.id)[0], end_line=graph.span(r.id)[1], decl_line=S[r.id].line, depth=r.depth, state=r.state, at=r.at)
        for r in graph.tree(id)
    ]
    return FlowTree(
        root=str(root),
        flow=FlowItem(id=f.id, name=f.name, file=f.file, line=f.line, functions=f.functions, files=f.files, cut=f.cut),
        rows=rows,
        depth=flowsvc.DEPTH,
        index=index.info(),
    )
