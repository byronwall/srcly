"""Implicit-state checks: the tree overlay (never 0 for a file not read), code-viewer marks and the report section."""

from __future__ import annotations

import os

from app.services.dataflow import state
from app.services.dataflow.models import StateSignalsResult

ROOT = "/repo"
fn = lambda name, line, **extra: {"name": name, "line": line, **extra}  # noqa: E731


def _report() -> state.StateReport:
    result = StateSignalsResult.model_validate(
        {
            "outcome": "ok",
            "generation": 1,
            "programHash": "h",
            "tsconfig": "tsconfig.json",
            "typescript": "5.9.3",
            "nullProof": True,
            "reason": None,
            "files": ["src/store.ts", "src/App.tsx", "src/util.ts"],
            "clusters": [
                {
                    "file": "src/store.ts",
                    "slots": ["loading", "scan", "stage"],
                    "writers": [
                        {**fn("start", 10), "slots": ["loading", "scan", "stage"], "lines": [11, 12, 13]},
                        {**fn("onCancel", 40, file="src/App.tsx"), "slots": ["loading", "stage"], "lines": [41, 42]},
                    ],
                    "resets": [],
                    "score": 6,
                    "guards": [{"file": "src/App.tsx", "line": 50, "slots": ["scan", "stage"]}],
                }
            ],
            "tokens": [
                {
                    "file": "src/store.ts",
                    "token": "request",
                    "bumpers": [fn("start", 10)],
                    "guardUsers": [fn("refetch", 20)],
                    "findings": [
                        {"slot": "busy", "writer": fn("refetch", 20), "lines": [25], "stuck": True, "missing": [fn("start", 10)]},
                        {"slot": "error", "writer": fn("refetch", 20), "lines": [26], "stuck": False, "missing": [fn("dispose", 30)]},
                    ],
                }
            ],
            "statuses": [
                {
                    "file": "src/store.ts",
                    "cell": "status",
                    "values": [
                        {"value": "saving", "writers": [fn("save", 60)], "lines": [61]},
                        {"value": "offline", "writers": [fn("listen", 70, file="src/App.tsx")], "lines": []},
                    ],
                    "writers": 2,
                }
            ],
            "lateAnswers": [
                {"file": "src/App.tsx", "slot": "rows", "writer": fn("load", 80), "lines": [84], "runs": [fn("createEffect", 90)], "checked": True}
            ],
            "counts": {"files": 3, "clusters": 1, "tokens": 1, "stuck": 1, "stale": 1, "statuses": 1, "lateAnswers": 1},
        }
    )
    return state.StateReport(ROOT, "ok", result=result)


def _tree() -> dict:
    file = lambda name: {"name": name, "type": "file", "path": f"{ROOT}/src/{name}", "metrics": {}}  # noqa: E731
    files = [file("store.ts"), file("App.tsx"), file("util.ts"), file("spec.test.ts"), file("x.py")]
    return {"name": "repo", "type": "folder", "path": ROOT, "metrics": {}, "children": [{"name": "src", "type": "folder", "path": f"{ROOT}/src", "metrics": {}, "children": files}]}


def test_overlay_counts_hits_where_they_live_and_unread_ts_is_na():
    tree = state.apply_to_tree(_tree(), _report())
    store, app, util, spec, py = tree["children"][0]["children"]
    assert store["metrics"][state.METRIC] == 3  # the cluster, the stuck flag and the status cell; the stale value is detail
    assert (app["metrics"][state.METRIC], util["metrics"][state.METRIC]) == (1, 0)  # the late answer
    assert spec["metrics"][state.METRIC] is None
    assert "Not read" in spec["metrics"]["na_reasons"][state.METRIC]
    assert state.METRIC not in py["metrics"]
    assert tree["children"][0]["metrics"][state.METRIC] == 4


