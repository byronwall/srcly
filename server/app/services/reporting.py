from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Literal, Optional

from app.models import AnalysisInfo, IgnoredRoot, Metrics, Node
from app.services.analysis_types import ACTIVITY_METRICS, FACTS_METRICS, FINDINGS_METRICS, STATE_METRICS
from app.services import activity, analysis, findings as lint_findings, metric_catalog, quadrants, scopes
from app.services.capabilities import facts as capability_facts
from app.services.findings import listing as rule_listing, stakes
from app.services.file_classes import classify
from app.services.scan_workers import CancelToken

ARTIFACT_VERSION = 1

ProfileName = Literal["general", "frontend", "backend", "typescript", "python", "docs"]
OutputFormat = Literal["markdown", "json", "both"]

DEFAULT_DEPRIORITIZED_PATHS = (".agents/", ".claude/", "docs/idea/", "vendor/", "vendors/", "node_modules/")


# Report profiles weight risk metrics for the composite findings queue. The
# weights live on each metric in the catalog; neutral metrics have none.
PROFILE_WEIGHTS: dict[str, dict[str, float]] = metric_catalog.profile_weights()


def scan_tree(
    root_path: Path,
    *,
    verbose: bool = False,
    activity_window: str | None = None,
    refresh: bool = False,
    facts: bool = True,
    dataflow: bool = False,
    reads: Optional[frozenset[str]] = None,
) -> Node:
    """
    Scan ``root_path`` and lay Git activity for ``activity_window`` (default
    90d) and lint/type-check findings over it. The checks run beside the scan.

    The analysis tree is shared with the app's cache: while no file under the
    root has changed, a second command (or the app) reuses it instead of
    rescanning. ``refresh`` rescans and reruns the checks. ``facts`` runs the
    data-flow engine's file facts and implicit-state checks (tier 1, about
    5 s on the first run, then reused while the files match) and lays their
    counts over the tree; ``tree._facts`` and ``tree._state`` keep the
    results. Without it, their metrics are N/A "Not checked yet". ``dataflow``
    also runs the render-path report (minutes on a big app) and lays its
    metrics over the tree; ``tree._dataflow`` keeps the result.
    ``reads`` names the metrics the caller reads: activity and findings that
    none of them need are left off (N/A), and the checks never run.
    """
    from app.services import cache

    root = root_path.resolve()
    fingerprint = cache.fingerprint(root)
    from app.services.dataflow import facts as dataflow_facts
    from app.services.dataflow import signals as dataflow_signals
    from app.services.dataflow import state as dataflow_state

    facts = facts and (reads is None or bool(reads & (FACTS_METRICS | STATE_METRICS)))

    def run_engine() -> tuple[Any, Any, Any]:
        # The engine answers one request at a time: the seconds-long tier-1 ops go before the minutes-long legacy report.
        cancel.raise_if_cancelled()
        found = dataflow_facts.collect(root, fingerprint=fingerprint, use_cache=not refresh) if facts else None
        cancel.raise_if_cancelled()
        machines = dataflow_state.collect(root, fingerprint=fingerprint, use_cache=not refresh) if facts else None
        cancel.raise_if_cancelled()
        flow = dataflow_signals.collect(root, fingerprint=fingerprint, use_cache=not refresh) if dataflow else None
        return found, machines, flow

    with ThreadPoolExecutor(max_workers=2) as pool, _stopping(root, cancel := CancelToken()) as jobs:
        checks = (
            pool.submit(lambda: lint_findings.collect(root, fingerprint=fingerprint, use_cache=not refresh, cancel=cancel))
            if reads is None or reads & FINDINGS_METRICS
            else None
        )
        engine = pool.submit(run_engine) if facts or dataflow else None
        jobs += [job for job in (checks, engine) if job]
        data, entry, scanned_at, scan_seconds = load_or_scan(root, fingerprint, refresh=refresh, verbose=verbose)
        if reads is None or reads & ACTIVITY_METRICS:
            data = activity.apply_to_scan(data, root, activity_window)
        checked = checks.result() if checks else None
        if checked is not None:
            lint_findings.apply_to_tree(data, checked)
        facts_report, state_report, signals = engine.result() if engine else (None, None, None)
        # Not run: each TS file's data-flow metrics are N/A "Not checked yet", never unmeasured.
        dataflow_facts.apply_to_tree(data, facts_report or dataflow_facts.FactsReport(str(root), "na", dataflow_facts.NOT_RUN))
        dataflow_state.apply_to_tree(data, state_report or dataflow_state.StateReport(str(root), "na", dataflow_state.NOT_RUN))
        dataflow_signals.apply_to_tree(data, signals or dataflow_signals.Signals(str(root), "na", dataflow_signals.NOT_RUN))
    tree = Node.model_validate(data)
    if not tree.metrics.file_count and (tree := tree.model_copy(update={"ignored": analysis.ignored_root(root)})).ignored:
        print(f"Warning: {ignored_note(tree.ignored)}", file=sys.stderr, flush=True)
    tree._facts = facts_report
    tree._dataflow = signals
    tree._checks = checked
    tree._state = state_report
    tree._scan = data
    tree._analysis = AnalysisInfo(
        reused=entry is not None,
        scanned_at=datetime.fromtimestamp(scanned_at, timezone.utc).isoformat(timespec="seconds"),
        scan_seconds=round(scan_seconds, 2),
        files_failed=tree.metrics.analysis_failed_count,
    )
    return tree


@contextmanager
def _stopping(root: Path, cancel: CancelToken) -> Iterator[list[Future]]:
    """
    Stop the block's jobs when it fails (Ctrl+C), since the pool it runs in waits for them. The tools stop on
    ``cancel``; a request to the data-flow engine ends when the engine closes, asked again and again because a job may be
    about to start one.
    """
    from app.services.dataflow import engine

    jobs: list[Future] = []
    try:
        yield jobs
    except BaseException:
        cancel.cancel()
        engine.registry.close(root)
        while wait(jobs, timeout=0.2).not_done:
            engine.registry.close(root)
        raise


def ignored_note(ignored: IgnoredRoot) -> str:
    return (f"no file was scanned, because Git ignores {ignored.folder} (`{ignored.pattern}`, {ignored.source}). "
            "The counts of 0 do not mean that the folder is empty.")


