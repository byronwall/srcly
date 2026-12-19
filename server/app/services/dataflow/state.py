"""
Implicit state machines from the engine's tier-1 ``stateSignals`` op
(docs/dataflow-engine.md, Implicit state): state clusters (Rule A), busy flags
that a superseding call never clears (Rule B, ``stuck``), and overloaded status
cells (Rule C).

``srcly state`` and ``srcly report --state`` (or ``--dataflow``) run it. The
last result per root is kept on disk, so the app lays the
``dataflow_implicit_state`` count over the tree and marks the code viewer from
it while the files still match; the app never starts the engine for it.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from app.services.dataflow import saved
from app.services.dataflow.engine import EngineError
from app.services.dataflow.models import StateCluster, StateSignalsResult

KIND = "dataflow-state"
METRIC = "dataflow_implicit_state"
# Tier 1 reads the Program and its checker: seconds, but a cold Program on a big app takes longer.
STATE_TIMEOUT = 600.0
TS_SUFFIXES = (".ts", ".tsx", ".mts", ".cts")


@dataclass
class StateReport:
    root: str
    """The engine root, absolute; result paths are relative to it."""
    status: str
    """``ok`` or ``na``."""
    reason: str = ""
    result: Optional[StateSignalsResult] = None
    fingerprint: Optional[str] = None
    started: float = 0.0
    """When the engine began reading the files: a file changed after it has lines this result does not match."""
    digests: dict[str, str] = field(default_factory=dict)
    """Absolute path → digest of each file the op read, taken when it finished: the code viewer marks a file only while its bytes match."""

    def key(self) -> Optional[str]:
        """Which result this is: the tree carries it, so the code viewer marks from this very result or not at all.
        A refresh that finds the same things keeps the key, so the open tree keeps its marks."""
        if self.status != "ok" or not self.fingerprint or self.result is None:
            return None
        found = json.dumps(self.result.model_dump(exclude_unset=True), sort_keys=True)
        return f"{self.fingerprint}@{hashlib.sha256(found.encode()).hexdigest()[:16]}"

    def path(self, rel: str) -> str:
        """An engine path (``/``-separated, relative to the root) as the scan spells absolute paths."""
        return os.path.normpath(os.path.join(self.root, rel))

    def stuck(self) -> list[tuple[str, Any]]:
        """``(file, finding)`` for every busy flag a superseding call never clears."""
        if self.result is None:
            return []
        return [(t.file, f) for t in self.result.tokens for f in t.findings if f.stuck]

    def stale(self) -> list[tuple[str, str, Any]]:
        if self.result is None:
            return []
        return [(t.file, t.token, f) for t in self.result.tokens for f in t.findings if not f.stuck]

    def per_file(self) -> dict[str, int]:
        """Absolute path → hits that live in the file (clusters, stuck flags, status cells), for every file the op read."""
        if self.result is None:
            return {}
        out = {self.path(f): 0 for f in self.result.files}
        hits = [c.file for c in self.result.clusters] + [f for f, _ in self.stuck()] + [s.file for s in self.result.statuses]
        for f in hits:
            key = self.path(f)
            if key in out:
                out[key] += 1
        return out

    def as_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "status": self.status,
            "reason": self.reason,
            "fingerprint": self.fingerprint,
            "started": self.started,
            "digests": self.digests,
            "result": self.result.model_dump(exclude_unset=True) if self.result else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StateReport":
        result = data.get("result")
        return cls(
            root=data["root"],
            status=data["status"],
            reason=data.get("reason", ""),
            fingerprint=data.get("fingerprint"),
            started=data.get("started", 0.0),
            digests=data.get("digests") or {},
            result=StateSignalsResult.model_validate(result) if result else None,
        )


def digest(path: str) -> Optional[str]:
    """A file's content digest, or None when it cannot be read."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def file_digests(report: StateReport) -> dict[str, str]:
    """The digest of every file the op read, by absolute path."""
    files = report.result.files if report.result else []
    return {p: d for p in (report.path(f) for f in files) if (d := digest(p)) is not None}


def cached(root: Path) -> Optional[StateReport]:
    """The last saved result for ``root``; an entry from before ``started`` was recorded is a miss, so the next run recomputes it."""
    hit = saved.load(KIND, root, StateReport.from_dict)
    return hit if hit is not None and hit.started else None


NOT_RUN = "Not checked yet: run `srcly state` (or `srcly report --state`) on this folder"
STALE = "Checked on older source: run `srcly state` again"


def snapshot(root: Path, fingerprint: Optional[str]) -> StateReport:
    """
    The saved result for exactly this scan root and these files, or N/A with
    how to get one. The tree and the code viewer both read it, so a result
    saved for a nested folder never stands in for the scan's own.
    """
    hit = cached(root)
    if hit is None or fingerprint is None:
        return StateReport(str(root.resolve()), "na", NOT_RUN)
    if hit.fingerprint != fingerprint:
        return StateReport(str(root.resolve()), "na", STALE)
    return hit


