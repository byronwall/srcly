"""File-level `complexity` is the max CCN of any scope, like folders; the average is `complexity_avg`."""

import types
from pathlib import Path

from app.models import Node
from app.services import analysis, tree_json
from tree_helpers import file_node


def _func(name: str, ccn: int, nloc: int = 5, children=()):
    return types.SimpleNamespace(
        name=name, cyclomatic_complexity=ccn, nloc=nloc, children=list(children)
    )


def _file_info(path: str, funcs: list, avg: float):
    return types.SimpleNamespace(
        filename=path, nloc=50, average_cyclomatic_complexity=avg, function_list=funcs
    )


def test_file_complexity_is_max_including_nested_scopes() -> None:
    inner = _func("handler", 9)
    info = _file_info("/r/a.tsx", [_func("Component", 2, children=[inner]), _func("util", 1)], avg=1.5)

    m = file_node("/r/a.tsx", "tsx", info).metrics

    assert m.complexity == 9
    # Mean over every executable function, nested ones included.
    assert m.complexity_avg == (2 + 9 + 1) / 3
    assert m.function_count == 3
    assert m.complexity_witness.name == "handler"
    assert m.complexity_witness.path == "/r/a.tsx::Component::handler"


def test_code_file_without_functions_has_measured_zero_complexity() -> None:
    m = file_node("/r/a.py", "python", _file_info("/r/a.py", [], avg=0.0)).metrics
    assert m.complexity == 0
    assert m.complexity_witness is None
    assert m.function_count == 0
    # No functions to average: N/A rather than 0.
    assert m.complexity_avg is None


def test_markdown_file_has_no_complexity() -> None:
    m = file_node("/r/a.md", "markdown", _file_info("/r/a.md", [], avg=0.0)).metrics
    assert m.complexity is None
    assert m.function_count is None
    assert m.na_reason == "Not measured for Markdown files"


def test_folder_complexity_max_and_weighted_average() -> None:
    def metrics(path: str, funcs: list) -> dict:
        return tree_json.write_file(path, path, "python", _file_info(path, funcs, avg=0.0), 0.0, 0)[1]

    folder = tree_json.folder_metrics([
        metrics("a.py", [_func("f", 4), _func("g", 2)]),
        metrics("b.py", [_func("h", 12), _func("i", 1), _func("j", 2)]),
    ])

    assert folder["complexity"] == 12
    # (3.0 * 2 + 5.0 * 3) / 5 functions
    assert folder["complexity_avg"] == 4.2


def test_scanned_tsx_file_reports_max_not_average(tmp_path: Path) -> None:
    source = """
export function Simple() {
  return 1;
}

export function Branchy(a: number) {
  if (a > 1) { return 1; }
  if (a > 2) { return 2; }
  if (a > 3) { return 3; }
  return 0;
}
"""
    (tmp_path / "CommandInput.tsx").write_text(source)

    root: Node = analysis.scan_codebase(tmp_path, verbose=False)

    [file_node] = [c for c in root.children if c.type == "file"]
    function_ccns = [c.metrics.complexity for c in file_node.children]
    assert file_node.metrics.complexity == max(function_ccns) == 4
    assert file_node.metrics.complexity_avg == sum(function_ccns) / len(function_ccns)
    assert root.metrics.complexity == 4


TS_COUNTS = '''\
export function label(x: string) { switch (x) { case "a": return 1; case "b": case "c": return 2; default: return 3; } }
export function same(x: string) { return x === "a" ? 1 : x === "b" ? 2 : x === "c" ? 2 : 3; }
export function orSet(x: string) { return (x ||= read()); }
export function andSet(x: string) { return (x &&= read()); }
export function nullSet(x: string | null) { return (x ??= read()); }
export function orRead(x: string) { return x || read(); }
export function plain(x: string) { return (x = read()); }
export const none = () => 1;
export const bare = x => x;
export const bareAsync = async x => x;
export const one = (x /* the row */) => x;
export const parts = ({ a, b }, c) => a + b + c;
export function bound(this: Foo, x: number) { return x; }
'''


def test_typescript_counts_each_case_logical_assignment_and_bare_parameter(tmp_path: Path) -> None:
    """#1054, #1055, #1056: the same decision or parameter counts once, however it is written."""
    from app.services.typescript.typescript_analysis import TreeSitterAnalyzer

    (tmp_path / "a.ts").write_text(TS_COUNTS)
    found = {f.name: (f.cyclomatic_complexity, f.parameter_count) for f in TreeSitterAnalyzer().analyze_file(str(tmp_path / "a.ts")).function_list}
    assert found == {
        "label": (4, 1), "same": (4, 1), "orSet": (2, 1), "andSet": (2, 1), "nullSet": (2, 1), "orRead": (2, 1), "plain": (1, 1),
        "none": (1, 0), "bare": (1, 1), "bareAsync": (1, 1), "one": (1, 1), "parts": (1, 2), "bound": (1, 1),
    }
