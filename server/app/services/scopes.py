"""
One saved analysis, read at any scope: the repo or a folder, a file, or a symbol.

``explain`` answers "where should I look next?" at each step of an audit:

- a folder lists its child folders rolled up by their worst code file, then the
  worst code files anywhere below it, then what was left out and why;
- a file lists its rule findings by line, then its functions and classes,
  worst first;
- a symbol (``file::name``) shows its line range, every measured metric
  (0 stays 0, N/A stays N/A), the rule findings inside it and the functions
  inside it.

Scores are the report's: one profile score per file, normalized over the whole
repo, so a file ranks the same in every scope. Paths are relative to the root.
"""

from __future__ import annotations

import os
import re
import shlex
from collections import Counter
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from app.services.analysis_types import is_measured_symbol, is_named
from app.models import Node
from app.services import metric_catalog, scope_evidence
from app.services.file_classes import CLASSES, classify

# A file at or above this profile score is a medium or high finding.
QUEUE_SCORE = 0.4
QUEUE_LABEL = f"Files ≥{QUEUE_SCORE}"  # the folder tables' column for ``queue``
SYMBOL_KINDS = ("function", "class")


def rel(path: str, root: Path) -> str:
    """Tree paths are absolute under the resolved root; strip it lexically (no filesystem calls)."""
    base = root.as_posix()
    if isinstance(root, PureWindowsPath):
        file, sep, symbol = path.partition("::")
        path = file.replace("\\", "/") + sep + symbol
    if path == base:
        return "."
    return path.removeprefix(base.rstrip("/") + "/")


# What ``analysis._sibling_paths`` adds to a scope that shares its name with a sibling.
_AT_LINE = re.compile(r"@\d+(?:\.\d+)?(?=::|$)")


def bare(path: str) -> str:
    """A symbol path with no ``@line`` parts: ``a.ts::App::useEffect(ƒ)@295`` → ``a.ts::App::useEffect(ƒ)``."""
    file, sep, symbol = path.partition("::")
    return file + sep + _AT_LINE.sub("", symbol)


def is_symbol(node: Node) -> bool:
    """Functions and classes that are symbols of their own (``is_measured_symbol``)."""
    if node.type != "function" or node.kind not in SYMBOL_KINDS:
        return False
    return is_measured_symbol(node.name, node.metrics.loc, node.metrics.complexity)


def symbols_below(node: Node) -> list[Node]:
    """The outermost symbols under ``node``, looking through bodies, JSX and objects."""
    found: list[Node] = []
    for child in node.children:
        if is_symbol(child):
            found.append(child)
        else:
            found.extend(symbols_below(child))
    return found


def find(tree: Node, root: Path, at: str) -> Node | None:
    """The scope with that path, else the one symbol of the file with that name or path less its ``@line``
    parts: ``file::name`` finds the method ``file::(class) Parser::parse``. ``name@line`` picks one of several."""
    target = at.strip().strip("/") or "."
    if target == ".":
        return tree
    exact = next((node for node in _walk(tree) if rel(node.path, root) == target), None)
    file, sep, name = target.partition("::")
    if exact is not None or not sep:
        return exact
    parent = find(tree, root, file)
    symbols = _all_symbols(parent) if parent is not None else []
    matches = _named(symbols, root, target)
    head, at_sep, line = target.rpartition("@")
    if not matches and at_sep and line.isdigit():
        # Two closures can share a line; take the first, which is the one the tables list.
        return next((n for n in _named(symbols, root, head) if n.start_line == int(line)), None)
    return matches[0] if len(matches) == 1 else None  # several: ``_not_found`` lists each


def _named(symbols: list[Node], root: Path, at: str) -> list[Node]:
    """The symbols of a file that ``at`` (``file::name`` or ``file::outer::name``) can mean."""
    name = at.partition("::")[2]
    return [s for s in symbols if s.name == name or bare(rel(s.path, root)) == at]


# ``path:line`` or a whole "Start at" value (``path:line name in owner``).
_LINE_AT = re.compile(r"^(?P<file>[^:\s]+):(?P<line>\d+)(?:\s+(?P<name>\S+).*)?$")


