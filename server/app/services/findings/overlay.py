"""Lay findings over a scan tree: per-file counts, folder sums, root status."""

from __future__ import annotations

import os
from typing import Any, Callable, Optional

from app.services.analysis_types import FINDINGS_METRICS
from app.services.findings.model import FindingsResult
from app.services.findings.typescript import TS_EXTENSIONS

RUNNING_REASON = "Checks are still running"


def _na(metrics: dict[str, Any], reason: str) -> None:
    for name in FINDINGS_METRICS:
        metrics[name] = None
    reasons = dict(metrics.get("na_reasons") or {})
    reasons.update({name: reason for name in FINDINGS_METRICS})
    metrics["na_reasons"] = reasons


def _measured(metrics: dict[str, Any], findings: int, errors: int) -> None:
    metrics["finding_count"], metrics["error_count"] = findings, errors
    reasons = {k: v for k, v in (metrics.get("na_reasons") or {}).items() if k not in FINDINGS_METRICS}
    metrics["na_reasons"] = reasons or None


def uncovered_reason(path: str, result: FindingsResult) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in TS_EXTENSIONS and any(t.tool == "tsc" for t in result.tools):
        return "Not part of any checked tsconfig project"
    return f"No checker for {ext or 'extensionless'} files"


def file_counts(path: str, result: FindingsResult, per_file: dict[str, set[int]]) -> tuple[Optional[int], Optional[int], str]:
    """(findings, errors, N/A reason) for one file; ``per_file`` maps a file to the ids of the findings that name it."""
    if result.status == "running":
        return None, None, RUNNING_REASON
    if result.status != "ok":
        return None, None, result.reason or "Checks did not run"
    covering = result.covering(path)
    if not covering:
        return None, None, uncovered_reason(path, result)
    failed = next((t for t in covering if not t.ok), None)
    if failed is not None:
        return None, None, failed.reason
    unread = next((t for t in covering if path in t.unread), None)
    if unread is not None:
        return None, None, f"{unread.label} could not check this file: {unread.unread[path]}"
    ids = per_file.get(path, set())
    return len(ids), sum(result.findings[i].severity == "error" for i in ids), ""


def apply_to_tree(
    tree: dict[str, Any],
    result: FindingsResult,
    path_of: Callable[[str], Optional[str]] = lambda p: p,
) -> dict[str, Any]:
    """
    Set ``finding_count`` / ``error_count`` on every file of a ``Node`` JSON
    tree, and on each folder the findings found in it. A finding counts on
    each file it names (its own and its sites'), but once in a folder however
    many of its files are inside, as the Findings view counts it
    (``surface.in_scope``). A file no tool covers, or whose tool failed or
    timed out, is N/A with the reason, never 0; what other tools found there
    still counts in its folders. A folder is N/A only when nothing below it
    was checked and nothing was found. ``path_of`` maps a node's path to the absolute path the tools
    reported (identity by default). Scopes keep N/A: findings are per file.
    The root gets ``findings`` (status and the tools that ran). Mutates and
    returns ``tree``.
    """
    per_file: dict[str, set[int]] = {}
    for i, f in enumerate(result.findings):
        for path in f.files():
            per_file.setdefault(path, set()).add(i)

    def visit(node: dict[str, Any]) -> Optional[set[int]]:
        """
        The ids of the findings found under ``node``; ``None`` when nothing below was checked and nothing found.
        A file whose count is N/A (a covering tool failed or skipped it) still passes up what other tools found
        there, so a folder counts every finding found in it, as the Findings view does.
        """
        metrics = node.setdefault("metrics", {})
        kind = node.get("type")
        if kind == "file":
            path = path_of(node.get("path", ""))
            if path is None:
                _na(metrics, "Outside the checked folder")
                return None
            count, errors, reason = file_counts(path, result, per_file)
            if count is None:
                _na(metrics, reason)
                return per_file.get(path) or None
            _measured(metrics, count, errors or 0)
            return per_file.get(path, set())
        if kind != "folder":
            return None
        found: Optional[set[int]] = None
        for child in node.get("children") or []:
            ids = visit(child)
            if ids is not None:
                found = ids if found is None else found | ids
        if found is None:
            _na(metrics, RUNNING_REASON if result.status == "running" else "No file below was checked")
            return None
        _measured(metrics, len(found), sum(result.findings[i].severity == "error" for i in found))
        return found

    visit(tree)
    tree["findings"] = result.info()
    return tree


def file_findings(path: str, result: Optional[FindingsResult]) -> dict[str, Any]:
    """The findings list for one file, with the tools that covered it (the code viewer's evidence)."""
    if result is None:
        return {"status": "na", "reason": "No scan has run checks on this file", "tools": [], "findings": []}
    path = os.path.realpath(path)
    count, _errors, reason = file_counts(path, result, {})
    tools = [t.summary() for t in result.covering(path)] if result.status == "ok" else []
    # A tool that failed partway keeps what it found in the files it read: shown, but the count stays N/A.
    findings = [here.as_dict() for f in result.findings if (here := f.on(path)) is not None]
    if count is None:
        status = "running" if result.status == "running" else "na"
        return {"status": status, "reason": reason, "tools": tools, "findings": findings}
    return {"status": "ok", "reason": "", "tools": tools, "findings": findings}


def markers_for(path: str, result: Optional[FindingsResult]) -> dict[str, list[dict]]:
    """Code viewer line marks: every finding under ``finding_count``, errors also under ``error_count``."""
    data = file_findings(path, result)
    labels = {t["id"]: t["tool"] for t in data["tools"]}
    out: dict[str, list[dict]] = {}
    real = os.path.realpath(path)
    # Every line of this file a finding names: a cycle cut's two imports here are two marks.
    for f in result.findings if result is not None else []:
        tool = labels.get(f.tool, f.tool.split(":", 1)[0])
        for line in f.lines(real):
            marker = {"line": line, "end_line": line, "note": f"{tool} {f.rule}: {f.message.splitlines()[0]}"}
            out.setdefault("finding_count", []).append(marker)
            if f.severity == "error":
                out.setdefault("error_count", []).append(marker)
    for markers in out.values():
        markers.sort(key=lambda m: m["line"])
    return out
