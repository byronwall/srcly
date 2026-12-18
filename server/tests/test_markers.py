from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.services.analysis_types import is_executable_scope
from app.services.markers import collect_markers, nesting_cutoff
from app.services.python.python_analysis import PythonTreeSitterAnalyzer
from app.services.typescript.typescript_analysis import TreeSitterAnalyzer

TSX_SOURCE = """\
import { useEffect } from "react";
import { thing } from "./thing";

// TODO: split this up
export function Panel(props: { items: any[]; open: boolean }, extra: any) {
  useEffect(() => {}, []);
  if (props.open) {
    for (const item of props.items) {
      if (item) {
        while (item.next) {
          // @ts-ignore
          item.next = item.next.next;
        }
      }
    }
  }
  const label = props.open && extra ? "Open" : "Closed";
  return (
    <div class="panel" onClick={() => thing(label)}>
      <span>Hello</span>
      <span>Hello</span>
      {props.open && <b>{label}</b>}
    </div>
  );
}

export type Mode = "a" | "b";
"""

PY_SOURCE = """\
import os
from pathlib import Path


def walk(root, depth, *, follow=False):
    # TODO: handle symlinks
    for entry in os.scandir(root):
        if entry.is_dir() and follow:
            if depth > 0:
                with open(entry.path) as f:
                    pass
    return Path(root)
"""


def _lines(markers: dict, metric: str) -> list[int]:
    return [m["line"] for m in markers.get(metric, [])]


def _deep_lines(markers: dict) -> list[int]:
    blocks = markers["max_nesting_depth"]
    cutoff = nesting_cutoff(max(m["amount"] for m in blocks))
    return [m["line"] for m in blocks if m["amount"] >= cutoff]


def _by_scope(markers: dict, metric: str) -> list[tuple[int, str, str, int]]:
    return [(m["line"], m["note"], m["scope"]["name"], m["amount"]) for m in markers[metric]]


def test_ts_marks_name_the_scope_they_count_for(tmp_path: Path) -> None:
    # Issue #881: `render` declares no parameters; its callback's mark is the callback's.
    path = tmp_path / "params.ts"
    path.write_text(
        "export function render() {\n"
        "  return [1].map((value) => value + 1);\n"
        "}\n"
        "function format(left: string, right: string) {\n"
        "  return left + right;\n"
        "}\n",
        encoding="utf-8",
    )
    markers = collect_markers(str(path))
    assert _by_scope(markers, "parameter_count") == [(2, "1 param", "map(ƒ)", 1), (4, "2 params", "format", 2)]
    # The File value sums every function's own parameters, as the marks do.
    assert TreeSitterAnalyzer().analyze_file(str(path)).parameter_count == 1 + 2

    # Issue #883: line 2's `if` is render's (CCN 1 + 1 = 2); its `&&` is the callback's.
    path = tmp_path / "complexity.ts"
    path.write_text(
        "export function render() {\n"
        "  if (Date.now() > 0) return [1].map(value => value > 0 && value < 3);\n"
        "  return [];\n"
        "}\n"
        "export function compact(a: number, b: number) {\n"
        "  return a > 0 && b > 0 ? 1 : 0;\n"
        "}\n",
        encoding="utf-8",
    )
    markers = collect_markers(str(path))
    assert _by_scope(markers, "complexity") == [
        (2, "if", "render", 1), (2, "&&", "map(ƒ)", 1), (6, "?:", "compact", 1), (6, "&&", "compact", 1),
    ]