def _at_line(tree: Node, root: Path, at: str) -> tuple[Node, str | None] | None:
    """``path:line [name]``: the symbol called ``name`` nearest ``line`` (lines move after edits), else
    the innermost symbol holding ``line``, else the file. The note says when the answer differs from
    what was asked. None when ``at`` is not that form; LookupError for a line that cannot exist."""
    m = _LINE_AT.match(at.strip())
    if not m or "::" in at:
        return None
    path, line, name = m["file"], int(m["line"]), m["name"]
    file = find(tree, root, path)
    if file is None:
        raise LookupError(_not_found(tree, root, path))
    if file.type != "file":
        raise LookupError(f"{path} is a folder; a line needs a file, such as `{path}/<file>:{line}`.")
    if line < 1:
        raise LookupError(f"Line {line} is not in {path}: lines start at 1.")
    try:
        total = len((root / path).read_bytes().splitlines())
    except OSError:
        total = None
    if total is not None and line > total:
        raise LookupError(f"Line {line} is past the end of {path} ({total} lines).")
    symbols = _all_symbols(file)
    named = [s for s in symbols if name and s.name.removeprefix("(class) ") == name]
    if named:
        hit = min(named, key=lambda s: (abs(s.start_line - line), s.start_line))
        moved = not hit.start_line <= line <= hit.end_line
        return hit, f"`{name}` starts at line {hit.start_line}, not {line}." if moved else None
    holding = [s for s in symbols if s.start_line <= line <= s.end_line]
    if not holding:
        missing = f"No symbol in {path} is named `{name}`. " if name else ""
        return file, f"{missing}Line {line} is outside every function and class; showing the file."
    hit = min(holding, key=lambda s: (s.end_line - s.start_line, -s.start_line))
    return hit, f"No symbol in {path} is named `{name}`; showing the one at line {line}." if name else None


def _walk(node: Node):
    yield node
    for child in node.children:
        yield from _walk(child)


def explain(
    tree: Node,
    root: Path,
    at: str,
    scores: dict[str, dict[str, Any]],
    *,
    limit: int = 10,
    classes: tuple[str, ...] = ("code",),
) -> dict[str, Any]:
    """``scores`` is ``rank_nodes`` over files keyed by relative path; ``classes`` are ranked."""
    root = root.resolve()
    by_line = _at_line(tree, root, at)
    node, note = by_line if by_line else (find(tree, root, at), None)
    if node is None:
        raise LookupError(_not_found(tree, root, at))
    if node.type == "folder":
        payload = _folder(node, root, scores, limit, classes)
    else:
        tests = [rel(f.path, root) for f in _walk(tree) if f.type == "file" and classify(rel(f.path, root), root)[0] == "test"]
        if node.type == "file":
            payload = _file(node, root, scores, limit, classes, tests)
            payload["rule_findings"] = _rule_findings(tree, root, payload["scope"], None, limit)
        else:
            note = note or _name_peers(tree, root, at, node) or _line_peers(tree, root, node)
            payload = _symbol(node, root, limit, tests, _all_symbols(find(tree, root, rel(node.path, root).split("::", 1)[0]) or tree))
            payload["rule_findings"] = _rule_findings(tree, root, payload["file"], payload["lines"], limit)
    payload["analysis"] = provenance(tree, root)
    payload["note"] = note
    return payload


def _rule_findings(tree: Node, root: Path, file: str, lines: list[int] | None, limit: int) -> dict[str, Any] | None:
    """
    The lint and rule findings in ``file`` (within ``lines`` for a symbol),
    ranked as ``srcly findings`` ranks them: each rule's first, then the next
    by rank, ``limit`` in all unless more rules are here. ``None`` when no
    checks ran. ``count`` is ``None`` (N/A, with ``reason``) when no checker
    covered the file; with a ``reason`` beside a count, the count is a lower
    bound (a checker failed on the file). The findings it has are listed.
    """
    from app.services.findings import listing, overlay

    checks = tree._checks
    if checks is None:
        return None
    path = os.path.realpath(root / file)
    here = [h for f in checks.findings if (h := f.on(path)) is not None]
    found = [f for f in here if lines is None or lines[0] <= f.line <= lines[1]]
    rows = listing.ranked(root, found)
    shown = listing.spread(rows, limit)
    counted, _errors, reason = overlay.file_counts(path, checks)
    return {
        "findings": shown,
        "shown": len(shown),
        "count": None if counted is None else len(rows),
        "reason": reason,
        "rules": dict(Counter(r["rule"] for r in rows)),
    }