def load_or_scan(root: Path, fingerprint: str, *, refresh: bool = False, verbose: bool = False):
    """
    The raw analysis tree of ``root`` as JSON data, from the app's cache while no
    file changed, else a fresh scan that is saved to it. Returns ``(data, cache
    entry or None, scanned_at, scan_seconds)``. No Git activity or findings.
    """
    from app.services import cache

    entry = None if refresh else cache.analysis_cache.load(root, fingerprint)
    if entry is not None:
        if verbose:
            print(f"♻️  Reusing the cached analysis of {root} (files unchanged)", file=sys.stderr, flush=True)
        return json.loads(entry.data), entry, entry.created_at, entry.scan_seconds
    scanned_at, started = time.time(), time.monotonic()
    raw = analysis.scan_codebase_json(root, verbose=verbose)
    data = json.loads(raw)
    scan_seconds = time.monotonic() - started
    cache.analysis_cache.save(
        root,
        fingerprint,
        cache.pack(raw),
        files_total=int(data.get("metrics", {}).get("file_count") or 0),
        files_failed=int(data.get("metrics", {}).get("analysis_failed_count") or 0),
        scan_seconds=scan_seconds,
    )
    return data, None, scanned_at, scan_seconds


def write_scan(
    root_path: Path,
    out_path: Path,
    *,
    refresh: bool = False,
    activity_window: str | None = None,
    verbose: bool = False,
) -> Path:
    tree = scan_tree(root_path, activity_window=activity_window, refresh=refresh, verbose=verbose)
    if str(out_path) == "-":
        print(_json_dumps(_node_to_json(tree)), end="")
        return out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(_json_dumps(_node_to_json(tree)), encoding="utf-8")
    return out_path


def build_report_payload(
    root_path: Path,
    *,
    profile: str = "general",
    metric: str | None = None,
    limit: int = 50,
    refresh: bool = False,
    tree_depth: int = 3,
    tree_top: int = 6,
    include_tree: bool = False,
    include_dependencies: bool = False,
    focus_paths: Iterable[str] | None = None,
    deprioritize_paths: Iterable[str] | None = DEFAULT_DEPRIORITIZED_PATHS,
    agent_compact: bool = False,
    verbose: bool = True,
    output_format: OutputFormat = "both",
    activity_window: str | None = None,
    quadrant: str | None = None,
    quadrant_cohort: str | None = None,
    include_classes: Iterable[str] = ("code",),
    facts: bool = True,
    dataflow: bool = False,
    dataflow_full: bool = False,
) -> dict[str, Any]:
    if profile not in PROFILE_WEIGHTS:
        raise ValueError(f"Unknown profile: {profile}")
    metric = metric or metric_catalog.profile_lead(profile)
    root_path = root_path.resolve()

    tree = scan_tree(
        root_path, verbose=verbose, activity_window=activity_window, refresh=refresh, facts=facts, dataflow=dataflow
    )
    rank_options = dict(
        profile=profile,
        root_path=root_path,
        focus_paths=focus_paths,
        deprioritize_paths=deprioritize_paths,
        classes=include_classes,
    )
    ranked = rank_nodes(tree, cohort="file", **rank_options)
    by_metric = {
        cohort: rank_by_metric(tree, metric, cohort=cohort, root_path=root_path) for cohort in ("file", "function")
    }
    findings = build_findings(ranked, limit=limit, classes=include_classes, root_path=root_path)
    folders = scopes.explain(
        tree, root_path, ".", {item["path"]: item for item in ranked}, limit=8, classes=tuple(include_classes)
    )
    quadrant_result = (
        quadrants.build_quadrants(
            tree,
            quadrant,
            cohort=quadrant_cohort,
            root_path=root_path,
            display_path=lambda p: scopes.rel(p, root_path),
        )
        if quadrant
        else None
    )
    summary_tree = summarize_tree(
        tree, ranked, root_path=root_path, max_depth=tree_depth, top_children=tree_top, classes=include_classes
    )
    manifest = build_manifest(root_path=root_path, profile=profile)
    capabilities_section = capability_facts.report_section(
        root_path, build_findings(ranked, limit=len(ranked), classes=include_classes), scopes.start_at, scan=tree._scan
    )
    manifest["ignored"] = tree.ignored.model_dump() if tree.ignored else None
    manifest["activity"] = tree.activity.model_dump() if tree.activity else None
    manifest["checks"] = tree.findings.model_dump() if tree.findings else None
    signals = tree._dataflow
    facts_report = tree._facts
    # The data-flow sections are for TypeScript roots: a Python or docs repo's report does not say the engine skipped it.
    from app.services.dataflow import availability

    typescript = availability.provider(root_path) == "typescript"
    manifest["dataflow"] = (
        {"status": facts_report.status, "reason": facts_report.reason, "findings": len(facts_report.result.findings) if facts_report.result else 0}
        if facts_report
        else None
    )
    manifest["analysis"] = scopes.provenance(tree, root_path)
    manifest["cache_used"] = bool(tree._analysis and tree._analysis.reused)
    metrics_schema = build_metrics_schema()
    top_findings_limit = min(limit, 20 if agent_compact else 10)
    checks = tree._checks
    # Rule findings (lint, type and srcly's rules), ranked as `srcly findings` ranks them.
    rule_rows = rule_listing.ranked(root_path, checks.findings) if checks else []
    top_findings = {
        "findings": findings[:top_findings_limit],
        "rule_findings": rule_listing.pick(rule_rows, rule_listing.REPORT_TOP)["findings"],
    }
    action_plan_markdown = render_action_plan(
        findings=findings, profile=profile, rule_rows=rule_rows, not_checked=rule_listing.not_checked(checks) if checks else []
    )
    payload = {
        "manifest": manifest,
        "tree_summary": summary_tree,
        "hotspots": {
            "metric": metric,
            "label": by_metric["file"]["label"],
            "rankings": by_metric["file"]["ranked"][:limit],
            "function_rankings": by_metric["function"]["ranked"][:limit],
            "na_count": {cohort: result["na_count"] for cohort, result in by_metric.items()},
        },
        # `not_checked`: the checkers whose findings `rule_findings` lacks, so its length is not read as complete.
        "findings": {
            "findings": findings,
            "rule_findings": rule_rows,
            "not_checked": rule_listing.not_checked(checks) if checks else ["checks did not run"],
        },
        "findings_top": top_findings,
        "metrics_schema": metrics_schema,
        "report_markdown": render_markdown_report(
            manifest=manifest,
            findings=findings,
            by_metric=by_metric,
            folders=folders,
            profile=profile,
            focus_paths=focus_paths,
            deprioritize_paths=deprioritize_paths,
            capabilities=capabilities_section,
            rule_findings=rule_listing.report_section(rule_rows, checks),
        )
        + (f"\n{quadrants.render_markdown(quadrant_result)}" if quadrant_result else "")
        + (f"\n{_render_facts_section(facts_report, root_path, render_ran=signals is not None and signals.status == 'ok')}" if facts_report and typescript else "")
        + (f"\n{_render_state_section(tree._state, root_path)}" if tree._state and typescript else ""),
        "action_plan_markdown": action_plan_markdown,
        "agent_skill_markdown": render_agent_skill(),
    }
    if quadrant_result:
        payload["quadrants"] = quadrant_result
    if signals is not None and signals.result is not None:
        markdown = signals.result.markdown
        payload["dataflow_markdown"] = markdown if dataflow_full else cut_dataflow_markdown(markdown)
    if tree._state is not None:
        payload["implicit_state"] = tree._state.as_dict()
    if include_tree:
        payload["tree"] = _node_to_json(tree)
    if include_dependencies:
        payload["dependencies"] = build_dependencies(root_path)
    payload["manifest"] = enrich_manifest_with_artifacts(
        payload,
        output_format=output_format,
        include_tree=include_tree,
        include_dependencies=include_dependencies,
    )
    return payload