def test_ts_nesting_marks_every_block_with_its_depth(tmp_path: Path) -> None:
    # Issue #882: `shallow` (depth 1) has its witness on line 2; the file's
    # deepest block (depth 3) is in `deep`.
    path = tmp_path / "nesting.ts"
    path.write_text(
        "export function shallow(a: boolean) {\n"
        "  if (a) return 1;\n"
        "  return 0;\n"
        "}\n"
        "\n"
        "function deep(a: boolean, b: boolean, c: boolean) {\n"
        "  if (a) {\n"
        "    if (b) {\n"
        "      if (c) return 1;\n"
        "    }\n"
        "  }\n"
        "  return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    markers = collect_markers(str(path))
    assert [(m["line"], m["note"], m["amount"]) for m in markers["max_nesting_depth"]] == [
        (2, "if", 1), (7, "if", 1), (8, "if", 2), (9, "if", 3),
    ]
    assert _deep_lines(markers) == [9]


def test_ts_marker_counts_match_metrics(tmp_path: Path) -> None:
    path = tmp_path / "panel.tsx"
    path.write_text(TSX_SOURCE, encoding="utf-8")

    metrics = TreeSitterAnalyzer().analyze_file(str(path))
    markers = collect_markers(str(path))

    assert len(markers["ts_any_usage_count"]) == metrics.ts_any_usage_count == 2
    assert len(markers["todo_count"]) == metrics.todo_count == 1
    assert len(markers["ts_ignore_count"]) == metrics.ts_ignore_count == 1
    panel = next(f for f in metrics.function_list if f.name == "Panel")
    # Component metrics mark every occurrence in every component, so for one
    # component the marks equal its counts.
    assert len(markers["component_effect_count"]) == panel.component_effect_count == 1
    assert len(markers["component_hook_count"]) == panel.component_hook_count == 1
    assert len(markers["component_inline_handler_count"]) == panel.component_inline_handler_count == 1
    assert len(markers["component_jsx_conditional_count"]) == panel.component_jsx_conditional_count == 1
    assert markers["component_prop_count"][0]["note"] == "2 props"
    assert markers["component_jsx_depth"][0]["note"] == f"depth {panel.component_jsx_depth}"
    assert len(markers["ts_export_count"]) == metrics.ts_export_count
    assert len(markers["ts_type_interface_count"]) == metrics.ts_type_interface_count
    assert len(markers["ts_import_coupling_count"]) == metrics.ts_import_coupling_count == 2

    # Every decision point is marked once. A branch inside a JSX container or
    # object literal counts on that scope and on its enclosing function, so
    # only count display scopes that have no enclosing function.
    def extra_ccn(funcs, inside_function: bool = False) -> int:
        total = 0
        for f in funcs:
            executable = is_executable_scope(f)
            if executable or not inside_function:
                # Synthetic scopes (imports, JSX roots) start at 0, real ones at 1.
                total += max(f.cyclomatic_complexity - 1, 0)
            total += extra_ccn(f.children, inside_function or executable)
        return total

    assert len(markers["complexity"]) == extra_ccn(metrics.function_list)

    # Every block carries its depth; the whole-file overlay marks depth 3 and
    # past: the `if` and the `while` inside the loop.
    assert _deep_lines(markers) == [9, 10]
    assert max(m["amount"] for m in markers["max_nesting_depth"]) == metrics.max_nesting_depth

    assert _lines(markers, "parameter_count")[0] == 5
    assert markers["parameter_count"][0]["note"] == "2 params"


def test_py_marker_counts_match_metrics(tmp_path: Path) -> None:
    path = tmp_path / "walk.py"
    path.write_text(PY_SOURCE, encoding="utf-8")

    metrics = PythonTreeSitterAnalyzer().analyze_file(str(path))
    markers = collect_markers(str(path))

    assert len(markers["python_import_count"]) == metrics.python_import_count == 2
    assert _lines(markers, "todo_count") == [6]
    assert _deep_lines(markers) == [9, 10]
    walk = next(f for f in metrics.function_list if f.name == "walk")
    assert len(markers["complexity"]) == walk.cyclomatic_complexity - 1
    assert markers["parameter_count"][0]["note"] == "3 params"


def test_scans_do_not_collect_markers(tmp_path: Path) -> None:
    path = tmp_path / "panel.tsx"
    path.write_text(TSX_SOURCE, encoding="utf-8")
    analyzer = TreeSitterAnalyzer()
    analyzer.analyze_file(str(path))
    assert analyzer.markers is None
    assert analyzer._nesting_nodes == []


def test_other_languages_mark_todos(tmp_path: Path) -> None:
    path = tmp_path / "main.go"
    path.write_text("package main\n\n// TODO: tidy\nfunc main() {} // FIXME\n", encoding="utf-8")
    markers = collect_markers(str(path))
    assert markers == {
        "todo_count": [
            {"line": 3, "end_line": 3, "note": "TODO"},
            {"line": 4, "end_line": 4, "note": "FIXME"},
        ]
    }


def test_markers_endpoint(tmp_path: Path) -> None:
    path = tmp_path / "walk.py"
    path.write_text(PY_SOURCE, encoding="utf-8")
    client = TestClient(app)

    resp = client.get(f"/api/files/markers?path={path}")
    assert resp.status_code == 200
    assert _lines(resp.json()["markers"], "todo_count") == [6]

    missing = client.get(f"/api/files/markers?path={tmp_path / 'nope.py'}")
    assert missing.status_code == 404


def test_shallow_files_mark_their_deepest_blocks(tmp_path: Path) -> None:
    path = tmp_path / "shallow.ts"
    path.write_text("export function f(x: number) {\n  if (x) {\n    for (const y of [x]) {\n      void y;\n    }\n  }\n}\n", encoding="utf-8")
    markers = collect_markers(str(path))
    assert _deep_lines(markers) == [3]

    flat = tmp_path / "flat.py"
    flat.write_text("def g():\n    return 1\n", encoding="utf-8")
    assert "max_nesting_depth" not in collect_markers(str(flat))