def provenance(tree: Node, root: Path) -> dict[str, Any]:
    """What the answer rests on: the scan (reused or fresh), the Git history and the checkers that ran."""
    info = tree._analysis
    act = tree.activity
    checks = tree.findings
    code = [f for f in _walk(tree) if f.type == "file" and classify(rel(f.path, root), root)[0] == "code"]
    return {
        "reused": info.reused if info else None,
        "scanned_at": info.scanned_at if info else None,
        "scan_seconds": info.scan_seconds if info else None,
        "files_failed": info.files_failed if info else tree.metrics.analysis_failed_count,
        "git": {"status": act.status, "reason": act.reason, "head": act.head, "note": act.note} if act else None,
        "checks": (
            [
                {"tool": t.tool, "label": t.label, "status": t.status, "reason": t.reason, "files_checked": t.files_checked}
                for t in checks.tools
                if t.files_checked != 0
            ]
            if checks
            else None
        ),
        "code_files": len(code),
        "code_files_unchecked": sum(1 for f in code if f.metrics.finding_count is None),
    }


def provenance_line(p: dict[str, Any]) -> str:
    """One line an agent can quote: is the scan current, what revision is history from, what was not covered."""
    if p["reused"] is None:
        scan = "scan source unknown"
    elif p["reused"]:
        scan = f"reused the scan from {p['scanned_at'].replace('T', ' ')[:16]} UTC (no file has changed since)"
    else:
        scan = f"fresh scan ({p['scan_seconds']:g} s)"
    git = p["git"]
    if not git:
        history = "Git history: not collected"
    elif git["status"] != "ok":
        history = f"Git history: N/A ({git['reason']})"
    else:
        history = f"Git history at `{git['head']}`" + (f" ({git['note']})" if git["note"] else "")
    tools = p["checks"]
    if tools is None:
        checks = "checks: not run"
    else:
        # One entry per tool: six tsconfigs read as "tsc (6 configs, 259 files)".
        groups: dict[str, list[dict[str, Any]]] = {}
        for t in tools:
            if t["status"] == "ok":
                groups.setdefault(t["label"].split(" (", 1)[0], []).append(t)
        parts = []
        for name, runs in groups.items():
            files = sum(t["files_checked"] or 0 for t in runs)
            detail = [f"{len(runs)} configs"] if len(runs) > 1 else []
            detail += [_files(files)] if files else []
            parts.append(f"{name} ({', '.join(detail)})" if detail else name)
        parts += [f"{t['label']} N/A ({t['reason']})" for t in tools if t["status"] != "ok"]
        checks = f"lint/type checks: {', '.join(parts) or 'none apply'}"
        if not parts:
            checks += " (finding_count N/A)"
        elif p["code_files_unchecked"]:
            checks += f"; {p['code_files_unchecked']} of {p['code_files']} code files have no complete finding count (finding_count N/A)"
    failed = f"; {_files(p['files_failed'])} failed analysis (LOC only)" if p["files_failed"] else ""
    return f"Analysis: {scan}; {history}; {checks}{failed}."


def _name_peers(tree: Node, root: Path, at: str, node: Node) -> str | None:
    """The other functions that ``at`` can mean. ``find`` opens the one that has a row, or whose whole path it is;
    a short callback has no row, so without this the answer reads as the only one."""
    target = at.strip().strip("/")
    file = find(tree, root, target.partition("::")[0])
    peers = [n for n in _functions_named(file, root, target) if n is not node] if file is not None else []
    if not peers:
        return None
    others = ", ".join(f"`{rel(n.path, root)}` ({_lines(n)})" for n in peers[:8]) + (f" and {len(peers) - 8} more" if len(peers) > 8 else "")
    return f"{len(peers) + 1} functions match `{target}`; this is the one on {_lines(node)}. The others: {others}."


def _functions_named(file: Node, root: Path, at: str) -> list[Node]:
    """``_named`` over every function of the file, the short callbacks with no row included."""
    return _named([n for n in _walk(file) if n.kind == "function"], root, at)


