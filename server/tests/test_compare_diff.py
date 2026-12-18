"""Pure compare diff: fixture trees and graphs, no git."""

from app.services.compare.diff import METRICS_BY_NAME, diff_sides, file_edges, verdict
from app.services.compare.git_refs import FileChange


def _file(path: str, **metrics) -> dict:
    return {"name": path.rsplit("/", 1)[-1], "type": "file", "path": path, "metrics": metrics, "children": []}


def _tree(*files: dict) -> dict:
    folders: dict[str, dict] = {}
    root = {"name": "root", "type": "folder", "path": "", "metrics": {}, "children": []}
    for f in files:
        folder = f["path"].rsplit("/", 1)[0] if "/" in f["path"] else ""
        parent = root
        if folder:
            parent = folders.setdefault(
                folder, {"name": folder, "type": "folder", "path": folder, "metrics": {}, "children": []}
            )
            if parent not in root["children"]:
                root["children"].append(parent)
        parent["children"].append(f)
    return root


def _graph(files: list[str], edges: list[tuple[str, str]], symbols: dict[str, str] | None = None) -> dict:
    nodes = [{"id": "", "kind": "folder", "name": "root", "parent": None}]
    nodes += [{"id": f, "kind": "file", "name": f, "parent": ""} for f in files]
    for sid, parent in (symbols or {}).items():
        nodes.append({"id": sid, "kind": "symbol", "name": sid, "parent": parent})
    return {"root": "", "nodes": nodes, "edges": [{"source": s, "target": t} for s, t in edges]}


def test_verdict_follows_metric_direction():
    assert verdict("lower", 3, 5) == "worse"
    assert verdict("lower", 5, 3) == "better"
    assert verdict("higher", 0.1, 0.2) == "better"
    assert verdict("neutral", 10, 20) == "neutral"
    assert verdict("lower", 4, 4) == "same"
    assert verdict("lower", None, 4) == "neutral"


def test_size_and_detail_metrics_are_neutral_and_comment_noise_is_worse_higher():
    assert METRICS_BY_NAME["loc"].direction == "neutral"
    assert METRICS_BY_NAME["todo_count"].direction == "neutral"
    assert METRICS_BY_NAME["ts_export_count"].direction == "neutral"
    assert METRICS_BY_NAME["complexity"].direction == "lower"
    assert METRICS_BY_NAME["comment_noise"].direction == "lower"
    assert METRICS_BY_NAME["component_hook_count"].aggregation == "max"
    assert "comment_density" not in METRICS_BY_NAME
    assert METRICS_BY_NAME["fan_out"].direction == "lower"
    assert "file_count" not in METRICS_BY_NAME


def test_file_edges_fold_symbols_into_their_file():
    graph = _graph(["a.ts", "b.ts"], [("a.ts", "b.ts#foo"), ("a.ts#x", "b.ts"), ("b.ts#foo", "b.ts")], {"b.ts#foo": "b.ts", "a.ts#x": "a.ts"})
    assert file_edges(graph) == {("a.ts", "b.ts")}


def test_diff_marks_added_removed_modified_and_renamed_files():
    base = _tree(
        _file("src/keep.py", loc=10, complexity=8),
        _file("src/gone.py", loc=5, complexity=2),
        _file("src/old_name.py", loc=7, complexity=3),
    )
    head = _tree(
        _file("src/keep.py", loc=14, complexity=4),
        _file("src/new.py", loc=20, complexity=12),
        _file("lib/new_name.py", loc=7, complexity=3),
    )
    changes = [
        FileChange("src/keep.py", "modified", additions=6, deletions=2),
        FileChange("src/gone.py", "removed", deletions=5),
        FileChange("src/new.py", "added", additions=20),
        FileChange("lib/new_name.py", "renamed", old_path="src/old_name.py"),
    ]
    payload = diff_sides(base, head, _graph([], []), _graph([], []), changes)
    by_path = {f["path"]: f for f in payload["files"]}

    keep = by_path["src/keep.py"]
    assert keep["deltas"]["complexity"] == {"before": 8, "after": 4, "delta": -4, "verdict": "better"}
    assert keep["deltas"]["loc"]["verdict"] == "neutral"

    assert by_path["src/gone.py"]["after"] is None
    assert by_path["src/new.py"]["before"] is None
    assert by_path["src/new.py"]["deltas"]["complexity"]["verdict"] == "neutral"

    renamed = by_path["lib/new_name.py"]
    assert renamed["oldPath"] == "src/old_name.py"
    assert renamed["deltas"]["complexity"]["verdict"] == "same"

    summary = payload["summary"]
    assert summary["files"] == {"added": 1, "removed": 1, "modified": 1, "renamed": 1, "total": 4, "unjudged": 0}
    assert summary["lines"] == {"additions": 26, "deletions": 7}
    # Max complexity over changed files rose from 8 to 12 because of the new file.
    assert summary["metrics"]["complexity"]["before"] == 8
    assert summary["metrics"]["complexity"]["after"] == 12
    assert summary["metrics"]["complexity"]["verdict"] == "worse"
    assert summary["metrics"]["complexity"]["filesBetter"] == 1


def test_sum_metric_verdict_is_like_for_like():
    base = _tree(_file("a.py", parameter_count=6))
    head = _tree(_file("a.py", parameter_count=4), _file("b.py", parameter_count=30))
    changes = [FileChange("a.py", "modified"), FileChange("b.py", "added")]
    total = diff_sides(base, head, _graph([], []), _graph([], []), changes)["summary"]["metrics"]["parameter_count"]
    assert (total["before"], total["after"]) == (6, 34)
    # The only like-for-like file improved; the added file doesn't count against it.
    assert total["verdict"] == "better"


