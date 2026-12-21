"""Render-path metrics (tier 2): the tree overlay and the ``--dataflow`` report."""

from __future__ import annotations

from pathlib import Path

from app.services import reporting
from app.services.dataflow import facts, signals, state
from app.services.dataflow.models import FileFactsResult, FileSignalsResult

ROOT = "/repo"


def _metrics(**values: int) -> dict:
    base = {"relayHops": 0, "fanOut": 0, "representationChanges": 0, "pathDepth": 0}
    return {**base, **values}


def _result() -> FileSignalsResult:
    return FileSignalsResult.model_validate(
        {
            "outcome": "ok",
            "generation": 1,
            "programHash": "h",
            "tsconfig": "tsconfig.json",
            "typescript": "5.9.3",
            "nullProof": True,
            "reason": None,
            "files": [
                {"file": "src/a.tsx", "jsx": True, "metrics": _metrics(pathDepth=9, relayHops=1)},
                {"file": "src/e.tsx", "jsx": True, "metrics": _metrics(pathDepth=4, relayHops=3)},
                {"file": "src/b.ts", "jsx": False, "metrics": _metrics()},
            ],
            "markdown": "# Data flow\n",
        }
    )


def _tree() -> dict:
    file = lambda name: {"name": name, "type": "file", "path": f"{ROOT}/src/{name}", "metrics": {}}  # noqa: E731
    return {
        "name": "repo",
        "type": "folder",
        "path": ROOT,
        "metrics": {},
        "children": [
            {"name": "src", "type": "folder", "path": f"{ROOT}/src", "metrics": {}, "children": [file("a.tsx"), file("b.ts"), file("c.tsx"), file("d.py"), file("e.tsx"), file("f.d.ts")]}
        ],
    }


def test_overlay_paths_max_and_a_file_without_jsx_or_outside_the_program_is_na():
    tree = signals.apply_to_tree(_tree(), signals.Signals(ROOT, "ok", result=_result()))
    a, b, c, py, e, decl = tree["children"][0]["children"]
    assert (a["metrics"]["dataflow_path_depth"], a["metrics"]["dataflow_relay_hops"]) == (9, 1)
    # A declaration file: N/A with the same reason the facts metrics give (TASK-0191 break-it X8).
    assert decl["metrics"]["na_reasons"] == {m: facts.DECLARATION for m in signals.FIELDS}
    # No JSX: never 0, N/A with why, for each of the four.
    assert {m: b["metrics"][m] for m in signals.FIELDS} == {m: None for m in signals.FIELDS}
    assert b["metrics"]["na_reasons"] == {m: signals.NO_JSX for m in signals.FIELDS}
    assert c["metrics"]["dataflow_path_depth"] is None
    assert "Not in the data-flow program" in c["metrics"]["na_reasons"]["dataflow_path_depth"]
    assert "dataflow_path_depth" not in py["metrics"]
    assert "dataflow_impossible_defenses" not in a["metrics"]  # the facts' metric, not tier 2's
    folder = tree["children"][0]["metrics"]
    assert (folder["dataflow_path_depth"], folder["dataflow_relay_hops"]) == (9, 3)
    assert tree["dataflow"] == {"status": "ok", "reason": ""}


def test_overlay_names_why_the_engine_did_not_run():
    tree = signals.apply_to_tree(_tree(), signals.Signals(ROOT, "na", "Node.js was not found"))
    a = tree["children"][0]["children"][0]
    assert a["metrics"]["dataflow_path_depth"] is None
    assert a["metrics"]["na_reasons"]["dataflow_path_depth"] == "Node.js was not found"


def test_snapshot_names_never_checked_older_source_and_the_saved_failure(tmp_path):
    # #876: each N/A says which of the three it is, and only the current ok run gives counts.
    assert signals.snapshot(tmp_path, "fp").reason == signals.NOT_RUN
    signals.saved.save(signals.KIND, tmp_path, signals.Signals(str(tmp_path), "ok", result=_result(), fingerprint="fp", started=1.0).as_dict())
    assert signals.snapshot(tmp_path, "fp").status == "ok"
    assert signals.snapshot(tmp_path, "newer").reason == signals.STALE
    signals.saved.save(signals.KIND, tmp_path, signals.Signals(str(tmp_path), "na", "Node.js was not found", fingerprint="fp", started=1.0).as_dict())
    failed = signals.snapshot(tmp_path, "fp")
    assert (failed.status, failed.reason) == ("na", "Node.js was not found")


def test_report_dataflow_writes_dataflow_md(tmp_path: Path, monkeypatch):
    root = tmp_path / "app"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.tsx").write_text("export const A = () => <div>{1}</div>;\n")
    asked = []

    def fake_collect(path, **_kwargs):
        asked.append(path)
        return signals.Signals(str(path), "ok", result=_result())

    found = FileFactsResult.model_validate(
        {
            "outcome": "ok", "generation": 1, "programHash": "h", "tsconfig": "tsconfig.json", "typescript": "5.9.3", "nullProof": True, "reason": None,
            "files": [{"file": "src/a.tsx", "jsx": True, "units": 2}],
            "findings": [{"rule": "impossible-defense", "file": "src/a.tsx", "line": 3, "column": 5, "endLine": 3, "message": "`x ?? 1` is dead"}],
            "counts": {"files": 1, "guards": 1, "unproven": {}, "units": 2, "stops": 0},
        }
    )
    ran = []

    def fake_facts(path, **_kwargs):
        ran.append(path)
        return facts.FactsReport(str(path), "ok", result=found)

    monkeypatch.setattr(signals, "collect", fake_collect)
    monkeypatch.setattr(facts, "collect", fake_facts)
    monkeypatch.setattr(state, "collect", lambda path, **_kwargs: state.StateReport(str(path), "na", "no engine here"))
    written = reporting.write_report(root, tmp_path / "out", verbose=False, dataflow=True)
    assert written["dataflow"].read_text() == "# Data flow\n"
    report = written["report"].read_text()
    assert "## Data flow" in report and "| impossible-defense | `src/a.tsx:3` |" in report
    assert "Read `dataflow.md`" in report
    assert asked == [root.resolve()]

    # By default report runs the file facts, not the render-path report: counts and findings, no dataflow.md.
    plain = reporting.write_report(root, tmp_path / "plain", verbose=False)
    assert "dataflow" not in plain
    assert len(asked) == 1 and len(ran) == 2
    text = plain["report"].read_text()
    assert "| impossible-defense | `src/a.tsx:3` |" in text and "dataflow.md" not in text

    # --no-dataflow: the engine never runs, and the facts metrics are N/A "Not checked yet".
    payload = reporting.build_report_payload(root, verbose=False, facts=False, include_tree=True)
    assert len(ran) == 2 and "## Data flow" not in payload["report_markdown"]
    a = payload["tree"]["children"][0]["children"][0]
    assert a["metrics"]["dataflow_impossible_defenses"] is None
    assert a["metrics"]["na_reasons"]["dataflow_impossible_defenses"].startswith("Not checked yet")
    assert a["metrics"]["na_reasons"]["dataflow_implicit_state"].startswith("Not checked yet")