def _line_peers(tree: Node, root: Path, node: Node) -> str | None:
    """The other scopes that share ``node``'s name and first line, each with its selector: ``map(ƒ)@109`` is only the first of them."""
    path = rel(node.path, root)
    file = find(tree, root, path.split("::", 1)[0])
    peers = [n for n in _walk(file) if n is not node and n.name == node.name and n.start_line == node.start_line
             and bare(rel(n.path, root)) == bare(path)] if file is not None else []
    if not peers:
        return None
    others = ", ".join(f"`{rel(n.path, root)}` ({_lines(n)})" for n in peers)
    return f"{len(peers) + 1} functions named `{node.name}` start on line {node.start_line}; this is the one on {_lines(node)}. The others: {others}."


def _lines(node: Node) -> str:
    return f"line {node.start_line}" if node.start_line == node.end_line else f"lines {node.start_line}–{node.end_line}"


def _files(n: int) -> str:
    return f"{n} file" if n == 1 else f"{n} files"


def _not_found(tree: Node, root: Path, at: str) -> str:
    """Name the closest valid scopes: the symbols of the file, or the analyzed root."""
    file, sep, name = at.partition("::")
    parent = find(tree, root, file) if sep else None
    if parent is not None:
        symbols = _all_symbols(parent)
        same = sorted(
            _named(symbols, root, at),
            key=lambda s: (-(s.metrics.complexity or 0), s.start_line),
        )
        if len(same) > 1:
            options = list(dict.fromkeys(f"`{_at(s, root, file, symbols)}`" for s in same))
            short = [n for n in _functions_named(parent, root, at) if n not in same]
            rest = (f" {len(short)} short callback{'s' if len(short) != 1 else ''} of that name {'have' if len(short) != 1 else 'has'} no row in the tables: "
                    f"{', '.join(f'`{rel(n.path, root)}`' for n in short)}.") if short else ""
            return f"{at} matches {len(same)} symbols; pick one (most complex first): {', '.join(options)}.{rest}"
        worst = sorted((s for s in symbols if is_named(s.name)), key=lambda s: (-(s.metrics.complexity or 0), s.start_line))
        names = list(dict.fromkeys(rel(s.path, root)[len(file) :] for s in worst))[:8]
        listed = ", ".join(f"`{n}`" for n in names) or "none"
        return f"{at} is not a function or class in {file}. Its most complex named symbols: {listed}."
    return f"{at} is not in the analysis of {root}. Paths are relative to it; symbols are file::name."


def _folder(
    node: Node, root: Path, scores: dict[str, dict[str, Any]], limit: int, classes: tuple[str, ...]
) -> dict[str, Any]:
    scope = rel(node.path, root)
    prefix = "" if scope == "." else f"{scope}/"
    files = [item for path, item in scores.items() if path.startswith(prefix)]
    code = sorted((f for f in files if f["file_class"] in classes), key=lambda f: (-f["score"], f["path"]))

    groups: dict[str, list[dict[str, Any]]] = {}
    for item in code:
        head = item["path"][len(prefix):].split("/", 1)
        # Files directly in the scope group under the scope itself, so root-level code is not lost.
        groups.setdefault(prefix + head[0] if len(head) == 2 else scope, []).append(item)
    folders = [
        {
            "path": path,
            "code_files": len(items),
            "loc": sum(int(i["metrics"].get("loc") or 0) for i in items),
            "queue": sum(1 for i in items if i["score"] >= QUEUE_SCORE),
            "worst": brief(items[0]),
        }
        for path, items in groups.items()
    ]
    folders.sort(key=lambda f: (-f["worst"]["score"], f["path"]))

    return {
        "scope": scope,
        "kind": "folder",
        "code_files": len(code),
        "folders": folders[:limit],
        "folders_omitted": max(0, len(folders) - limit),
        "files": [brief(item) for item in code[:limit]],
        "files_omitted": max(0, len(code) - limit),
        "classes": list(classes),
        "left_out": left_out(files, keep=classes),
    }


def left_out(files: list[dict[str, Any]], *, keep: tuple[str, ...] = ("code",)) -> list[dict[str, Any]]:
    """Every non-queued class with its count, its commonest reason and its top file."""
    out = []
    for cls in CLASSES:
        if cls in keep:
            continue
        items = sorted((f for f in files if f["file_class"] == cls), key=lambda f: (-f["score"], f["path"]))
        if not items:
            continue
        reasons: dict[str, int] = {}
        for item in items:
            reasons[item["class_reason"]] = reasons.get(item["class_reason"], 0) + 1
        out.append(
            {
                "class": cls,
                "files": len(items),
                "reason": max(reasons, key=lambda r: (reasons[r], r)),
                "top": items[0]["path"],
            }
        )
    return out


