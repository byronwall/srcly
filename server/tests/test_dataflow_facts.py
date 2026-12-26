"""Data-flow file facts: a value or the exact reason for every TS file, marks that match the counts, and the saved run's freshness."""

from __future__ import annotations

import copy

from app.services import cache, inputs
from app.services.dataflow import facts
from app.services.dataflow.models import FileFactsResult

ROOT = "/repo"
METRICS = ("dataflow_impossible_defenses", "dataflow_repeated_forks", "dataflow_dropped_promises", "dataflow_outside_writes", "dataflow_io_sites")


def finding(rule: str, file: str, line: int) -> dict:
    return {"rule": rule, "file": file, "line": line, "column": 3, "endLine": line, "message": f"{rule} at {line}"}


def _result(null_proof: bool = True) -> FileFactsResult:
    return FileFactsResult.model_validate(
        {
            "outcome": "ok",
            "generation": 1,
            "programHash": "h",
            "tsconfig": "tsconfig.json",
            "typescript": "5.9.3",
            "nullProof": null_proof,
            "reason": None,
            "files": [{"file": "src/app.ts", "jsx": False, "units": 4}, {"file": "src/View.tsx", "jsx": True, "units": 2}],
            "findings": [
                finding("impossible-defense", "src/app.ts", 3),
                finding("impossible-defense", "src/app.ts", 9),
                finding("dropped-promise", "src/app.ts", 12),
                finding("io-site", "src/app.ts", 12),
                finding("outside-write", "src/app.ts", 20),
                finding("repeated-fork", "src/View.tsx", 5),
                finding("context-relay", "src/View.tsx", 8),
            ],
            "counts": {"files": 2, "guards": 9, "unproven": {}, "units": 6, "stops": 1},
        }
    )


def _tree() -> dict:
    file = lambda name: {"name": name, "type": "file", "path": f"{ROOT}/src/{name}", "metrics": {}}  # noqa: E731
    files = [file("app.ts"), file("View.tsx"), file("app.test.ts"), file("types.d.ts"), file("x.py")]
    return {"name": "repo", "type": "folder", "path": ROOT, "metrics": {}, "children": [{"name": "src", "type": "folder", "path": f"{ROOT}/src", "metrics": {}, "children": files}]}


def _shown(node: dict) -> dict:
    """metric → its value, or its N/A reason."""
    m = node["metrics"]
    return {k: m[k] if m[k] is not None else (m.get("na_reasons") or {}).get(k) for k in METRICS if k in m}


def test_every_ts_file_gets_a_value_or_the_exact_reason():
    tree = facts.apply_to_tree(_tree(), facts.FactsReport(ROOT, "ok", result=_result()))
    src = tree["children"][0]
    app, view, spec, decl, py = src["children"]
    assert _shown(app) == {
        "dataflow_impossible_defenses": 2,
        "dataflow_repeated_forks": "No JSX in this file: this metric reads components",
        "dataflow_dropped_promises": 1,
        "dataflow_outside_writes": 1,
        "dataflow_io_sites": 1,
    }
    # The relay finding marks under Prop Relay and counts nowhere.
    assert _shown(view) == {"dataflow_impossible_defenses": 0, "dataflow_repeated_forks": 1, "dataflow_dropped_promises": 0, "dataflow_outside_writes": 0, "dataflow_io_sites": 0}
    assert _shown(spec) == {k: "Not in the data-flow program (a test, or outside its tsconfig)" for k in METRICS}
    assert _shown(decl) == {k: "Declaration files hold no code to check" for k in METRICS}
    assert _shown(py) == {}
    assert _shown(src) == {"dataflow_impossible_defenses": 2, "dataflow_repeated_forks": 1, "dataflow_dropped_promises": 1, "dataflow_outside_writes": 1, "dataflow_io_sites": 1}

    loose = facts.apply_to_tree(_tree(), facts.FactsReport(ROOT, "ok", result=_result(null_proof=False)))
    app = loose["children"][0]["children"][0]
    assert _shown(app)["dataflow_impossible_defenses"] == "No null proof: strictNullChecks is off"
    assert _shown(app)["dataflow_dropped_promises"] == 1
    assert _shown(loose["children"][0])["dataflow_impossible_defenses"] is not None  # a folder with no value names why