def test_edge_diff_follows_renames_and_flags_cross_folder_edges():
    base_graph = _graph(["src/a.ts", "src/b.ts", "src/c.ts"], [("src/a.ts", "src/b.ts"), ("src/a.ts", "src/c.ts")])
    head_graph = _graph(
        ["src/a.ts", "lib/b.ts", "src/c.ts"],
        [("src/a.ts", "lib/b.ts"), ("src/a.ts", "ext:react")],
    )
    changes = [
        FileChange("src/a.ts", "modified"),
        FileChange("lib/b.ts", "renamed", old_path="src/b.ts"),
    ]
    payload = diff_sides(_tree(), _tree(), base_graph, head_graph, changes)
    assert payload["edges"]["added"] == [
        {"source": "src/a.ts", "target": "ext:react", "external": True, "crossFolder": False}
    ]
    assert payload["edges"]["removed"] == [
        {"source": "src/a.ts", "target": "src/c.ts", "external": False, "crossFolder": False}
    ]
    a = next(f for f in payload["files"] if f["path"] == "src/a.ts")
    assert a["deltas"]["fan_out"] == {"before": 2, "after": 2, "delta": 0, "verdict": "same"}
    assert payload["summary"]["edges"]["added"] == 1


def _complexity(payload: dict) -> dict:
    return payload["summary"]["metrics"]["complexity"]


def test_measured_to_unavailable_is_coverage_lost_not_an_improvement():
    base = _tree(_file("a.py", complexity=12))
    head = _tree(_file("a.py"))
    payload = diff_sides(base, head, _graph([], []), _graph([], []), [FileChange("a.py", "modified")])
    a = payload["files"][0]
    assert "complexity" not in a["deltas"]
    assert a["coverage"]["lost"] == ["complexity"]
    total = _complexity(payload)
    assert (total["before"], total["after"], total["delta"]) == (None, None, None)
    assert total["verdict"] == "neutral"
    assert total["coverageLost"] == 1
    assert payload["summary"]["coverage"] == {"filesLost": 1, "filesGained": 0}


def test_unavailable_to_measured_is_coverage_gained_not_a_regression():
    base = _tree(_file("a.py"))
    head = _tree(_file("a.py", complexity=12))
    payload = diff_sides(base, head, _graph([], []), _graph([], []), [FileChange("a.py", "modified")])
    assert payload["files"][0]["coverage"]["gained"] == ["complexity"]
    total = _complexity(payload)
    assert total["verdict"] == "neutral"
    assert total["coverageGained"] == 1


def test_totals_compare_only_files_measured_on_both_sides():
    # b.py's 30 drops out of measurement; it must not make the max look better.
    base = _tree(_file("a.py", complexity=10), _file("b.py", complexity=30))
    head = _tree(_file("a.py", complexity=14), _file("b.py"))
    changes = [FileChange("a.py", "modified"), FileChange("b.py", "modified")]
    total = _complexity(diff_sides(base, head, _graph([], []), _graph([], []), changes))
    assert (total["before"], total["after"], total["delta"]) == (10, 14, 4)
    assert total["verdict"] == "worse"
    assert total["coverageLost"] == 1


def test_file_missing_from_the_graph_has_unknown_coupling():
    # The head graph failed to include a.ts: fan-out is unknown, not a drop to zero.
    base_graph = _graph(["a.ts", "b.ts", "c.ts"], [("a.ts", "b.ts"), ("a.ts", "c.ts")])
    head_graph = _graph(["b.ts", "c.ts"], [])
    scanned = _tree(_file("a.ts", loc=10))
    payload = diff_sides(scanned, scanned, base_graph, head_graph, [FileChange("a.ts", "modified")])
    a = payload["files"][0]
    assert a["after"]["fan_out"] is None
    assert "fan_out" in a["coverage"]["lost"]
    fan_out = payload["summary"]["metrics"]["fan_out"]
    assert fan_out["verdict"] == "neutral"
    assert fan_out["filesBetter"] == 0


def test_generated_file_is_listed_but_not_judged():
    # #763: a generated file's seven new findings are not this change's regression.
    base = _tree(_file("src/a.py", finding_count=2), _file("src/generated/api.py", finding_count=0, loc=10))
    head = _tree(_file("src/a.py", finding_count=1), _file("src/generated/api.py", finding_count=7, loc=90))
    changes = [FileChange("src/a.py", "modified", additions=1), FileChange("src/generated/api.py", "modified", additions=80)]
    payload = diff_sides(base, head, _graph([], []), _graph([], []), changes, {"src/generated/api.py": "generated"})
    generated = payload["files"][1]
    assert generated["fileClass"] == "generated" and "fileClass" not in payload["files"][0]
    assert generated["deltas"]["finding_count"] == {"before": 0, "after": 7, "delta": 7, "verdict": "neutral"}
    summary = payload["summary"]
    total = summary["metrics"]["finding_count"]
    assert (total["before"], total["after"], total["verdict"], total["filesWorse"]) == (2, 1, "better", 0)
    assert summary["net"]["worse"] == 0
    # Its churn is real: it still counts as a changed file.
    assert summary["files"]["total"] == 2 and summary["files"]["unjudged"] == 1
    assert summary["lines"]["additions"] == 81