def brief(item: dict[str, Any]) -> dict[str, Any]:
    return {"path": item["path"], "score": item["score"], "why": item["reason"], "start_at": start_at(item)}


def start_at(item: dict[str, Any]) -> str:
    """``path:line name`` of the complexity witness; an anonymous callback also names its enclosing function."""
    witness = item.get("complexity_witness")
    if not witness:
        return item["path"]
    where = f"{item['path']}:{witness['start_line']} {witness['name']}"
    if not is_named(witness["name"]):
        owner = next((part for part in reversed(bare(witness["path"]).split("::")[1:-1]) if is_named(part)), None)
        if owner:
            where += f" in {owner}"
    return where



def _file(
    node: Node, root: Path, scores: dict[str, dict[str, Any]], limit: int, classes: tuple[str, ...], tests: list[str]
) -> dict[str, Any]:
    path = rel(node.path, root)
    cls, reason = classify(path, root)
    # A file outside the ranked classes has no score to show: it is not in the queue.
    item = scores.get(path) if cls in classes else None
    symbols = sorted(_all_symbols(node), key=lambda n: (-(n.metrics.complexity or 0), -(n.metrics.loc or 0), n.start_line))
    return {
        "scope": path,
        "kind": "file",
        "class": cls,
        "class_reason": reason,
        "score": item["score"] if item else None,
        "why": item["reason"] if item else None,
        "metrics": measured(node, path),
        "symbols": [_symbol_row(s, root, path, symbols) for s in symbols[:limit]],
        "symbols_omitted": max(0, len(symbols) - limit),
        "tests": scope_evidence.tests(root, tests, module=path) if cls == "code" else None,
    }


def _all_symbols(node: Node) -> list[Node]:
    out: list[Node] = []
    for s in symbols_below(node):
        out.append(s)
        out.extend(_all_symbols(s))
    return out


def _at(node: Node, root: Path, file: str, peers: list[Node]) -> str:
    """The shortest ``--at`` that finds ``node``: ``file::name`` when the name is unique in the file,
    else its full path."""
    if sum(1 for p in peers if p.name == node.name) == 1 and is_named(node.name):
        return f"{file}::{node.name}"
    return rel(node.path, root)


def _symbol_row(node: Node, root: Path, file: str, peers: list[Node]) -> dict[str, Any]:
    return {
        "symbol": rel(node.path, root),
        "at": _at(node, root, file, peers),
        "lines": [node.start_line, node.end_line],
        "complexity": node.metrics.complexity,
        "loc": node.metrics.loc,
        "max_nesting_depth": node.metrics.max_nesting_depth,
    }


def _symbol(node: Node, root: Path, limit: int, tests: list[str], peers: list[Node]) -> dict[str, Any]:
    """``peers``: every symbol of the file, since a selector must be unique in the whole file, not only in ``node``."""
    inner = sorted(_all_symbols(node), key=lambda n: (-(n.metrics.complexity or 0), n.start_line))
    scope = rel(node.path, root)
    file = scope.split("::", 1)[0]
    name = node.name.removeprefix("(class) ")
    return {
        "scope": scope,
        "file": file,
        "kind": "symbol",
        "symbol_kind": node.kind,
        "lines": [node.start_line, node.end_line],
        "metrics": measured(node, rel(node.path, root), symbol=True),
        "symbols": [_symbol_row(s, root, file, peers) for s in inner[:limit]],
        "symbols_omitted": max(0, len(inner) - limit),
        "branches": _branches(node, len(inner)),
        "property": _property(root, file, name, tests) if is_named(name) else None,
        "tests": (
            scope_evidence.tests(root, tests, module=file, symbol=name)
            if is_named(name) and classify(file, root)[0] == "code"
            else None
        ),
    }


def _property(root: Path, file: str, name: str, tests: list[str]) -> str | None:
    """The "Property" line when the last ``srcly findings`` run found ``name`` to be a property target."""
    from app.services.findings import property_targets

    found = property_targets.for_symbol(root, file, name, tests)
    return property_targets.explain_line(found) if found else None