def write_report(
    root_path: Path,
    out_dir: Path,
    *,
    profile: str = "general",
    metric: str | None = None,
    limit: int = 50,
    output_format: OutputFormat = "both",
    refresh: bool = False,
    tree_depth: int = 3,
    tree_top: int = 6,
    include_tree: bool = False,
    include_dependencies: bool = False,
    focus_paths: Iterable[str] | None = None,
    deprioritize_paths: Iterable[str] | None = DEFAULT_DEPRIORITIZED_PATHS,
    agent_compact: bool = False,
    verbose: bool = True,
    activity_window: str | None = None,
    quadrant: str | None = None,
    quadrant_cohort: str | None = None,
    include_classes: Iterable[str] = ("code",),
    facts: bool = True,
    dataflow: bool = False,
    dataflow_full: bool = False,
) -> dict[str, Path]:
    payload = build_report_payload(
        root_path,
        profile=profile,
        metric=metric,
        limit=limit,
        refresh=refresh,
        tree_depth=tree_depth,
        tree_top=tree_top,
        include_tree=include_tree,
        include_dependencies=include_dependencies,
        focus_paths=focus_paths,
        deprioritize_paths=deprioritize_paths,
        agent_compact=agent_compact,
        verbose=verbose,
        output_format=output_format,
        activity_window=activity_window,
        quadrant=quadrant,
        quadrant_cohort=quadrant_cohort,
        include_classes=include_classes,
        facts=facts,
        dataflow=dataflow,
        dataflow_full=dataflow_full,
    )
    return write_artifacts(payload, out_dir, output_format=output_format)


def write_artifacts(payload: dict[str, Any], out_dir: Path, *, output_format: OutputFormat = "both") -> dict[str, Path]:
    """Write ``build_report_payload``'s artifacts to ``out_dir``; returns each artifact's path."""
    out_dir.mkdir(parents=True, exist_ok=True)

    written: dict[str, Path] = {}
    if output_format in ("json", "both"):
        written["manifest"] = _write_json(out_dir / "manifest.json", payload["manifest"])
        written["tree_summary"] = _write_json(out_dir / "tree.summary.json", payload["tree_summary"])
        written["hotspots"] = _write_json(out_dir / "hotspots.json", payload["hotspots"])
        written["findings"] = _write_json(out_dir / "findings.json", payload["findings"])
        written["findings_top"] = _write_json(out_dir / "findings.top.json", payload["findings_top"])
        written["metrics_schema"] = _write_json(out_dir / "metrics.schema.json", payload["metrics_schema"])
        if "quadrants" in payload:
            written["quadrants"] = _write_json(out_dir / "quadrants.json", payload["quadrants"])
        if "tree" in payload:
            written["tree"] = _write_json(out_dir / "tree.json", payload["tree"])
        if "dependencies" in payload:
            written["dependencies"] = _write_json(out_dir / "dependencies.json", payload["dependencies"])

    if output_format in ("markdown", "both"):
        written["report"] = _write_text(out_dir / "report.md", payload["report_markdown"])
        written["action_plan"] = _write_text(out_dir / "action-plan.md", payload["action_plan_markdown"])
        written["agent_skill"] = _write_text(out_dir / "agent-skill.md", payload["agent_skill_markdown"])
        if "dataflow_markdown" in payload:
            written["dataflow"] = _write_text(out_dir / "dataflow.md", payload["dataflow_markdown"])

    # The ratchet's state, always: `srcly check --ratchet` compares against it.
    from app.services import size_budget

    written["size_budget"] = size_budget.write(Path(payload["manifest"]["root_path"]), out_dir)
    return written


Cohort = Literal["file", "function"]


def cohort_nodes(root: Node, cohort: Cohort) -> list[Node]:
    """Files, or executable functions (no classes, JSX containers or bodies). Never both."""
    if cohort == "file":
        return [node for node in iter_nodes(root) if node.type == "file"]
    return [node for node in iter_nodes(root) if node.type == "function" and node.kind == "function"]


def witness_of(node: Node, metric: str) -> dict[str, Any] | None:
    """The function or component behind a file's or folder's max, for witnessed metrics."""
    if node.type not in ("file", "folder") or not metric_catalog.get(metric).witness:
        return None
    witness = node.metrics.complexity_witness if metric == "complexity" else (node.metrics.witnesses or {}).get(metric)
    return witness.model_dump() if witness else None


def rank_by_metric(
    root: Node,
    metric: str,
    *,
    cohort: Cohort = "file",
    root_path: Path | None = None,
) -> dict[str, Any]:
    """Rank one cohort by one metric: the explorer's Hot Spots list and the report share this.

    Worst first (descending for higher-worse metrics, ascending for
    lower-worse), then by path and start line, so ties are stable. A measured
    0 is ranked; N/A (``None``) nodes are only counted in ``na_count``. The
    client mirror is ``client/src/utils/hotSpotRanking.ts:rankHotSpots``, and
    ``tests/test_ranking_parity.py`` keeps the two in step.
    """
    spec = metric_catalog.get(metric)
    if not spec.rankable:
        raise ValueError(f"{metric} is neutral detail and can't rank")
    measured: list[tuple[float, Node]] = []
    na_count = 0
    for node in cohort_nodes(root, cohort):
        raw = getattr(node.metrics, metric, None)
        if raw is None or not math.isfinite(float(raw)):
            na_count += 1
            continue
        measured.append((float(raw), node))
    sign = -1 if spec.direction == "higher-worse" else 1
    measured.sort(key=lambda item: (sign * item[0], scopes.bare(item[1].path), item[1].start_line))
    top = max((value for value, _ in measured), default=0.0)

    base = root_path.resolve() if root_path is not None else None
    ranked = []
    for index, (value, node) in enumerate(measured, start=1):
        share = value / top if top > 0 else 0.0
        ranked.append(
            {
                "rank": index,
                "path": scopes.rel(node.path, base) if base is not None else node.path,
                "name": node.name,
                "node_type": node.type,
                "start_line": node.start_line,
                "end_line": node.end_line,
                "value": _compact_number(value),
                "unit": spec.unit_for(value),
                "score": round(share if spec.direction == "higher-worse" else 1 - share, 4),
                "witness": witness_of(node, metric),
            }
        )
    return {"metric": metric, "label": spec.label, "cohort": cohort, "ranked": ranked, "na_count": na_count}


