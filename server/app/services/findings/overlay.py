"""Lay findings over a scan tree: per-file counts, folder sums, root status."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from app.services.analysis_types import FINDINGS_METRICS
from app.services.findings import projection
from app.services.findings.model import FindingsResult

RUNNING_REASON = projection.RUNNING_REASON


def _na(metrics: dict[str, Any], reason: str) -> None:
    for name in FINDINGS_METRICS:
        metrics[name] = None
    reasons = dict(metrics.get("na_reasons") or {})
    reasons.update({name: reason for name in FINDINGS_METRICS})
    metrics["na_reasons"] = reasons


def _measured(metrics: dict[str, Any], findings: int, errors: int, partial: str = "") -> None:
    metrics["finding_count"], metrics["error_count"] = findings, errors
    reasons = {k: v for k, v in (metrics.get("na_reasons") or {}).items() if k not in FINDINGS_METRICS}
    metrics["na_reasons"] = reasons or None
    # A partial cell is a lower bound: the count stands, with why it may be more.
    metrics["partial_reasons"] = {name: partial for name in FINDINGS_METRICS} if partial else None


def file_counts(path: str, result: FindingsResult) -> tuple[Optional[int], Optional[int], str]:
    """
    (findings, errors, why) for one file with every rule, as the projection reads it: why is the N/A reason when
    the count is None, why the count is only a lower bound when it is partial, else empty.
    """
    view = projection.Projection(Path(result.root), result, None, frozenset({path}))
    here = projection.rel(view.root, path)
    if here is None:
        return None, None, "Outside the checked folder"
    c = view.cell(at=here)
    return c["count"], c["errors"], c["reason"]


def tree_files(tree: dict[str, Any]) -> frozenset[str]:
    """The file paths of a ``Node`` JSON tree."""
    out: set[str] = set()
    stack = [tree]
    while stack:
        node = stack.pop()
        if node.get("type") == "file":
            out.add(node.get("path", ""))
        elif node.get("type") == "folder":
            stack.extend(node.get("children") or [])
    return frozenset(out)


def apply_to_tree(tree: dict[str, Any], result: FindingsResult, view: Optional[projection.Projection] = None) -> dict[str, Any]:
    """
    Set ``finding_count`` / ``error_count`` on every file and folder of a ``Node`` JSON tree from the findings
    projection (``view``, else one built for this tree's files), with no rule picked: the cells the Findings view
    and the Explorer read too. Each node takes its own cell; nothing here decides a count or an N/A. The root gets
    ``findings`` (status and the tools that ran). Mutates and returns ``tree``.
    """
    view = view or projection.for_tree(result, tree_files(tree))

    def visit(node: dict[str, Any]) -> None:
        kind = node.get("type")
        if kind not in ("file", "folder"):
            return
        metrics = node.setdefault("metrics", {})
        here = projection.rel(view.root, node["path"]) if node.get("path") is not None else None
        c = view.cell(at=here) if here is not None else {"count": None, "reason": "Outside the checked folder"}
        if c["count"] is None:
            _na(metrics, c["reason"])
        else:
            _measured(metrics, c["count"], c["errors"] or 0, c["reason"] if c["state"] == "partial" else "")
        for child in node.get("children") or []:
            visit(child)

    visit(tree)
    tree["findings"] = result.info()
    return tree


def file_findings(path: str, result: Optional[FindingsResult]) -> dict[str, Any]:
    """The findings list for one file, with the tools that covered it (the code viewer's evidence)."""
    if result is None:
        return {"status": "na", "reason": "No scan has run checks on this file", "tools": [], "findings": []}
    path = os.path.realpath(path)
    count, _errors, reason = file_counts(path, result)
    tools = [t.summary() for t in result.covering(path)] if result.status == "ok" else []
    # A tool that failed partway keeps what it found in the files it read: shown, as a lower bound (``partial``).
    findings = [here.as_dict() for f in result.findings if (here := f.on(path)) is not None]
    if count is None:
        status = "running" if result.status == "running" else "na"
        return {"status": status, "reason": reason, "tools": tools, "findings": findings}
    return {"status": "partial" if reason else "ok", "reason": reason, "tools": tools, "findings": findings}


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