def collect(
    root: Path,
    *,
    fingerprint: Optional[str] = None,
    use_cache: bool = True,
    registry: Any = None,
) -> StateReport:
    """
    The implicit-state report for ``root``. Never raises: no Node, no engine, a
    Python root, a crash or a timeout comes back N/A with the reason. Reuses the
    saved result when ``fingerprint`` matches it, and saves a new one.
    """
    from app.services.dataflow import engine as dataflow_engine

    root = root.resolve()
    if use_cache and fingerprint:
        hit = cached(root)
        if hit is not None and hit.fingerprint == fingerprint and hit.status == "ok":
            return hit
    registry = registry or dataflow_engine.registry
    started = time.time()
    try:
        found = registry.probe(root)
        if not found.available:
            report = StateReport(str(root), "na", found.message or found.reason or "The data-flow engine is unavailable")
        elif found.language != "typescript":
            report = StateReport(str(root), "na", "Implicit-state checks cover TypeScript and TSX only")
        else:
            timeout = dataflow_engine.timeout_override() or STATE_TIMEOUT
            result = StateSignalsResult.model_validate(registry.query(root, "stateSignals", {}, timeout=timeout))
            report = StateReport(str(root), "ok", result=result)
    except EngineError as exc:
        report = StateReport(str(root), "na", f"Implicit state not analyzed: {exc.message}")
    report.fingerprint, report.started = fingerprint, started
    # Taken after the run: a file written during it fails the viewer's mtime check instead.
    report.digests = file_digests(report)
    # An N/A result is saved too, so the app can say why the count is missing; the next run tries again.
    if fingerprint:
        saved.save(KIND, root, report.as_dict())
    return report


# -- tree overlay and code-viewer marks ----------------------------------------


def apply_to_tree(tree: dict[str, Any], report: StateReport, path_of: Callable[[str], Optional[str]] = lambda p: p) -> dict[str, Any]:
    """
    Set ``dataflow_implicit_state`` on every TS/TSX file of a ``Node`` JSON tree
    and sum it into folders. A TS file the op did not read is N/A with the
    reason, never 0.
    """
    per_file = report.per_file()
    missing = report.reason if report.status != "ok" else "Not read by the implicit-state checks (outside the tsconfig, or a test or fixture)"

    def set_value(metrics: dict[str, Any], value: Optional[int], reason: Optional[str]) -> None:
        metrics[METRIC] = value
        reasons = {k: v for k, v in (metrics.get("na_reasons") or {}).items() if k != METRIC}
        if reason:
            reasons[METRIC] = reason
        metrics["na_reasons"] = reasons or None

    def visit(node: dict[str, Any]) -> Optional[int]:
        metrics = node.setdefault("metrics", {})
        if node.get("type") == "file":
            path = path_of(node.get("path", ""))
            if path is None or not path.endswith(TS_SUFFIXES):
                return None
            if path.endswith(".d.ts"):
                set_value(metrics, None, "Declaration files hold no state")
                return None
            value = per_file.get(path)
            set_value(metrics, value, None if value is not None else missing)
            return value
        if node.get("type") != "folder":
            return None
        values = [v for v in (visit(child) for child in node.get("children") or []) if v is not None]
        # A folder with no measured file says why: the run's reason when it did not run, else that nothing below was read.
        set_value(metrics, sum(values) if values else None, None if values else (missing if report.status != "ok" else "No file below was read by the implicit-state checks"))
        return sum(values) if values else None

    visit(tree)
    return tree


def markers_for(path: str, report: Optional[StateReport]) -> dict[str, list[dict]]:
    """
    Code-viewer lines behind the implicit-state hits: each cluster write and
    guard, each stuck flag, each status value.
    """
    if report is None or report.status != "ok" or report.result is None:
        return {}
    path = os.path.normpath(path)
    here = lambda f: report.path(f) == path  # noqa: E731
    marks: list[dict] = []
    for c in report.result.clusters:
        slots = ", ".join(c.slots)
        for w in c.writers:
            if here(w.file or c.file):
                where = "" if not w.file else f" ({c.file}'s state)"
                marks += [{"line": n, "end_line": n, "note": f"implicit state: {w.name} writes {', '.join(w.slots)}{where}; one machine with {slots}"} for n in w.lines]
        for g in c.guards:
            if here(g.file) and g.file != c.file:
                marks.append({"line": g.line, "end_line": g.line, "note": f"implicit state: tests {', '.join(g.slots)} of {c.file}; the machine should own this guard"})
    for file, f in report.stuck():
        if here(file):
            missing = ", ".join(m.name for m in f.missing)
            marks += [{"line": n, "end_line": n, "note": f"implicit state: {f.slot} stays set when {missing} supersedes {f.writer.name}"} for n in f.lines]
    for s in report.result.statuses:
        values = ", ".join(v.value for v in s.values)
        for v in s.values:
            note = f"implicit state: {s.cell} = {v.value!r} (one of {values}, set by {s.writers} functions)"
            if here(s.file):
                marks += [{"line": n, "end_line": n, "note": note} for n in v.lines]
            # A writer in another file: its lines are not in the result, so mark the function that sets the value.
            marks += [{"line": w.line, "end_line": w.line, "note": f"{note}; {s.file}'s state"} for w in v.writers if w.file and here(w.file)]
    return {METRIC: sorted(marks, key=lambda m: m["line"])} if marks else {}