def test_no_result_names_the_run_reason_or_that_the_check_is_running():
    failed = facts.FactsReport(ROOT, "na", "Node.js was not found")
    app = facts.apply_to_tree(_tree(), failed)["children"][0]["children"][0]
    assert _shown(app) == {k: "Node.js was not found" for k in METRICS}
    running = facts.apply_to_tree(_tree(), failed, running=True)
    assert _shown(running["children"][0]["children"][0]) == {k: "Calculating: the data-flow check is running" for k in METRICS}
    assert _shown(running["children"][0]) == {k: "Calculating: the data-flow check is running" for k in METRICS}


def test_marks_are_the_counted_findings():
    report = facts.FactsReport(ROOT, "ok", result=_result())
    for path, values in report.per_file().items():
        marks = facts.markers_for(path, report)
        for metric, value in values.items():
            assert len(marks.get(metric, [])) == (value or 0), (path, metric)
    view = facts.markers_for(f"{ROOT}/src/View.tsx", report)
    assert view["dataflow_relay_hops"] == [{"line": 8, "end_line": 8, "note": "dataflow context-relay: context-relay at 8"}]


def test_snapshot_never_checked_older_source_and_the_marks_run(tmp_path, monkeypatch):
    from app.routers.files import _facts_markers

    # The client's check offer reads these two prefixes.
    assert facts.snapshot(tmp_path, "fp").reason.startswith("Not checked yet")
    (tmp_path / "src").mkdir()
    app = tmp_path / "src" / "app.ts"
    app.write_text("x\n")
    # A workspace package, reached through a link, and the project's own declarations.
    types, own = tmp_path / "packages" / "dep" / "index.d.ts", tmp_path / "src" / "own.d.ts"
    types.parent.mkdir(parents=True)
    types.write_text("export declare const x: number;\n")
    own.write_text("type Id = number;\n")
    link = tmp_path / "node_modules" / "dep"
    link.parent.mkdir()
    link.symlink_to(types.parent)
    report = facts.FactsReport(str(tmp_path), "ok", result=_result(), fingerprint="fp", started=app.stat().st_mtime + 1)
    report.digests = facts.saved.file_digests(report)
    report.declarations = {str(p): inputs.stamp(p) for p in (types, own, link)}
    facts.saved.save(facts.KIND, tmp_path, report.as_dict())
    assert facts.snapshot(tmp_path, "fp").status == "ok"
    assert facts.snapshot(tmp_path, "newer").reason.startswith("Checked on older source")
    shown = report.key()
    assert len(_facts_markers(app, str(tmp_path), shown)["dataflow_impossible_defenses"]) == 2
    assert _facts_markers(app, str(tmp_path), None) == {}
    # An edit to the project's own types keeps the marks of the other files, as any edit to its source does.
    own.write_text("type Id = number | string;\n")
    assert len(_facts_markers(app, str(tmp_path), shown)["dataflow_impossible_defenses"]) == 2
    # A package's types changed since the scan, which is still open (#1217).
    types.write_text("export declare const x: number | null;\n")
    assert _facts_markers(app, str(tmp_path), shown) == {}
    report.declarations = {str(p): inputs.stamp(p) for p in (types, own, link)}
    facts.saved.save(facts.KIND, tmp_path, report.as_dict())
    assert _facts_markers(app, str(tmp_path), shown) != {}
    # A run that finds something else is another result: the open tree's key no longer marks.
    changed = copy.deepcopy(report)
    changed.result.findings = changed.result.findings[1:]
    facts.saved.save(facts.KIND, tmp_path, changed.as_dict())
    assert changed.key() != shown and _facts_markers(app, str(tmp_path), shown) == {}
    # An edit to srcly's own code in a checkout, with the same version: the result is run again.
    assert facts.snapshot(tmp_path, "fp").status == "ok"
    monkeypatch.setattr(cache, "code_stamp", lambda: "an edited checkout")
    assert facts.snapshot(tmp_path, "fp").status == "na"
    monkeypatch.undo()
    # A result saved before the stamp existed is not known to come from this code.
    facts.saved.save(facts.KIND, tmp_path, {k: v for k, v in changed.as_dict().items() if k != "code"})
    facts.saved._memo.clear()
    assert facts.snapshot(tmp_path, "fp").status == "na"
