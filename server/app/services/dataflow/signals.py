"""
Render-path metrics for srcly's pipelines (M7): the four per-file metrics that
need a traced path to a JSX sink, and ``dataflow.md``, from the engine's
tier-2 ``fileSignals`` op. Every rule that needs only the checker (impossible
defenses, repeated forks, relays) is ``facts.py``'s.

Tier 2 builds the legacy render-path report, which takes minutes on a big
app, so nothing runs it by default: ``srcly report --dataflow``,
``srcly compare --dataflow`` and the app's render-path check ask for it. The
last result per root is kept on disk, so the app colors the treemap from it
while the files still match.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from app.services.analysis_types import RENDER_METRICS
from app.services.dataflow import saved
from app.services.dataflow.models import FileSignalsResult
from app.services.dataflow.saved import DECLARATION, TS_SUFFIXES

# The legacy report on a big app takes minutes; ``SRCLY_DATAFLOW_TIMEOUT`` still overrides it.
SIGNALS_TIMEOUT = 1800.0
KIND = "dataflow-signals"

# Catalog metric id → engine field. A folder holds the worst (max) of its files.
FIELDS: dict[str, str] = {
    "dataflow_relay_hops": "relayHops",
    "dataflow_fan_out": "fanOut",
    "dataflow_representation_changes": "representationChanges",
    "dataflow_path_depth": "pathDepth",
}
assert set(FIELDS) == RENDER_METRICS

NOT_RUN = "Not checked yet: run the render-path check (or `srcly report --dataflow`)"
STALE = "Checked on older source: run the render-path check again (or `srcly report --dataflow`)"
NO_JSX = "No JSX in this file: render-path metrics do not apply"


@dataclass
class Signals(saved.Report):
    KIND = KIND
    OP = "fileSignals"
    MODEL = FileSignalsResult
    NOT_RUN = NOT_RUN
    STALE = STALE

    def read_files(self) -> list[str]:
        return [item.file for item in self.result.files] if self.result else []

    def per_file(self) -> dict[str, Optional[dict[str, int]]]:
        """Absolute path → metric id → value for every file the engine analyzed; None for a file with no JSX."""
        if self.result is None:
            return {}
        out: dict[str, Optional[dict[str, int]]] = {}
        for item in self.result.files:
            m = item.metrics.model_dump()
            out[self.path(item.file)] = {metric: m[name] for metric, name in FIELDS.items()} if item.jsx else None
        return out


def cached(root: Path) -> Optional[Signals]:
    return saved.cached(Signals, root)


def snapshot(root: Path, fingerprint: Optional[str]) -> Signals:
    """The saved result for exactly this scan root and these files, or N/A naming why. The engine never starts here."""
    return saved.snapshot(Signals, root, fingerprint)


def collect(
    root: Path,
    *,
    fingerprint: Optional[str] = None,
    use_cache: bool = True,
    close_after: bool = False,
    registry: Any = None,
) -> Signals:
    """
    Signals for ``root`` (``saved.collect``): never raises, N/A with the
    reason. ``close_after`` stops the engine when done (compare's throwaway
    checkouts).
    """
    from app.services.dataflow import engine as dataflow_engine

    try:
        return saved.collect(
            Signals, root, params={}, timeout=SIGNALS_TIMEOUT, fingerprint=fingerprint, use_cache=use_cache, registry=registry,
            not_typescript="Data-flow signals cover TypeScript and TSX only", failed="Data flow not analyzed",
        )
    finally:
        if close_after:
            (registry or dataflow_engine.registry).close(root.resolve())


# -- tree overlay ---------------------------------------------------------------


def _set(metrics: dict[str, Any], values: Optional[dict[str, int]], reason: Optional[str]) -> None:
    for name in RENDER_METRICS:
        metrics[name] = values[name] if values else None
    reasons = {k: v for k, v in (metrics.get("na_reasons") or {}).items() if k not in RENDER_METRICS}
    if reason:
        reasons.update({name: reason for name in RENDER_METRICS})
    metrics["na_reasons"] = reasons or None


def apply_to_tree(
    tree: dict[str, Any],
    signals: Signals,
    path_of: Callable[[str], Optional[str]] = lambda p: p,
) -> dict[str, Any]:
    """
    Set the render-path metrics on every TS/TSX file of a ``Node`` JSON tree
    and roll them into folders (the worst path below). A TS file the engine did
    not analyze, one with no JSX, or a ``.d.ts``, is N/A with the reason, never 0; other
    languages stay unmeasured. The root gets ``dataflow`` (status and reason).
    """
    per_file = signals.per_file()
    missing = signals.reason if signals.status != "ok" else "Not in the data-flow program (a test, or outside its tsconfig)"

    def visit(node: dict[str, Any]) -> Optional[dict[str, int]]:
        metrics = node.setdefault("metrics", {})
        kind = node.get("type")
        if kind == "file":
            path = path_of(node.get("path", ""))
            if path is None or not path.endswith(TS_SUFFIXES):
                return None
            if path.endswith(".d.ts"):
                _set(metrics, None, DECLARATION)
                return None
            if path not in per_file:
                _set(metrics, None, missing)
                return None
            values = per_file[path]
            _set(metrics, values, None if values else NO_JSX)
            return values
        if kind != "folder":
            return None
        total: Optional[dict[str, int]] = None
        for child in node.get("children") or []:
            values = visit(child)
            if values is not None:
                total = dict(values) if total is None else {m: max(total[m], values[m]) for m in RENDER_METRICS}
        _set(metrics, total, None)
        return total

    visit(tree)
    tree["dataflow"] = {"status": signals.status, "reason": signals.reason}
    return tree
