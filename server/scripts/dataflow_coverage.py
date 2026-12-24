"""
Data-flow coverage through the server, at product scope (TASK-0191, product-scope proof step 2).

Scans <root> as the app does (``scan_jobs``), waits for the data-flow check the
scan starts, then counts over every .ts/.tsx/.mts/.cts file of the served tree,
per data-flow metric: files with a value, files with a non-zero value, and N/A
files by reason. Exit 1 when a TS file has neither a value nor a reason.

    cd server && uv run python scripts/dataflow_coverage.py <root> [--timeout 600]

It starts Node (the engine) for the check and closes it after. Set
SRCLY_CACHE_DIR to keep its scan and saved results out of the user cache.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SRCLY_DATAFLOW_AUTO", "1")

from app.services import dataflow_checks, page_tree, scan_jobs  # noqa: E402
from app.services.analysis_types import FACTS_METRICS, RENDER_METRICS, STATE_METRICS  # noqa: E402
from app.services.dataflow import engine as dataflow_engine  # noqa: E402
from app.services.dataflow.saved import TS_SUFFIXES  # noqa: E402
from app.services.metric_catalog import METRICS as CATALOG  # noqa: E402

METRICS = [m.id for m in CATALOG if m.id in FACTS_METRICS | STATE_METRICS | RENDER_METRICS]


def wait_for_check(root: Path, timeout: float) -> dict | None:
    """The check the scan started (it starts just after the job is done), once it ends; None when it started none."""
    appear = time.time() + 10
    while (check := dataflow_checks.latest(root)) is None:
        if time.time() > appear:
            return None  # the results for these files were already saved, or the root is not TypeScript
        time.sleep(0.1)
    end = time.time() + timeout
    while check.status == "running" and time.time() < end:
        time.sleep(0.2)
    return check.snapshot()


def ts_files(node: dict):
    if node.get("type") == "file" and node["path"].endswith(TS_SUFFIXES):
        yield node
    for child in node.get("children") or []:
        if child.get("type") in ("file", "folder"):
            yield from ts_files(child)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root")
    parser.add_argument("--timeout", type=float, default=600.0)
    args = parser.parse_args()
    root = Path(args.root).expanduser().resolve()

    started = time.time()
    job = scan_jobs.manager.start(root)
    if not job.wait(args.timeout) or job.phase != "complete":
        print(f"scan did not complete: {job.snapshot()['phase']} {job.error or ''}", file=sys.stderr)
        return 2
    scanned = time.time() - started
    check = wait_for_check(root, args.timeout)
    checked = time.time() - started - scanned
    tree = page_tree.expand_tree(json.loads(job.result_json_overlaid(None)))
    dataflow_engine.registry.close_all()

    files = list(ts_files(tree))
    print(f"# Data-flow coverage: {root}")
    print()
    print(f"{len(files)} TS files in the tree. Scan {scanned:.1f} s ({'cached' if job.cached else 'fresh'}); "
          f"check {json.dumps(check)} after {checked:.1f} s more.")
    print()
    print("| Metric | Check | Files with a value | Non-zero | N/A by reason |")
    print("| --- | --- | ---: | ---: | --- |")
    missing: list[str] = []
    for metric in METRICS:
        valued = nonzero = 0
        reasons: Counter[str] = Counter()
        for node in files:
            m = node.get("metrics") or {}
            value = m.get(metric)
            if value is not None:
                valued += 1
                nonzero += value != 0
                continue
            reason = (m.get("na_reasons") or {}).get(metric)
            if reason:
                reasons[reason] += 1
            else:
                missing.append(f"{metric}: {node['path']}")
        check_kind = "render" if metric in RENDER_METRICS else "facts"
        na = "; ".join(f"{n} \"{r}\"" for r, n in reasons.most_common()) or "–"
        print(f"| `{metric}` | {check_kind} | {valued} | {nonzero} | {na} |")
    if missing:
        print()
        print(f"{len(missing)} file-metric pairs with neither a value nor a reason:")
        for line in missing[:50]:
            print(f"- {line}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
