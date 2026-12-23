"""
Data-flow file facts from the engine's tier-1 ``fileFacts`` op
(docs/dataflow-engine.md): every rule that needs only the Program and the
checker, for every program file, with no route and no render path. A file's
value for a rule is the number of its findings with that rule, so a count and
its code-viewer marks come from one list.

The app runs it in the background after each scan (``dataflow_checks``) and
``srcly report`` runs it. The last result per root is kept on disk (``saved``),
so the app lays the counts over the tree and marks the code viewer from it
while the files still match.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from app.services.analysis_types import FACTS_METRICS
from app.services.dataflow import saved
from app.services.dataflow.models import FileFactsResult
from app.services.dataflow.saved import DECLARATION, RUNNING, TS_SUFFIXES

KIND = "dataflow-facts"
# Tier 1 reads the Program and its checker: about 5 s on a 250-file app; a cold Program on a big app takes longer.
FACTS_TIMEOUT = 600.0

DEFENSES = "dataflow_impossible_defenses"
FORKS = "dataflow_repeated_forks"
# Rule → the metric whose code-viewer marks show it. Relay findings mark under Prop Relay (a render-path metric) and count nowhere.
RULE_METRIC = {
    "impossible-defense": DEFENSES,
    "repeated-fork": FORKS,
    "context-relay": "dataflow_relay_hops",
    "broad-prop-bundle": "dataflow_relay_hops",
    "dropped-promise": "dataflow_dropped_promises",
    "outside-write": "dataflow_outside_writes",
    "io-site": "dataflow_io_sites",
}
COUNTED = {rule: metric for rule, metric in RULE_METRIC.items() if metric in FACTS_METRICS}
assert set(COUNTED.values()) == FACTS_METRICS

NOT_RUN = "Not checked yet: run the data-flow check (the app runs it after a scan; or `srcly report`)"
STALE = "Checked on older source: run the data-flow check again"
NOT_IN_PROGRAM = "Not in the data-flow program (a test, or outside its tsconfig)"
NO_JSX = "No JSX in this file: this metric reads components"
NO_NULL_PROOF = "No null proof: strictNullChecks is off"


@dataclass
class FactsReport(saved.Report):
    KIND = KIND
    OP = "fileFacts"
    MODEL = FileFactsResult
    NOT_RUN = NOT_RUN
    STALE = STALE

    def read_files(self) -> list[str]:
        return [f.file for f in self.result.files] if self.result else []

    def per_file(self) -> dict[str, dict[str, Optional[int]]]:
        """
        Absolute path → metric id → value for every file the op read: the
        number of its findings per counted rule. Repeated forks are None in a
        file with no JSX; impossible defenses are None with no null proof.
        """
        if self.result is None:
            return {}
        out: dict[str, dict[str, Optional[int]]] = {}
        for f in self.result.files:
            values: dict[str, Optional[int]] = {metric: 0 for metric in FACTS_METRICS}
            if not f.jsx:
                values[FORKS] = None
            if not self.result.nullProof:
                values[DEFENSES] = None
            out[self.path(f.file)] = values
        for finding in self.result.findings:
            metric = COUNTED.get(finding.rule)
            values = out.get(self.path(finding.file))
            if metric and values is not None and values[metric] is not None:
                values[metric] += 1
        return out


def cached(root: Path) -> Optional[FactsReport]:
    return saved.cached(FactsReport, root)


def snapshot(root: Path, fingerprint: Optional[str]) -> FactsReport:
    return saved.snapshot(FactsReport, root, fingerprint)


def collect(
    root: Path,
    *,
    fingerprint: Optional[str] = None,
    use_cache: bool = True,
    registry: Any = None,
) -> FactsReport:
    """The file facts for ``root`` (``saved.collect``): never raises, N/A with the reason."""
    return saved.collect(
        FactsReport, root, params={}, timeout=FACTS_TIMEOUT, fingerprint=fingerprint, use_cache=use_cache, registry=registry,
        not_typescript="Data-flow facts cover TypeScript and TSX only", failed="Data-flow facts not analyzed",
    )


# -- tree overlay and code-viewer marks ----------------------------------------


def apply_to_tree(
    tree: dict[str, Any],
    report: FactsReport,
    path_of: Callable[[str], Optional[str]] = lambda p: p,
    *,
    running: bool = False,
) -> dict[str, Any]:
    """
    Set the facts metrics on every TS/TSX file of a ``Node`` JSON tree and sum
    them into folders. A TS file always gets a value or the reason it has
    none, never 0 for a metric that does not apply. ``running``: a data-flow
    check runs for this root, so a missing result is being calculated.
    """
    per_file = report.per_file()
    if report.status != "ok":
        missing = RUNNING if running else report.reason
    else:
        missing = NOT_IN_PROGRAM

    def set_value(metrics: dict[str, Any], metric: str, value: Optional[int], reason: Optional[str]) -> None:
        metrics[metric] = value
        reasons = {k: v for k, v in (metrics.get("na_reasons") or {}).items() if k != metric}
        if reason:
            reasons[metric] = reason
        metrics["na_reasons"] = reasons or None

    def file_reason(metric: str) -> str:
        return NO_JSX if metric == FORKS else NO_NULL_PROOF

    def visit(node: dict[str, Any]) -> Optional[dict[str, Optional[int]]]:
        metrics = node.setdefault("metrics", {})
        if node.get("type") == "file":
            path = path_of(node.get("path", ""))
            if path is None or not path.endswith(TS_SUFFIXES):
                return None
            if path.endswith(".d.ts"):
                for metric in FACTS_METRICS:
                    set_value(metrics, metric, None, DECLARATION)
                return None
            values = per_file.get(path)
            for metric in FACTS_METRICS:
                value = values[metric] if values else None
                set_value(metrics, metric, value, None if value is not None else (file_reason(metric) if values else missing))
            return values
        if node.get("type") != "folder":
            return None
        below = [v for v in (visit(child) for child in node.get("children") or []) if v is not None]
        out: dict[str, Optional[int]] = {}
        for metric in FACTS_METRICS:
            measured = [v[metric] for v in below if v[metric] is not None]
            out[metric] = sum(measured) if measured else None
            # A folder with no measured file says why: the run's reason when it did not run, else that nothing below applies.
            reason = None if measured else (missing if report.status != "ok" else "No file below has a value for this metric")
            set_value(metrics, metric, out[metric], reason)
        return out

    visit(tree)
    return tree


def markers_for(path: str, report: Optional[FactsReport]) -> dict[str, list[dict]]:
    """Code-viewer lines behind each finding in the file, under the metric that counts it."""
    if report is None or report.status != "ok" or report.result is None:
        return {}
    path = os.path.normpath(path)
    out: dict[str, list[dict]] = {}
    for f in report.result.findings:
        if report.path(f.file) == path:
            out.setdefault(RULE_METRIC[f.rule], []).append({"line": f.line, "end_line": f.endLine, "note": f"dataflow {f.rule}: {f.message}"})
    return out


# -- report.md ------------------------------------------------------------------

# The rules report.md lists by line; outside writes and I/O sites are neutral facts, counted only.
LISTED = ("impossible-defense", "repeated-fork", "context-relay", "broad-prop-bundle", "dropped-promise")


def listed(root: Path | str) -> tuple[str, ...]:
    """``LISTED`` less the rules ``srcly.toml`` turns off."""
    from app.services import srcly_config

    off = srcly_config.load(Path(root)).off
    return tuple(r for r in LISTED if r not in off)


def render_section(report: FactsReport, where: Callable[[str], str] = lambda f: f, *, render_ran: bool = False, limit: int = 15) -> str:
    """``report.md``'s data-flow section: counts per rule, then the first findings of the listed rules."""
    lines = ["## Data flow", ""]
    if report.status != "ok" or report.result is None:
        return "\n".join([*lines, f"Not analyzed: {report.reason}", ""])
    r = report.result
    counts = {rule: 0 for rule in RULE_METRIC}
    for f in r.findings:
        counts[f.rule] += 1
    relays = counts["context-relay"] + counts["broad-prop-bundle"]
    plural = lambda n, one, many: f"{n} {one if n == 1 else many}"  # noqa: E731
    defenses = (
        f"{plural(counts['impossible-defense'], 'type-impossible `??`/`?.` guard', 'type-impossible `??`/`?.` guards')}"
        if r.nullProof
        else "no impossible guards (strictNullChecks is off, so no type proves a value present)"
    )
    lines.append(
        f"The TypeScript checker read {plural(r.counts.files, 'file', 'files')} and found {defenses}, "
        f"{plural(counts['dropped-promise'], 'dropped promise', 'dropped promises')}, "
        f"{plural(counts['repeated-fork'], 'repeated fork', 'repeated forks')} and "
        f"{plural(relays, 'prop relay', 'prop relays')} to same-feature children. "
        f"It also counted {plural(counts['outside-write'], 'outside write', 'outside writes')} and "
        f"{plural(counts['io-site'], 'I/O site', 'I/O sites')}: facts, not faults."
        + (" Read `dataflow.md` for ranked work packets, candidate edits, the risk queue and the stop recommendation." if render_ran else "")
    )
    on = listed(report.root)
    rows = [f for f in r.findings if f.rule in on]
    lines.extend(["", "| Rule | Where | Finding |", "| --- | --- | --- |"])
    for f in rows[:limit]:
        lines.append(f"| {f.rule} | `{where(f.file)}:{f.line}` | {f.message.replace('|', '\\|')} |")
    if not rows:
        lines.append("| – | | No data-flow findings |")
    elif len(rows) > limit:
        lines.append(f"| +{len(rows) - limit} more | | Each one is also a code-viewer mark. |")
    return "\n".join([*lines, ""])