def _branches(node: Node, nested: int) -> dict[str, Any] | None:
    """The symbol's branch shape, or why there is none (lizard languages have no decision markers)."""
    file = node.path.split("::", 1)[0]
    found = scope_evidence.branches(file, node.start_line, node.end_line)
    if found is not None:
        return {**found, "nested_symbols": nested}
    if (node.metrics.complexity or 0) > 1:
        return {"na": f"no decision markers for {PurePosixPath(file).suffix or 'these'} files"}
    return None


# Metric id prefix → file suffixes it can apply to. Others apply to any source file.
_LANGUAGE_METRICS = {
    "component_": {".tsx", ".jsx"},
    "ts_": {".ts", ".tsx", ".mts", ".cts"},
    "python_": {".py"},
    "md_": {".md", ".mdx"},
}
# Measured once per file (history, checkers, rollups), never per function.
_FILE_ONLY = {"commit_count", "churn_lines", "finding_count", "error_count", "complexity_avg", "average_function_length"}


def _applies(metric: str, suffix: str, symbol: bool) -> bool:
    if symbol and metric in _FILE_ONLY:
        return False
    for prefix, suffixes in _LANGUAGE_METRICS.items():
        if metric.startswith(prefix):
            return suffix in suffixes
    return suffix not in {".md", ".mdx"}


def measured(node: Node, path: str, *, symbol: bool = False) -> dict[str, Any]:
    """Every catalog metric the node has a value for (0 is kept), and the risk metrics that
    could apply to this language but are N/A here."""
    suffix = PurePosixPath(path.split("::", 1)[0]).suffix.lower()
    values: dict[str, Any] = {}
    na: list[str] = []
    for spec in metric_catalog.METRICS:
        if spec.id == "file_count":
            continue
        value = getattr(node.metrics, spec.id, None)
        if value is None:
            if spec.direction != "neutral" and _applies(spec.id, suffix, symbol):
                na.append(spec.id)
        elif value or spec.direction != "neutral":
            values[spec.id] = value
    return {"values": values, "na": na}


