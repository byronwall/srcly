"""
What a set of files touches: the capabilities that claim them and the tests to run.

``join`` is the one place this is decided. ``srcly refs`` and ``srcly impact`` pass a symbol's
declaring file and its callers; ``explain --at`` passes one file; a PR view passes its changed files.

- A capability is touched when it claims a file of the set (``entry`` or ``implementation``).
  A code file that no capability claims is listed as unclaimed, never dropped.
- A test is listed with every reason that put it there: a capability that links it (its own
  ``tests``, or an ancestor's ``scope: subtree`` tests), a direct import of a file of the set,
  a ``vi.mock``/``jest.mock`` of one, or being in the set itself. Imports come from the import
  graph (TypeScript and Python, barrels passed through), so they are direct, not transitive.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

from app.services.file_classes import classify

# `vi.mock`, `jest.mock`, `vi.doMock`, `jest.doMock`: the call that replaces a module in a test.
_MOCK_CALL = re.compile(r"(?:vi|jest)\.(?:do)?[mM]ock")
_TS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")


def join(root: Path, files: Iterable[str], *, cmap: Any = None, imported: Optional[Dict[str, List[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """
    ``{"capabilities": block, "tests": rows}`` for ``files`` relative to ``root``; every path in the
    answer is relative to the Git root. ``block`` is None when the
    repo has no ``docs/capabilities/*.yaml``; a map that cannot be read gives ``status: unavailable``
    and its reason, and the tests are still listed.

    A caller that joins several sets of one repo may pass ``cmap`` (the loaded map, as ``capabilities``
    takes it) and ``imported`` (``importers`` over a superset of every set): each set then keeps the
    reasons that name one of its own files, which is what ``importers`` gives for that set alone.
    """
    root, files = git_root(root.resolve(), files)
    tests: Dict[str, List[Dict[str, Any]]] = {}

    def add(path: str, reason: Dict[str, Any]) -> None:
        reasons = tests.setdefault(path, [])
        if reason not in reasons:
            reasons.append(reason)

    for f in files:
        if _is_test(f, root):
            add(f, {"by": "listed"})
    block = capabilities(root, files, cmap=cmap)
    if block and block["status"] == "ok":
        for row in block["touched"]:
            for t in row["tests"]:
                add(t["path"], {"by": "linked", "capability": row["id"], **({"from": t["from"]} if t.get("from") else {})})
    wanted = set(files)
    found = importers(root, files) if imported is None else imported
    for path, reasons in found.items():
        for r in reasons:
            if r["file"] in wanted and path != r["file"]:
                add(path, r)
    rows = [{"path": p, "reasons": rs} for p, rs in tests.items()]
    rows.sort(key=lambda r: r["path"])
    return {"capabilities": block, "tests": rows}


def git_root(root: Path, files: Iterable[str]) -> tuple[Path, List[str]]:
    """
    The repository root and ``files`` relative to it. Area files name paths from the Git root, and a
    caller may root at a folder inside it (``impact`` roots at the tsconfig's folder). Outside Git, ``root``.
    """
    from app.services.compare.git_refs import run_git

    try:
        top = Path(run_git(root, "rev-parse", "--show-toplevel").strip()).resolve()
        prefix = root.relative_to(top)
    except (Exception, SystemExit):
        return root, sorted(set(files))
    return top, sorted({(prefix / f).as_posix() for f in files})


def _is_test(path: str, root: Path) -> bool:
    return classify(path, root)[0] == "test"


def load_map(root: Path) -> Any:
    """The capability map at HEAD for ``capabilities``: None when the repo has none, an exception when it cannot be read."""
    from app.services.capabilities.check import _area_texts, _head_tree
    from app.services.capabilities.facts import has_map
    from app.services.capabilities.model import load

    try:
        if not has_map(root):
            return None
        return load(_area_texts(_head_tree(root)))
    except (Exception, SystemExit) as exc:  # not a Git root, Git failed
        return exc


def capabilities(root: Path, files: List[str], *, cmap: Any = None) -> Optional[Dict[str, Any]]:
    """
    The capabilities that claim ``files``, their linked tests, and the code files none claims. ``cmap`` is
    ``load_map(root)`` when the caller already has it. A test link counts only when ``capabilities check``
    would resolve it (the file is there, is a test, and every ``only:`` name is in it); one that does not
    is listed in ``stale_links`` and makes the result incomplete.
    """
    from app.services.capabilities.check import Tree, _anchor_index, _resolve_ref
    from app.services.capabilities.model import CODE_ROLES

    if cmap is None:
        cmap = load_map(root)
    if cmap is None:
        return None
    if isinstance(cmap, BaseException):
        return {"status": "unavailable", "reason": str(cmap) or type(cmap).__name__, "touched": [], "unclaimed": []}
    wanted = set(files)
    touched, claimed, stale = [], set(), []
    rows = []
    for cid, node in sorted(cmap.nodes.items()):
        hit = sorted({r.path for r in node.refs if r.role in CODE_ROLES and r.path in wanted})
        if not hit:
            continue
        claimed.update(hit)
        links = [(r, None) for r in node.role("tests")]
        for a in cmap.ancestors(cid):
            links += [(r, a) for r in cmap.nodes[a].role("tests") if r.scope == "subtree"]
        rows.append((cid, node, hit, links))
    paths = {r.path for *_, links in rows for r, _ in links}
    head = Tree({p for p in paths if (root / p).is_file()}, lambda rel: (root / rel).read_text(encoding="utf-8", errors="replace"))
    idx = _anchor_index(root, head, {r.path for *_, links in rows for r, _ in links if r.only is not None}, materialize=False)
    for cid, node, hit, links in rows:
        linked: List[Dict[str, Any]] = []
        seen: Set[str] = set()
        for r, a in links:
            if not _resolve_ref(root, r, head, idx)["resolves"]:
                stale.append({"capability": a or cid, "path": r.path})
            elif r.path not in seen:
                seen.add(r.path)
                linked.append({"path": r.path, **({"from": a} if a else {})})
        touched.append({"id": cid, "title": node.title, "files": hit, "tests": linked})
    stale = [s for i, s in enumerate(stale) if s not in stale[:i]]
    errors = [d for d in cmap.diagnostics if d.severity == "error"]
    if errors and not cmap.nodes:
        return {"status": "unavailable", "reason": f"{errors[0].file}: {errors[0].message}", "touched": [], "unclaimed": []}
    # A map with errors may have lost a claim, so no file is called unclaimed from it.
    unclaimed = [] if errors else [f for f in files if f not in claimed and classify(f, root)[0] == "code"]
    return {
        "status": "ok",
        "touched": touched,
        "unclaimed": unclaimed,
        "map_errors": len(errors),
        "stale_links": stale,
        "incomplete": bool(errors or stale),
    }


def importers(root: Path, files: Iterable[str]) -> Dict[str, List[Dict[str, Any]]]:
    """
    Test file → why: it imports (``imports``) or mocks (``mocks``) a file of ``files``. ``root`` is
    the Git root (``git_root``), so a test in a sibling folder of a nested scan is still found.

    Python tests come from the import graph. A TypeScript test's own import and mock specifiers
    are resolved too: the graph names the file that defines a name, not the barrel the test
    imported, and it does not see ``vi.mock``/``jest.mock``.

    No import goes from Python to TypeScript or back, so files of one language need only that one's graph.
    """
    from app.services.capabilities.links import imports
    from app.services.deps.graph import LANGUAGES
    from app.services.deps.typescript_deps import TsModuleResolver

    root = root.resolve()
    wanted = set(files)
    suffixes = {Path(f).suffix for f in wanted}
    graph = imports(root, next((name for name, those in LANGUAGES.items() if suffixes and suffixes <= those), None))
    out: Dict[str, List[Dict[str, Any]]] = {}

    def add(test: str, reason: Dict[str, Any]) -> None:
        reasons = out.setdefault(test, [])
        if reason not in reasons:
            reasons.append(reason)

    test_files = sorted(f for f in graph if _is_test(f, root))
    for t in test_files:
        for f in sorted(graph[t] & wanted):
            add(t, {"by": "imports", "file": f})
    def named(t: str, by: str, hit: Optional[Path]) -> None:
        try:
            rel = hit.relative_to(root).as_posix() if hit is not None else None
        except ValueError:
            return
        if rel in wanted and rel != t:
            add(t, {"by": by, "file": rel})

    ts_tests = [t for t in test_files if t.endswith(_TS_SUFFIXES)]
    if ts_tests:
        resolver = TsModuleResolver(root, {(root / f).resolve() for f in graph if f.endswith(_TS_SUFFIXES)})
        for t in ts_tests:
            path = (root / t).resolve()
            for by, spec in _specifiers(path):
                named(t, by, resolver.resolve(spec, path))
    py_tests = [t for t in test_files if t.endswith(".py")]
    if py_tests:
        from app.services.deps.python_deps import PyModuleIndex, parse_py_file

        index = PyModuleIndex(root, [(root / f).resolve() for f in graph if f.endswith(".py")])
        for t in py_tests:
            path = (root / t).resolve()
            module = index.name_of.get(path)
            try:
                info = parse_py_file(path, module) if module is not None else None
            except (OSError, ValueError):
                info = None
            for imp in info.imports if info else []:
                # The module the test named (a package's `__init__` too), and `from pkg import mod` submodules.
                named(t, "imports", index.resolve_prefix(imp.module) if imp.module else None)
                for name, _local in imp.names:
                    named(t, "imports", index.resolve(f"{imp.module}.{name}"))
    for reasons in out.values():
        reasons.sort(key=lambda r: (r["by"], r["file"]))
    return out


def _specifiers(path: Path) -> List[tuple[str, str]]:
    """``("imports" | "mocks", specifier)`` for a TypeScript file: its imports, re-exports,
    ``import()`` and ``require()``, and the module of each ``vi.mock``/``jest.mock`` call (a string,
    or ``import("x")`` for a typed mock). Calls in comments are not calls."""
    from app.services.deps.typescript_deps import _string_value, _text, first_arg, parse_ts_file

    try:
        info = parse_ts_file(path)
    except (OSError, ValueError):
        return []
    found = [("imports", i.source) for i in info.imports]
    stack = [info.tree_root]
    while stack:
        n = stack.pop()
        stack.extend(n.children)
        if n.type != "call_expression":
            continue
        fn = n.child_by_field_name("function")
        if fn is None or fn.type != "member_expression" or _MOCK_CALL.fullmatch(_text(fn).replace(" ", "")) is None:
            continue
        first = first_arg(n)
        if first is not None and first.type == "call_expression" and (f := first.child_by_field_name("function")) is not None and f.type == "import":
            first = first_arg(first)
        spec = _string_value(first)
        if spec:
            found.append(("mocks", spec))
    return found


# -- Markdown ----------------------------------------------------------------------


def _reason(r: Dict[str, Any], listed: str) -> str:
    if r["by"] == "linked":
        return f"linked by `{r['capability']}`" + (f" (subtree tests of `{r['from']}`)" if r.get("from") else "")
    if r["by"] == "listed":
        return listed
    return f"{r['by']} `{r['file']}`"


def render(block: Dict[str, Any], *, listed: str = "in the set") -> str:
    """Two sections, "Capabilities touched" (left out with no map) and "Tests to run". ``listed``
    names why a test file of the set itself is there ("references it")."""
    lines: List[str] = []
    caps = block["capabilities"]
    if caps is not None:
        lines += ["## Capabilities touched", ""]
        if caps["status"] != "ok":
            lines.append(f"Not checked: {caps['reason']}")
        else:
            for row in caps["touched"]:
                lines.append(f"- `{row['id']}` {row['title']}: claims {', '.join(f'`{f}`' for f in row['files'])}")
            lines += [f"- unclaimed: `{f}`" for f in caps["unclaimed"]]
            if caps.get("map_errors"):
                found = "Claims above are from the readable area files only" if caps["touched"] else "No claims found in the readable area files"
                lines.append(f"{found}: the map has {caps['map_errors']} errors, so unclaimed files are not listed. Run `srcly capabilities check`.")
            elif not caps["touched"] and not caps["unclaimed"]:
                lines.append("No capability claims these files.")
            lines += [
                f"- stale test link: `{s['path']}` of `{s['capability']}` does not resolve, so it is not a test to run. Run `srcly capabilities check`."
                for s in caps.get("stale_links", [])
            ]
        lines.append("")
    tests = block["tests"]
    lines += [f"## Tests to run ({len(tests)})", ""]
    lines += [f"- `{t['path']}`: {'; '.join(_reason(r, listed) for r in t['reasons'])}" for t in tests] or [
        "No test imports, mocks or is linked to these files."
    ]
    return "\n".join(lines) + "\n"