# -- report.md and the CLI -------------------------------------------------------


def _cluster_row(c: StateCluster, where: Callable[[str], str]) -> str:
    writers = ", ".join(f"{w.name}" + (f" ({w.file})" if w.file else "") for w in c.writers)
    outside = sorted({g.file for g in c.guards if g.file != c.file})
    return f"| `{where(c.file)}` | {', '.join(c.slots)} | {writers} | {len(c.guards)}" + (f" ({len(outside)} outside: {', '.join(outside[:3])})" if outside else "") + " |"


def render_section(report: StateReport, where: Callable[[str], str] = lambda f: f, limit: int = 10) -> str:
    """``report.md``'s implicit-state section: stuck flags and status cells first, then clusters, then the work packet."""
    lines = ["## Implicit state", ""]
    if report.status != "ok" or report.result is None:
        return "\n".join([*lines, f"Not analyzed: {report.reason}", ""])
    r = report.result
    if not r.files:
        return "\n".join([*lines, "Not analyzed: the engine read no TypeScript files under this root (no tsconfig includes them, or all are tests or fixtures).", ""])
    stuck, stale = report.stuck(), report.stale()
    lines.append(
        f"The data-flow engine read {r.counts.files} TypeScript files and found {len(stuck)} stuck busy "
        f"{'flag' if len(stuck) == 1 else 'flags'}, {len(r.statuses)} overloaded status "
        f"{'cell' if len(r.statuses) == 1 else 'cells'} and {len(r.clusters)} state "
        f"{'cluster' if len(r.clusters) == 1 else 'clusters'}: slots that several functions write together, with no code that names the states."
    )
    if stuck:
        lines += ["", "### Stuck busy flags", "", "| Where | Flag | Set by | Never cleared by |", "| --- | --- | --- | --- |"]
        for file, f in stuck:
            lines.append(f"| `{where(file)}:{f.lines[0]}` | {f.slot} | {f.writer.name} | {', '.join(m.name for m in f.missing)} |")
    if r.statuses:
        lines += ["", "### Overloaded status cells", "", "| Where | Cell | Values | Writers |", "| --- | --- | --- | ---: |"]
        for s in r.statuses:
            lines.append(f"| `{where(s.file)}` | {s.cell} | {', '.join(v.value for v in s.values)} | {s.writers} |")
    if r.clusters:
        lines += ["", "### State clusters", "", "| Where | Slots | Writers | Guards |", "| --- | --- | --- | --- |"]
        lines += [_cluster_row(c, where) for c in r.clusters[:limit]]
        if len(r.clusters) > limit:
            lines.append(f"| +{len(r.clusters) - limit} more | | | Each one is also a code-viewer mark. |")
    if stale:
        detail = "; ".join(f"`{where(file)}` {f.slot} ({f.writer.name}, not reset by {', '.join(m.name for m in f.missing)})" for file, _, f in stale[:8])
        lines += ["", f"Low priority: {len(stale)} stale {'value' if len(stale) == 1 else 'values'} behind a request token, most in `dispose`: {detail}."]
    if stuck or r.statuses or r.clusters:
        lines += [
            "",
            "### Work packet: make one machine explicit",
            "",
            "Take the top file above. In TASK-0102 this process found 9 new bugs in 3 files.",
            "",
            "1. List its slots and every writer. Name the states the slots encode together, and the events (each writer, timer, response and outside change).",
            "2. Write the transition table: one row per state, one column per event. In each cell, write what the code does now and what it should do.",
            "3. Add the guards from other files (the Guards column) as transitions the machine owns.",
            "4. Write one probe test for each cell where the code does the wrong thing. Run them on the current code and record which fail.",
            "5. Then replace the slots with one state field whose kind names the state, and derive flags such as a save bar or a busy spinner from it.",
        ]
    return "\n".join([*lines, ""])


def run(root: Path, output_format: str = "md", refresh: bool = False) -> str:
    """``srcly state``: the report as Markdown, or the engine result as JSON."""
    from app.services import cache

    report = collect(root, fingerprint=cache.fingerprint(root.resolve()), use_cache=not refresh)
    if output_format == "json":
        # The engine's own result, as its schema writes it; an N/A run names its outcome and reason.
        if report.result is None:
            return json.dumps({"outcome": "not-analyzed", "reason": report.reason}, indent=1)
        return json.dumps(report.result.model_dump(mode="json", exclude_unset=True), indent=1)
    base = Path(report.root)
    prefix = os.path.relpath(base, root.resolve())
    return render_section(report, lambda f: f if prefix in (".", "") else f"{prefix}/{f}")
