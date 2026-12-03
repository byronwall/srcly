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

# `vi.mock("x")`, `jest.mock('x', …)`, `vi.doMock(…)`: the module a test replaces.
_MOCK = re.compile(r"""\b(?:vi|jest)\s*\.\s*(?:do)?[mM]ock\s*\(\s*(['"`])([^'"`\n]+)\1""")
_TS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")


def join(root: Path, files: Iterable[str]) -> Dict[str, Any]:
    """
    ``{"capabilities": block, "tests": rows}`` for ``files`` relative to ``root``; every path in the
    answer is relative to the Git root. ``block`` is None when the
    repo has no ``docs/capabilities/*.yaml``; a map that cannot be read gives ``status: unavailable``
    and its reason, and the tests are still listed.
    """
    root, files = _git_root(root.resolve(), files)
    tests: Dict[str, List[Dict[str, Any]]] = {}

    def add(path: str, reason: Dict[str, Any]) -> None:
        reasons = tests.setdefault(path, [])
        if reason not in reasons:
            reasons.append(reason)

    for f in files:
        if _is_test(f, root):
            add(f, {"by": "listed"})
    block = capabilities(root, files)
    if block and block["status"] == "ok":
        for row in block["touched"]:
            for t in row["tests"]:
                if (root / t["path"]).is_file():
                    add(t["path"], {"by": "linked", "capability": row["id"], **({"from": t["from"]} if t.get("from") else {})})
    for path, reasons in importers(root, files).items():
        for r in reasons:
            add(path, r)
    rows = [{"path": p, "reasons": rs} for p, rs in tests.items()]
    rows.sort(key=lambda r: r["path"])
    return {"capabilities": block, "tests": rows}


def _git_root(root: Path, files: Iterable[str]) -> tuple[Path, List[str]]:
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


def capabilities(root: Path, files: List[str]) -> Optional[Dict[str, Any]]:
    """The capabilities that claim ``files``, their linked tests, and the code files none claims."""
    from app.services.capabilities.check import _area_texts, _head_tree
    from app.services.capabilities.facts import has_map
    from app.services.capabilities.model import CODE_ROLES, load

    try:
        if not has_map(root):
            return None
        cmap = load(_area_texts(_head_tree(root)))
    except (Exception, SystemExit) as exc:  # not a Git root, Git failed
        return {"status": "unavailable", "reason": str(exc) or type(exc).__name__, "touched": [], "unclaimed": []}
    wanted = set(files)
    touched, claimed = [], set()
    for cid, node in sorted(cmap.nodes.items()):
        hit = sorted({r.path for r in node.refs if r.role in CODE_ROLES and r.path in wanted})
        if not hit:
            continue
        claimed.update(hit)
        linked = [{"path": r.path} for r in node.role("tests")]
        for a in cmap.ancestors(cid):
            linked += [{"path": r.path, "from": a} for r in cmap.nodes[a].role("tests") if r.scope == "subtree"]
        seen: Set[str] = set()
        linked = [t for t in linked if not (t["path"] in seen or seen.add(t["path"]))]
        touched.append({"id": cid, "title": node.title, "files": hit, "tests": linked})
    unclaimed = [f for f in files if f not in claimed and classify(f, root)[0] == "code"]
    errors = sum(d.severity == "error" for d in cmap.diagnostics)
    return {"status": "ok", "touched": touched, "unclaimed": unclaimed, "map_errors": errors}


def importers(root: Path, files: Iterable[str]) -> Dict[str, List[Dict[str, Any]]]:
    """Test file → why: it imports (``imports``) or mocks (``mocks``) a file of ``files``."""
    from app.services.capabilities.links import imports
    from app.services.deps.typescript_deps import TsModuleResolver

    root = root.resolve()
    wanted = set(files)
    graph = imports(root)
    out: Dict[str, List[Dict[str, Any]]] = {}
    test_files = [f for f in graph if _is_test(f, root)]
    for t in test_files:
        for f in sorted(graph[t] & wanted):
            out.setdefault(t, []).append({"by": "imports", "file": f})
    ts_tests = [t for t in test_files if t.endswith(_TS_SUFFIXES)]
    if not ts_tests:
        return out
    resolver: Optional[TsModuleResolver] = None
    for t in ts_tests:
        try:
            text = (root / t).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        specs = {m.group(2) for m in _MOCK.finditer(text)}
        if not specs:
            continue
        if resolver is None:
            resolver = TsModuleResolver(root, {(root / f).resolve() for f in graph if f.endswith(_TS_SUFFIXES)})
        for spec in sorted(specs):
            hit = resolver.resolve(spec, (root / t).resolve())
            if hit is None:
                continue
            rel = hit.relative_to(root).as_posix()
            if rel in wanted and rel != t:
                reason = {"by": "mocks", "file": rel}
                if reason not in out.setdefault(t, []):
                    out[t].append(reason)
    return out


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
            if not caps["touched"] and not caps["unclaimed"]:
                lines.append("No capability claims these files.")
            if caps.get("map_errors"):
                lines.append(f"The map has {caps['map_errors']} check errors: run `srcly capabilities check`.")
        lines.append("")
    tests = block["tests"]
    lines += [f"## Tests to run ({len(tests)})", ""]
    lines += [f"- `{t['path']}`: {'; '.join(_reason(r, listed) for r in t['reasons'])}" for t in tests] or [
        "No test imports, mocks or is linked to these files."
    ]
    return "\n".join(lines) + "\n"