def test_no_engine_is_na_with_the_reason_never_zero():
    tree = state.apply_to_tree(_tree(), state.StateReport(ROOT, "na", "Node.js was not found"))
    store = tree["children"][0]["children"][0]
    assert store["metrics"][state.METRIC] is None
    assert store["metrics"]["na_reasons"][state.METRIC] == "Node.js was not found"
    assert "Not analyzed: Node.js was not found" in state.render_section(state.StateReport(ROOT, "na", "Node.js was not found"))


def test_marks_follow_writers_and_guards_into_the_view():
    report = _report()
    app = state.markers_for(f"{ROOT}/src/App.tsx", report)[state.METRIC]
    assert [m["line"] for m in app] == [41, 42, 50, 70, 84]  # a status value set from the view marks its writer there
    assert "src/store.ts's state" in app[0]["note"] and "should own this guard" in app[2]["note"]
    store = [m["line"] for m in state.markers_for(f"{ROOT}/src/store.ts", report)[state.METRIC]]
    assert store == [11, 12, 13, 25, 61]


def test_saved_result_reads_back_only_for_its_own_root_and_files(tmp_path):
    report = _report()
    assert state.StateReport.from_dict(report.as_dict()).result == report.result
    # The scan's own result, saved with the files' fingerprint, then a nested folder's N/A run.
    root, nested = tmp_path, tmp_path / "src"
    nested.mkdir()
    report.root, report.fingerprint, report.started = str(root), "fp", 1.0
    state.saved.save(state.KIND, root, report.as_dict())
    state.saved.save(state.KIND, nested, state.StateReport(str(nested), "na", "no TypeScript", fingerprint="fp2", started=1.0).as_dict())
    assert state.snapshot(root, "fp").status == "ok"  # the nested N/A never stands in for the scan's result
    # #876: older source and never checked read differently.
    assert state.snapshot(root, "changed").reason == state.STALE
    assert state.snapshot(tmp_path / "other", "fp").reason == state.NOT_RUN


def test_viewer_marks_only_from_the_run_behind_the_tree(tmp_path):
    from app.routers.files import _state_markers

    (tmp_path / "src").mkdir()
    store = tmp_path / "src" / "store.ts"
    store.write_text("x\n")
    report = _report()
    report.root, report.fingerprint, report.started = str(tmp_path), "fp", store.stat().st_mtime + 1
    report.digests = state.saved.file_digests(report)
    state.saved.save(state.KIND, tmp_path, report.as_dict())
    shown = report.key()
    assert _state_markers(store, str(tmp_path), shown)[state.METRIC]
    assert _state_markers(store, str(tmp_path), None) == {}
    # 594: a refresh that finds the same things keeps the key, so the open tree keeps its marks.
    report.started += 1
    state.saved.save(state.KIND, tmp_path, report.as_dict())
    assert _state_markers(store, str(tmp_path), shown)[state.METRIC]
    # A refresh that finds something else is another result: the open tree's key no longer marks.
    changed = state.StateReport.from_dict(report.as_dict())
    changed.result.statuses = []
    state.saved.save(state.KIND, tmp_path, changed.as_dict())
    assert changed.key() != shown and _state_markers(store, str(tmp_path), shown) == {}
    state.saved.save(state.KIND, tmp_path, report.as_dict())
    # 595: a restore brings other bytes with an older mtime (`rsync -a`): no marks on lines that may have moved.
    store.write_text("y\nx\n")
    os.utime(store, (report.started - 10, report.started - 10))
    assert _state_markers(store, str(tmp_path), shown) == {}


def test_report_puts_stuck_flags_first_and_stale_values_as_detail():
    text = state.render_section(_report())
    assert text.index("### Late answers") < text.index("### Stuck busy flags") < text.index("### State clusters") < text.index("Low priority: 1 stale value")
    assert "| `src/store.ts:25` | busy | refetch | start |" in text
    assert "| `src/App.tsx:84` | rows | load (checks its other writes) | `createEffect` (line 90) |" in text
    assert "1 (1 outside: src/App.tsx)" in text
    assert "### Work packet" in text