def render_markdown(payload: dict[str, Any], *, command: str = "srcly explain") -> str:
    """``command`` is how the user ran it (with the root argument), so the Next line runs as-is."""
    kind, scope = payload["kind"], payload["scope"]
    lines = [f"# srcly explain {scope} ({kind})", ""]
    if payload.get("note"):
        lines += [payload["note"], ""]
    next_at = next_line = None
    if kind == "folder":
        ranked = ", ".join(payload["classes"])
        if not payload["files"]:
            lines.append(f"No {ranked} files here.")
            hint = max(payload["left_out"], key=lambda r: r["files"], default=None)
            if hint:
                lines.append(f"Rank the {hint['files']} {hint['class']} files with `--include-class {hint['class']}`.")
            lines += ["", *left_out_lines(payload["left_out"])] if payload["left_out"] else []
            lines += ["", provenance_line(payload["analysis"])] if payload.get("analysis") else []
            return "\n".join(lines).rstrip() + "\n"
        lines.append(
            f"{payload['code_files']} ranked {'file' if payload['code_files'] == 1 else 'files'} ({ranked}). Score: the profile's weighted mix of complexity, size, "
            f"nesting and history, 1.0 = the repo's worst; {QUEUE_SCORE}+ is a finding. "
            "Pass any \"start at\" value to `--at`."
        )
        folders = payload["folders"]
        if folders and not (len(folders) == 1 and folders[0]["path"] == scope):
            lines += ["", "## Folders, worst first", "", f"| Folder | Files | LOC | {QUEUE_LABEL} | Worst | Its worst file: start at |", "| --- | ---: | ---: | ---: | ---: | --- |"]
            for f in folders:
                w = f["worst"]
                label = "(files here)" if f["path"] == scope else f"{f['path']}/"
                lines.append(f"| `{label}` | {f['code_files']} | {f['loc']} | {f['queue']} | {w['score']} | `{w['start_at']}` |")
            if payload["folders_omitted"]:
                lines.append(f"| +{payload['folders_omitted']} more | | | | | |")
        lines += ["", "## Files below, worst first", "", "| Score | Start at | Why |", "| ---: | --- | --- |"]
        for f in payload["files"]:
            lines.append(f"| {f['score']} | `{f['start_at']}` | {f['why']} |")
        if payload["files_omitted"]:
            lines.append(f"| | +{payload['files_omitted']} more | |")
        lines += ["", *left_out_lines(payload["left_out"])] if payload["left_out"] else []
        sub = [f["path"] for f in folders if f["path"] != scope]
        next_at = sub[0] if sub else payload["files"][0]["path"]
    else:
        if kind == "file":
            if payload["score"] is not None:
                standing = f"score {payload['score']}: {payload['why']}"
            else:
                standing = f"not ranked ({payload['class']} files are left out of the queue)"
            lines.append(f"Class: {payload['class']} ({payload['class_reason']}); {standing}.")
        else:
            start, end = payload["lines"]
            where = f"line {start}" if start == end else f"lines {start}–{end}"
            lines.append(f"{payload['symbol_kind']}, {where}.")
        rollup = _ROLLUP if kind == "file" else {}
        values = ", ".join(f"{k}={_na(v)}{rollup.get(k, '')}" for k, v in payload["metrics"]["values"].items())
        lines += ["", f"Measured: {values or 'nothing'}."]
        if payload["metrics"]["na"]:
            lines.append(f"N/A here (not 0): {', '.join(payload['metrics']['na'])}.")
        if payload.get("branches"):
            lines += ["", scope_evidence.branches_line(payload["branches"])]
        if payload.get("tests"):
            lines += ["", scope_evidence.tests_line(payload["tests"])]
        if payload.get("property"):
            lines += ["", payload["property"]]
        lines += _rule_finding_lines(payload.get("rule_findings"))
        if payload["symbols"]:
            lines += ["", "## Functions and classes, most complex first", "", "| Symbol | Lines | CCN | LOC | Nesting |", "| --- | --- | ---: | ---: | ---: |"]
            for s in payload["symbols"]:
                name = s["symbol"][len(scope) :] if s["symbol"].startswith(scope + "::") else s["symbol"]
                start, end = s["lines"]
                span = f"{start}" if start == end else f"{start}–{end}"
                lines.append(f"| `{name}` | {span} | {_na(s['complexity'])} | {_na(s['loc'])} | {_na(s['max_nesting_depth'])} |")
            if payload["symbols_omitted"]:
                lines.append(f"| +{payload['symbols_omitted']} more | | | | |")
        else:
            lines += ["", "No functions or classes inside."]
        if kind == "symbol":
            # The function itself is the next thing to read, not its smallest closure.
            start, end = payload["lines"]
            next_line = f"Next: read it with `sed -n '{start},{end}p' {shlex.quote(payload['file'])}`"
        elif payload["symbols"]:
            next_at = payload["symbols"][0]["at"]
    if payload.get("analysis"):
        lines += ["", provenance_line(payload["analysis"])]
    if next_at:
        next_line = f"Next: `{command} --at {shlex.quote(next_at)}`"
    if next_line:
        lines += ["", next_line]
    return "\n".join(lines) + "\n"


def _rule_finding_lines(found: dict[str, Any] | None) -> list[str]:
    """The scope's rule findings by line. Nothing when no checks ran, or none found and the count is N/A."""
    from app.services.findings import listing

    if found is None or not (found["findings"] or found["count"] is not None):
        return []
    if not found["findings"]:
        return ["", "No lint or rule findings here" + (f" (partial: {found['reason']})." if found["reason"] else ".")]
    total = sum(found["rules"].values())
    rules = ", ".join(f"{rule} {n}" for rule, n in sorted(found["rules"].items(), key=lambda kv: (-kv[1], kv[0])))
    partial = f", partial: {found['reason']}" if found["reason"] else ""
    lines = ["", f"## Rule findings, {total} ({rules}{partial})", ""]
    if found["shown"] < total:
        lines += [f"{found['shown']} of them, ranked as `srcly findings` ranks them, with each rule's first. `--limit N` lists more.", ""]
    return lines + [f"- {listing.line(f)}" for f in found["findings"]]


def left_out_lines(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return []
    parts = [f"{r['class']} {r['files']} (mostly {r['reason']}; top `{r['top']}`)" for r in rows]
    return [f"Not ranked as code: {'; '.join(parts)}. Add `--include-class <class>` to rank one."]


# File values that roll up from its functions, labeled so a sum is not read as one function's value.
_ROLLUP = {
    "complexity": " (worst function)",
    "max_nesting_depth": " (deepest function)",
    "parameter_count": " (sum over functions)",
    "complexity_avg": " (mean per function)",
    "average_function_length": " (mean per function)",
}


def _na(value: Any) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:.2f}".rstrip("0")
    return str(value)