def rank_nodes(
    root: Node,
    *,
    profile: str = "general",
    cohort: Cohort = "file",
    root_path: Path | None = None,
    focus_paths: Iterable[str] | None = None,
    deprioritize_paths: Iterable[str] | None = DEFAULT_DEPRIORITIZED_PATHS,
    classes: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Rank one cohort by the profile's weighted, max-normalized metrics.

    A measured 0 counts toward the denominator: it is evidence the node is
    fine on that metric. Only N/A (``None``) metrics drop out, so raising any
    one input with the peers fixed never lowers a node's score.

    With ``classes``, the maxima come from files of those classes only, so a
    2,000-line snapshot never shrinks every code file's score. Other files are
    still scored against the same maxima (capped at 1) and keep their class.
    """
    weights = PROFILE_WEIGHTS.get(profile, PROFILE_WEIGHTS["general"])
    nodes = cohort_nodes(root, cohort)
    base = root_path.resolve() if root_path is not None else None
    if classes is not None and base is not None:
        keep = set(classes)
        peers = [n for n in nodes if classify(scopes.rel(n.path, base), base)[0] in keep]
    else:
        peers = nodes
    maxima = _metric_maxima(peers, weights.keys())
    focus_prefixes = tuple(_normalize_path_filter(path) for path in (focus_paths or ()) if path)
    deprioritize_prefixes = tuple(_normalize_path_filter(path) for path in (deprioritize_paths or ()) if path)
    ranked: list[dict[str, Any]] = []

    for node in nodes:
        drivers: list[dict[str, Any]] = []
        weighted_sum = 0.0
        weight_sum = 0.0
        for metric, weight in weights.items():
            raw = getattr(node.metrics, metric, None)
            if raw is None:
                continue
            value = float(raw)
            max_value = maxima.get(metric, 0.0)
            normalized = min(1.0, value / max_value) if max_value > 0 else 0.0
            weighted_sum += normalized * weight
            weight_sum += weight
            if value > 0:
                drivers.append(
                    {
                        "metric": metric,
                        "value": _compact_number(value),
                        "normalized": round(normalized, 4),
                        "weight": weight,
                    }
                )

        if weight_sum == 0:
            continue

        score = weighted_sum / weight_sum
        display_path = scopes.rel(node.path, base) if base is not None else node.path
        path_priority = _path_priority(display_path, focus_prefixes=focus_prefixes, deprioritize_prefixes=deprioritize_prefixes)
        adjusted_score = max(0.0, min(1.0, score * path_priority["multiplier"]))
        witness = node.metrics.complexity_witness
        file_class, class_reason = classify(display_path, base)
        ranked.append(
            {
                "path": display_path,
                "name": node.name,
                "node_type": node.type,
                "cohort": cohort,
                "file_class": file_class,
                "class_reason": class_reason,
                "start_line": node.start_line,
                "end_line": node.end_line,
                "score": round(adjusted_score, 4),
                "raw_score": round(score, 4),
                "path_priority": path_priority["label"],
                "drivers": sorted(drivers, key=lambda d: d["normalized"] * d["weight"], reverse=True)[:5],
                "metrics": _metrics_subset(node.metrics, weights.keys()),
                "complexity_witness": witness.model_dump() if witness else None,
                "witnesses": {k: w.model_dump() for k, w in (node.metrics.witnesses or {}).items() if k in weights},
                "reason": _reason_for_node(node),
            }
        )

    ranked.sort(key=lambda item: (-item["score"], scopes.bare(item["path"]), item["start_line"]))
    for index, item in enumerate(ranked, start=1):
        item["rank"] = index
    return ranked


def build_findings(
    ranked: list[dict[str, Any]], *, limit: int = 50, classes: Iterable[str] = ("code",), root_path: Path | None = None
) -> list[dict[str, Any]]:
    """The triage queue: ranked items of the given file classes (``code`` by default).

    With ``root_path``, byte-identical files are one finding: the best-ranked path keeps the row and
    names the others in ``copies``, so a copied file never takes two slots. The copies are found
    before the limit applies, so a short list names them too.
    """
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    classes = set(classes)
    eligible = [item for item in ranked if item.get("file_class", "code") in classes]
    original = _originals(eligible, root_path) if root_path is not None else {}
    kept: dict[str, dict[str, Any]] = {}

    for item in eligible:
        if item["path"] in original:
            continue
        if len(findings) >= limit:
            break
        metrics = item.get("metrics", {})
        category = _category_for_metrics(metrics)
        key = (item["path"], category)
        if key in seen:
            continue
        seen.add(key)
        priority = _priority_for_score(float(item["score"]))
        title = _title_for_category(category, item)

        findings.append(
            {
                "id": f"srcly-{len(findings) + 1:03d}",
                "priority": priority,
                "category": category,
                "path": item["path"],
                "file_class": item.get("file_class", "code"),
                "node_type": item["node_type"],
                "start_line": item["start_line"],
                "end_line": item["end_line"],
                "score": item["score"],
                "raw_score": item.get("raw_score", item["score"]),
                "path_priority": item.get("path_priority", "neutral"),
                "title": title,
                "reason": item["reason"],
                "evidence": metrics,
                "complexity_witness": item.get("complexity_witness"),
                "witnesses": item.get("witnesses") or {},
                "suggested_action": _suggested_action(category, item),
                "agent_prompt": _agent_prompt(category),
                "copies": [],
            }
        )
        kept.setdefault(item["path"], findings[-1])

    for copy, first in original.items():
        if first in kept:
            kept[first]["copies"].append(copy)
    for finding in findings:
        if copies := finding["copies"]:
            shown = ", ".join(f"`{c}`" for c in copies[:3]) + (f" and {len(copies) - 3} more" if len(copies) > 3 else "")
            finding["reason"] += f"; {len(copies) + 1} byte-identical copies (also {shown})"
            finding["suggested_action"] = f"Keep one copy and import it from the other paths ({shown}), then: " + finding["suggested_action"]
    return findings


def _originals(items: list[dict[str, Any]], root_path: Path) -> dict[str, str]:
    """Copy path → the best-ranked path with the same bytes, for file items in rank order.

    A file is read only when another file has its size, in fixed-size chunks; empty files are
    all the same bytes, so they are not read at all.
    """
    by_size: dict[int, list[str]] = {}
    seen: set[str] = set()
    for item in items:
        path = item["path"]
        if item.get("node_type", "file") != "file" or path in seen:
            continue
        seen.add(path)
        try:
            by_size.setdefault((root_path / path).stat().st_size, []).append(path)
        except OSError:
            continue
    out: dict[str, str] = {}
    for size, paths in by_size.items():
        if len(paths) < 2:
            continue
        first: dict[bytes, str] = {}
        for path in paths:
            try:
                digest = _digest(root_path / path) if size else b""
            except OSError:
                continue
            if digest in first:
                out[path] = first[digest]
            else:
                first[digest] = path
    return out


def _digest(path: Path, chunk: int = 1 << 20) -> bytes:
    """The file's sha256, read 1 MiB at a time."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.digest()


def summarize_tree(
    root: Node,
    ranked: list[dict[str, Any]],
    *,
    root_path: Path,
    max_depth: int = 4,
    top_children: int = 12,
    classes: Iterable[str] = ("code",),
) -> dict[str, Any]:
    """Folders and files ranked by score (a folder scores as its worst file), then functions and classes.

    ``ranked`` items carry root-relative paths. Only files of the ranked ``classes`` score;
    the rest (docs, fixtures...) stay listed at 0, so they never lead a folder.
    """
    classes = set(classes)
    score_by_path = {item["path"]: item["score"] for item in ranked if item.get("file_class", "code") in classes}
    base = root_path.resolve()

    def convert(node: Node, depth: int) -> dict[str, Any]:
        metrics = node.metrics or Metrics()
        path = scopes.rel(node.path, base)
        if node.type == "folder":
            children = [convert(child, depth + 1) for child in node.children if child.type in ("folder", "file")]
        else:
            children = [convert(child, depth + 1) for child in scopes.symbols_below(node)]
        own = score_by_path.get(path, 0.0)
        score = max([own] + [c["hotspot_score"] for c in children]) if node.type == "folder" else own
        summary = {
            "name": node.name,
            "path": path,
            "type": node.type,
            "start_line": node.start_line,
            "end_line": node.end_line,
            "loc": metrics.loc,
            "complexity": metrics.complexity,
            "function_count": metrics.function_count,
            "file_count": metrics.file_count,
            "hotspot_score": score,
            "top_metrics": _top_nonzero_metrics(metrics),
            "children": [],
        }
        if depth < max_depth:
            children.sort(key=lambda c: (-c["hotspot_score"], -(c["complexity"] or 0), -(c["loc"] or 0), c["path"]))
            summary["children"] = children[:top_children]
        return summary

    return convert(root, 0)


def render_markdown_report(
    *,
    manifest: dict[str, Any],
    findings: list[dict[str, Any]],
    by_metric: dict[str, dict[str, Any]],
    folders: dict[str, Any],
    profile: str,
    focus_paths: Iterable[str] | None = None,
    deprioritize_paths: Iterable[str] | None = DEFAULT_DEPRIORITIZED_PATHS,
    capabilities: str = "",
    rule_findings: str = "",
) -> str:
    high_count = sum(1 for finding in findings if finding["priority"] == "high")
    medium_count = sum(1 for finding in findings if finding["priority"] == "medium")
    files, functions = by_metric["file"], by_metric["function"]
    copies = sum(len(finding["copies"]) for finding in findings)
    metric, label = files["metric"], files["label"]
    lines = [
        "# Srcly Code Quality Report",
        "",
        "## Summary",
        "",
        f"- Root: `{manifest['root_path']}`",
        *([f"- Not scanned: {ignored_note(IgnoredRoot(**manifest['ignored']))}"] if manifest.get("ignored") else []),
        f"- Ranked by: `{metric}` ({label}). Pick another with `--metric`.",
        f"- Findings profile: `{profile}`",
        _activity_line(manifest.get("activity")),
        _checks_line(manifest.get("checks")),
        f"- Findings: {len(findings) + copies} of {folders['code_files']} ranked files listed"
        + (f" ({copies} as a copy of another)" if copies else "")
        + f", {high_count} high, {medium_count} medium. These are files ranked by metrics. Rule findings lists the lint "
        "and rule findings, one row each; a file's `finding_count` also counts a row that names it as a related place.",
        f"- Focus paths: `{', '.join(focus_paths or []) or 'none'}`",
        f"- Deprioritized paths: `{', '.join(deprioritize_paths or []) or 'none'}`",
        "",
        "Read first: `report.md`, then `findings.top.json`. Paths are relative to the root.",
        "",
    ]
    for result, noun in ((files, "Files"), (functions, "Functions")):
        lines.extend(
            [
                f"## Top {noun} by {label}",
                "",
                f"{noun} ranked by `{metric}` alone, worst first: the same list as the explorer's Hot Spots."
                + (f" {result['na_count']} {noun.lower()} are N/A for it and not ranked." if result["na_count"] else ""),
                "",
                f"| Rank | {noun[:-1]} | {label} | Where |",
                "| --- | --- | --- | --- |",
            ]
        )
        for item in result["ranked"][:10]:
            where = item["witness"]
            location = _format_location({**item, "path": item["path"].split("::")[0]})
            named = f"in `{where['name']}` (line {where['start_line']})" if where else f"`{location}`"
            subject = item["path"] if noun == "Files" else item["name"]
            lines.append(f"| {item['rank']} | `{subject}` | {item['value']} {item['unit']} | {named} |")
        if not result["ranked"]:
            lines.append(f"| – | No {noun.lower()} measure `{metric}` | | |")
        lines.append("")

    lines.extend(
        [
            "## Findings",
            "",
            f"The `{profile}` profile's weighted mix of risk metrics, one triage queue over "
            f"{', '.join(folders['classes'])} files. Start at the named function, then its tests.",
            "",
            "| Rank | Priority | File | Why | Start at |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for finding in findings[:10]:
        start = f"`{scopes.start_at(finding)}`"
        lowered = " (deprioritized path)" if finding.get("path_priority") == "deprioritized" else ""
        lines.append(
            f"| {finding['id']} | {finding['priority']} | `{finding['path']}` | {finding['reason']}{lowered} | {start} |"
        )
    lines.extend(["", *scopes.left_out_lines(folders["left_out"])])
    if rule_findings:
        lines.extend(["", rule_findings.rstrip("\n")])
    if capabilities:
        lines.extend(["", capabilities.rstrip("\n")])

    lines.extend(
        [
            "",
            "## Folders",
            "",
            "Each folder ranks by its worst file. Drill in with `srcly explain --at <folder>`, then a file, then `file::function`.",
            "",
            f"| Folder | Files | LOC | {scopes.QUEUE_LABEL} | Worst file |",
            "| --- | ---: | ---: | ---: | --- |",
            *(
                f"| `{'(root files)' if f['path'] == '.' else f['path'] + '/'}` | {f['code_files']} | {f['loc']} | {f['queue']} "
                f"| {f['worst']['score']} `{f['worst']['path']}` |"
                for f in folders["folders"]
            ),
            *([f"| +{folders['folders_omitted']} more | | | | |"] if folders["folders_omitted"] else []),
            "",
            "## Agent Notes",
            "",
            "- Treat findings as triage signals, not confirmed bugs.",
            "- Inspect the referenced source and tests before editing.",
            "- Prefer small, behavior-preserving changes unless the requested task calls for a larger refactor.",
        ]
    )

    return "\n".join(lines) + "\n"


def _under(report: Any, root_path: Path) -> Callable[[str], str]:
    """An engine path (relative to the engine root) as a path relative to the report's root."""
    prefix = scopes.rel(report.root, root_path.resolve())
    return lambda f: f if prefix in (".", "") else f"{prefix}/{f}"


def _render_state_section(report: Any, root_path: Path) -> str:
    from app.services.dataflow import state as dataflow_state

    return dataflow_state.render_section(report, _under(report, root_path))


def _render_facts_section(report: Any, root_path: Path, *, render_ran: bool) -> str:
    from app.services.dataflow import facts as dataflow_facts

    return dataflow_facts.render_section(report, _under(report, root_path), render_ran=render_ran)


DATAFLOW_ITEMS = 3
DATAFLOW_ROWS = 5
_NUMBERED = re.compile(r"\d")


def cut_dataflow_markdown(markdown: str, items: int = DATAFLOW_ITEMS, rows: int = DATAFLOW_ROWS) -> str:
    """
    ``dataflow.md`` cut to the engine's top of each list, with how many more.

    In each ``##`` view, the ``###`` sections whose title has a number (a work
    packet, a fork, a fan-out source) are ranked items: the first ``items``
    stay. In any list, a run of more than ``rows`` sibling bullets keeps the
    first ``rows``. Code blocks are kept whole. On explorEDA the full file was
    5,323 lines, 3,850 of them fan-out sinks; ``report --dataflow-full`` writes it all.
    """
    out: list[str] = []
    fenced = False
    seen = dropped = 0  # numbered ``###`` sections in this view; those left out
    skipping = False
    run: dict[int, int] = {}  # indent -> bullets in the current run at that indent
    hidden: Optional[int] = None  # the indent of the bullet being left out, with all below it

    def close_view() -> None:
        nonlocal seen, dropped
        if dropped:
            out.extend([f"_{dropped} more in this list: `srcly report --dataflow-full` writes every one._", ""])
        seen = dropped = 0

    def flush_runs(below: int = -1) -> None:
        for indent in sorted([i for i in run if i > below], reverse=True):
            if run[indent] > rows:
                out.append(" " * indent + f"- … {run[indent] - rows} more (`srcly report --dataflow-full` for every row)")
            del run[indent]

    for line in markdown.split("\n"):
        if line.startswith("```"):
            fenced = not fenced
        heading = not fenced and line.startswith("#")
        if heading:
            flush_runs()
            if line.startswith("## ") or line.startswith("# "):
                close_view()
                skipping = False
            elif line.startswith("### "):
                skipping = False
                if _NUMBERED.search(line):
                    seen += 1
                    if seen > items:
                        dropped += 1
                        skipping = True
        if skipping:
            continue
        bullet = None if fenced else re.match(r"( *)- ", line)
        if bullet:
            indent = len(bullet.group(1))
            if hidden is not None and indent > hidden:
                continue  # under a bullet left out
            hidden = None
            flush_runs(indent)
            run[indent] = run.get(indent, 0) + 1
            if run[indent] > rows:
                hidden = indent
                continue
        elif not fenced and line.strip() and not line.startswith(" "):
            flush_runs()
            hidden = None
        elif hidden is not None and line.startswith(" "):
            continue
        out.append(line)
    flush_runs()
    close_view()
    return "\n".join(out)


def _activity_line(info: dict[str, Any] | None) -> str:
    if not info:
        return "- Git activity: not collected"
    if info["status"] != "ok":
        return f"- Git activity: N/A ({info['reason']})"
    note = f"; {info['note']}" if info.get("note") else ""
    return f"- Git activity: {info['window_label']} at `{info['head']}`, {info['files_touched']} files touched{note}"


def _checks_line(info: dict[str, Any] | None) -> str:
    """Which lint/type checkers ran (``finding_count`` / ``error_count`` come from them)."""
    if not info:
        return "- Lint/type checks: not run"
    if info["status"] != "ok":
        return f"- Lint/type checks: N/A ({info.get('reason') or info['status']})"
    parts = []
    for tool in info["tools"]:
        if tool["status"] != "ok":
            parts.append(f"{tool['label']} N/A ({tool['reason']})")
        elif tool.get("files_checked") != 0:
            # By stakes, as every ranked list counts them: "15 at error severity" read as 15 bugs for style findings.
            levels = tool.get("levels") or {}
            by = ", ".join(f"{levels[s]:,} {s}" for s in stakes.LEVELS if levels.get(s))
            parts.append(f"{tool['label']}: {tool['finding_count']} findings" + (f" ({by})" if by else ""))
    return f"- Lint/type checks: {'; '.join(parts) or 'no checkable files'}"


def render_agent_skill() -> str:
    return """# Srcly Code Quality Skill

Use this skill when asked to review, prioritize, or improve a codebase using Srcly artifacts.

## Workflow

1. Run `uvx srcly report . --out .srcly --format both` from the repository root.
2. Read `.srcly/report.md`: findings rank code files and name the function to start at.
3. Drill in with `uvx srcly explain . --at <folder | file | file::symbol>`; it reuses the saved analysis.
4. For each selected finding, inspect the source file and nearby tests before proposing or making edits.
5. Use `uvx srcly scan . --out .srcly/tree.json` or `uvx srcly report . --include-tree` only when `explain` is not enough.
6. Add `--verbose` only when per-file scan progress is useful; every command is quiet by default.

## Interpretation Rules

- High complexity means "inspect control flow"; it does not automatically mean "refactor".
- High LOC means "look for separable responsibilities"; it does not automatically mean "split file".
- Component hooks, effects, JSX conditionals and inline handlers name the component carrying them; they suggest state and rendering logic worth extracting.
- `any` and TS ignores suggest type-safety debt.
- Comment noise flags narrated code, oversized docblocks and commented-out code; delete or trim, don't add more.
- Counts in `metrics.schema.json` with `direction: neutral` (TODOs, imports, exports) describe code; they are never risk on their own.

## Output Style

When reporting back, include:

- The top 3-5 targets.
- Why each target matters, with metric evidence.
- Recommended next action.
- Tests or verification needed before changes.
"""


def render_action_plan(
    *, findings: list[dict[str, Any]], profile: str, rule_rows: list[dict[str, Any]] = (), not_checked: list[str] = ()
) -> str:
    lines = [
        "# Srcly Action Plan",
        "",
        f"Profile: `{profile}`",
        "",
        "## Suggested Work Queue",
        "",
    ]
    for index, finding in enumerate(findings[:5], start=1):
        location = _format_location(finding)
        evidence = _format_evidence(finding)
        lines.extend(
            [
                f"{index}. {finding['title']}",
                f"   Evidence: `{location}`; {evidence}; priority={finding['priority']}; path_priority={finding.get('path_priority', 'neutral')}.",
                f"   Safe first patch: {finding['suggested_action']}",
                "   Verify: inspect nearby tests first, then run the narrowest type-check or test command for the touched package.",
                "",
            ]
        )
    if not findings:
        lines.append("No findings were generated for this scan.")
        lines.append("")
    chosen = rule_listing.pick(list(rule_rows), ACTION_PLAN_RULE_FINDINGS)
    # The last entry is always the rule the report does not run; the ones before it are checkers that did not run.
    if not chosen["findings"] and len(not_checked) > 1:
        lines += ["## Rule Findings to Fix", "", f"None from the checkers that ran. report.md names {_gaps(len(not_checked) - 1)} in what was checked.", ""]
    if chosen["findings"]:
        lines += [
            "## Rule Findings to Fix",
            "",
            f"The first {chosen['shown']} of {len(rule_rows):,} lint and rule findings, as `srcly findings` ranks them "
            f"(at most {chosen['cap']} per rule; `srcly findings --rule <rule>` lists one rule)"
            + (f". report.md names {_gaps(len(not_checked) - 1)} in what was checked:" if len(not_checked) > 1 else ":"),
            "",
            *(f"- `{f['path']}:{f['line']}` {f['rule']} [{f['stakes']}, {f['confidence']}]: {f['message']}" for f in chosen["findings"]),
            "",
        ]
    return "\n".join(lines)


ACTION_PLAN_RULE_FINDINGS = 5


def _gaps(n: int) -> str:
    return f"{n} gap" if n == 1 else f"{n} gaps"


def render_tree_lines(summary_tree: dict[str, Any], *, indent: int = 0) -> list[str]:
    prefix = "  " * indent
    name = summary_tree.get("path") or summary_tree.get("name") or "<unknown>"
    metrics = (
        f"loc={summary_tree.get('loc', 0)} "
        f"complexity={_or_na(summary_tree.get('complexity'))} "
        f"files={summary_tree.get('file_count', 0)} "
        f"hotspot={summary_tree.get('hotspot_score', 0)}"
    )
    lines = [f"{prefix}{name}  {metrics}"]
    for child in summary_tree.get("children", []):
        lines.extend(render_tree_lines(child, indent=indent + 1))
    return lines


def build_manifest(*, root_path: Path, profile: str) -> dict[str, Any]:
    repo_root = analysis.find_repo_root(root_path)
    return {
        "srcly_version": _srcly_version(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root_path": str(root_path.resolve()),
        "repo_root_path": str(repo_root),
        "cache_used": False,
        "profiles": [profile],
        "artifact_version": ARTIFACT_VERSION,
    }


def enrich_manifest_with_artifacts(
    payload: dict[str, Any],
    *,
    output_format: OutputFormat,
    include_tree: bool,
    include_dependencies: bool,
) -> dict[str, Any]:
    manifest = dict(payload["manifest"])
    artifact_specs: list[tuple[str, str, Any, int, str]] = []
    if output_format in ("json", "both"):
        artifact_specs.extend(
            [
                ("manifest", "manifest.json", manifest, 1, "full"),
                ("tree_summary", "tree.summary.json", payload["tree_summary"], 4, "full"),
                ("findings_top", "findings.top.json", payload["findings_top"], 2, "full"),
                ("findings", "findings.json", payload["findings"], 5, "top_n"),
                ("hotspots", "hotspots.json", payload["hotspots"], 6, "top_n"),
                ("metrics_schema", "metrics.schema.json", payload["metrics_schema"], 7, "reference"),
            ]
        )
        if include_tree:
            artifact_specs.append(("tree", "tree.json", payload["tree"], 9, "avoid_full_load"))
        if "quadrants" in payload:
            artifact_specs.append(("quadrants", "quadrants.json", payload["quadrants"], 6, "top_n"))
        if include_dependencies:
            artifact_specs.append(("dependencies", "dependencies.json", payload["dependencies"], 8, "top_n"))
    if output_format in ("markdown", "both"):
        artifact_specs.extend(
            [
                ("report", "report.md", payload["report_markdown"], 1, "full"),
                ("action_plan", "action-plan.md", payload["action_plan_markdown"], 3, "full"),
                ("agent_skill", "agent-skill.md", payload["agent_skill_markdown"], 10, "reference"),
            ]
        )
        if "dataflow_markdown" in payload:
            artifact_specs.append(("dataflow", "dataflow.md", payload["dataflow_markdown"], 4, "top_n"))
    manifest["artifacts"] = [
        {
            "name": name,
            "path": path,
            # The manifest holds this list, so its own size is not known here.
            **({} if name == "manifest" else {"bytes": len((content if isinstance(content, str) else _json_dumps(content)).encode("utf-8"))}),
            "read_order": read_order,
            "agent_load": agent_load,
        }
        for name, path, content, read_order, agent_load in sorted(artifact_specs, key=lambda item: (item[3], item[1]))
    ]
    return manifest


def build_metrics_schema() -> dict[str, Any]:
    return {"artifact_version": ARTIFACT_VERSION, **metric_catalog.catalog_payload()}


def build_dependencies(root_path: Path) -> dict[str, Any]:
    """Hierarchical dependency graph (same contract as /api/analysis/dependency-graph)."""
    try:
        from app.services.deps.graph import build_dependency_graph

        graph = build_dependency_graph(root_path)
        return graph.model_dump(mode="json", by_alias=True, exclude_none=True)
    except Exception as exc:
        return {
            "nodes": [],
            "edges": [],
            "error": f"Failed to build dependency graph: {exc}",
        }


def iter_nodes(root: Node) -> Iterable[Node]:
    yield root
    for child in root.children:
        yield from iter_nodes(child)


def _node_to_json(node: Node) -> dict[str, Any]:
    return node.model_dump(mode="json")


def _metric_maxima(nodes: list[Node], metrics: Iterable[str]) -> dict[str, float]:
    maxima: dict[str, float] = {}
    for metric in metrics:
        values = [getattr(node.metrics, metric, None) for node in nodes]
        maxima[metric] = max((float(v) for v in values if v is not None), default=0.0)
    return maxima


def _metrics_subset(metrics: Metrics, names: Iterable[str]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name in names:
        value = getattr(metrics, name, 0)
        if value:
            result[name] = _compact_number(float(value))
    return result


def _top_nonzero_metrics(metrics: Metrics, *, limit: int = 6) -> dict[str, Any]:
    values = []
    for spec in metric_catalog.METRICS:
        value = getattr(metrics, spec.id, 0)
        if value:
            values.append((spec.id, value))
    values.sort(key=lambda item: abs(float(item[1])), reverse=True)
    return {name: _compact_number(float(value)) for name, value in values[:limit]}


def _category_for_metrics(metrics: dict[str, Any]) -> str:
    if any(metrics.get(name) for name in ("component_hook_count", "component_effect_count", "component_jsx_conditional_count")):
        return "tsx"
    if metrics.get("ts_any_usage_count") or metrics.get("ts_ignore_count"):
        return "typing"
    if metrics.get("comment_noise"):
        return "comments"
    if metrics.get("md_data_url_count"):
        return "docs"
    if metrics.get("loc", 0) >= metrics.get("complexity", 0) * 20:
        return "size"
    return "complexity"


def _priority_for_score(score: float) -> str:
    if score >= 0.7:
        return "high"
    if score >= 0.4:
        return "medium"
    return "low"


def _title_for_category(category: str, item: dict[str, Any]) -> str:
    labels = {
        "tsx": "Component carrying too much state and rendering logic",
        "typing": "Type-safety debt signal",
        "comments": "Comment noise",
        "docs": "Documentation artifact risk",
        "size": "Large node worth responsibility review",
        "complexity": "Complexity hotspot",
    }
    return labels.get(category, "Code quality hotspot") + f" in {item['name']}"


def _suggested_action(category: str, item: dict[str, Any] | None = None) -> str:
    path = str((item or {}).get("path", ""))
    is_tsx = path.endswith(".tsx") or "::" in path and ".tsx" in path
    actions = {
        "tsx": (
            "Look first for render-only child components, modal/dialog subtrees, action hooks, and derived selectors to extract; "
            "verify with type-check and targeted UI coverage."
            if is_tsx
            else "Inspect rendering branches, state ownership, and extraction points; add focused UI tests before changing behavior."
        ),
        "typing": "Review whether `any` or ignore directives can be replaced with precise types.",
        "comments": "Delete commented-out code, cut docblocks that restate the code, and keep comments that explain why.",
        "docs": "Check whether large embedded data URLs should move to external assets.",
        "size": "Look for separable responsibilities and tests that protect behavior.",
        "complexity": "Trace the control flow and identify behavior-preserving simplification points.",
    }
    return actions.get(category, "Inspect the code and nearby tests before making a small targeted change.")


def _agent_prompt(category: str) -> str:
    return (
        f"Investigate this {category} finding. Use the metrics as triage evidence, "
        "then inspect the source and tests directly. Recommend or make the smallest behavior-preserving improvement."
    )


def _reason_for_node(node: Node) -> str:
    metrics = node.metrics or Metrics()
    parts = []
    if metrics.complexity:
        parts.append(f"complexity {metrics.complexity:g}")
    if metrics.loc:
        parts.append(f"{metrics.loc} LOC")
    if metrics.max_nesting_depth:
        parts.append(f"nesting depth {metrics.max_nesting_depth}")
    if metrics.comment_noise:
        parts.append(f"{metrics.comment_noise} comment noise flags")
    return "High " + ", ".join(parts) if parts else "Metric hotspot"


def _or_na(value: Any) -> Any:
    return "n/a" if value is None else value


def _format_evidence(finding: dict[str, Any]) -> str:
    """``key=value`` pairs; complexity names the function that sets it."""
    witness = finding.get("complexity_witness")
    parts = []
    for key, value in finding["evidence"].items():
        if not value:
            continue
        named = witness if key == "complexity" else (finding.get("witnesses") or {}).get(key)
        if named:
            parts.append(f"{key}={value} in `{named['name']}` (line {named['start_line']})")
        else:
            parts.append(f"{key}={value}")
    return ", ".join(parts) or "metric signal"


def _format_location(finding: dict[str, Any]) -> str:
    if finding.get("start_line") and finding.get("end_line"):
        return f"{finding['path']}:{finding['start_line']}-{finding['end_line']}"
    return finding["path"]


def _normalize_path_filter(path: str) -> str:
    normalized = path.strip().replace("\\", "/").strip("/")
    return f"{normalized}/" if normalized and not Path(normalized).suffix else normalized


def _path_priority(
    display_path: str,
    *,
    focus_prefixes: tuple[str, ...],
    deprioritize_prefixes: tuple[str, ...],
) -> dict[str, Any]:
    normalized = display_path.replace("\\", "/").lstrip("/")
    if focus_prefixes and any(normalized == prefix.rstrip("/") or normalized.startswith(prefix) for prefix in focus_prefixes):
        return {"label": "focused", "multiplier": 1.25}
    if any(normalized == prefix.rstrip("/") or normalized.startswith(prefix) for prefix in deprioritize_prefixes):
        return {"label": "deprioritized", "multiplier": 0.55}
    return {"label": "neutral", "multiplier": 1.0}


def _node_identity(path: str, start_line: int, end_line: int, node_type: str) -> str:
    return f"{path}|{node_type}|{start_line}|{end_line}"


def _compact_number(value: float) -> int | float:
    if math.isfinite(value) and value.is_integer():
        return int(value)
    return round(value, 4)


def _srcly_version() -> str:
    try:
        from importlib.metadata import version

        return version("srcly")
    except Exception:
        return "unknown"


def _write_json(path: Path, payload: Any) -> Path:
    path.write_text(_json_dumps(payload), encoding="utf-8")
    return path


def _write_text(path: Path, payload: str) -> Path:
    path.write_text(payload, encoding="utf-8")
    return path


def _json_dumps(payload: Any) -> str:
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"
