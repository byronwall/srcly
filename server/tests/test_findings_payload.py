"""The Findings payload, the picked-rule counts and the tree's folder N/A, pinned where the break-it sweep found survivors."""

import pytest
from pathlib import Path

from app.services.findings import surface
from app.services.findings.projection import Projection
from app.services.findings.duplicate_types import DuplicateTypeTool
from app.services.findings.model import Finding, FindingsResult, ToolRun
from app.services.findings.overlay import RUNNING_REASON, apply_to_tree
from app.services.findings.runner import run_tools


def _finding(path, line=1, rule="duplicate-helper", sites=(), message="copies `go`", confidence="medium", fix=None) -> Finding:
    return Finding(path=str(path), line=line, end_line=line, column=1, rule=rule, message=message, severity="warning",
                   tool="srcly-dup-helpers", sites=[{"path": str(p), "line": n} for p, n in sites], confidence=confidence, fix=fix)


def _view(root: Path, result: FindingsResult, *files: Path, flow=None) -> Projection:
    return Projection(root, result, flow, frozenset(str(f) for f in files))


def _node(path: Path, children=None):
    n = {"name": path.name, "path": str(path), "type": "folder" if children is not None else "file", "metrics": {}}
    return {**n, "children": children} if children is not None else n


def test_a_folder_with_no_checked_file_is_na_with_the_reason_never_0(tmp_path: Path):
    root = tmp_path.resolve()
    ts, py = root / "a" / "x.ts", root / "c" / "y.py"
    run = ToolRun(id="dup", tool="srcly-dup-helpers", label="dup", source="srcly defaults", root=str(root), extensions=[".ts"])
    # A folder whose files all share one reason says it; mixed reasons name the most common one.
    for status, reason in (("ok", "No checker for .py files"), ("running", RUNNING_REASON)):
        result = FindingsResult(root=str(root), status=status, tools=[run] if status == "ok" else [])
        tree = _node(root, [_node(root / "a", [_node(ts)]), _node(root / "c", [_node(py)])])
        apply_to_tree(tree, result)
        c = tree["children"][1]
        assert (c["metrics"]["finding_count"], c["metrics"]["na_reasons"]["finding_count"]) == (None, reason)


def test_a_picked_rule_or_level_counts_only_its_findings(tmp_path: Path):
    root = tmp_path.resolve()
    x, y = root / "a" / "x.ts", root / "b" / "y.ts"
    view = _view(root, FindingsResult(root=str(root), status="ok", findings=[_finding(x), _finding(y, rule="TS2322")]), x, y)
    assert view.cells(rule="duplicate-helper")["counts"] == {"": 1, "a": 1, "a/x.ts": 1}
    assert view.cells(level="bug")["counts"] == {"": 1, "b": 1, "b/y.ts": 1}


def test_rows_say_where_below_a_folder_keep_the_message_and_name_an_outside_site(tmp_path: Path):
    root = tmp_path.resolve()
    outside = root.parent / "elsewhere.ts"
    fix = {"title": "dedupe", "edits": []}
    result = FindingsResult(root=str(root), status="ok", findings=[
        _finding(root / "a" / "x.ts", sites=[(outside, 4)], message="two\nlines", confidence="high", fix=fix),
        _finding(root / "a" / "y.ts", confidence="medium", fix=fix),
        _finding(root / "a" / "z.ts", confidence="high"),
    ])
    got = {r["path"]: r for r in surface.rows(_view(root, result, *(root / "a" / n for n in ("x.ts", "y.ts", "z.ts"))), "a")}
    assert [got[p]["under"] for p in ("a/x.ts", "a/y.ts")] == [["x.ts"], ["y.ts"]]
    assert got["a/x.ts"]["message"] == "two\nlines"
    assert got["a/x.ts"]["sites"] == [{"path": str(outside), "line": 4, "inside": False}]
    assert [got[p]["has_safe_fix"] for p in ("a/x.ts", "a/y.ts", "a/z.ts")] == [True, False, False]


def test_dataflow_rows_are_warnings(tmp_path: Path):
    from tests.test_dataflow_facts import _result
    from app.services.dataflow.facts import FactsReport

    root = tmp_path.resolve()
    got = surface.payload(_view(root, FindingsResult(root=str(root), status="ok"), flow=FactsReport(str(root), "ok", result=_result())))
    assert got["rows"] and {r["severity"] for r in got["rows"]} == {"warning"}


def test_payload_when_checks_did_not_run_names_why_and_counts_nothing(tmp_path: Path):
    root = tmp_path.resolve()
    for status, reason in (("na", "Checks did not start"), ("running", "")):
        got = surface.payload(_view(root, FindingsResult(root=str(root), status=status, reason=reason)), at="a")
        assert got == {"status": status, "reason": reason, "at": "a", "total": None, "here": None, "complete": False, "outside": 0,
                       "levels": {}, "checks": [], "not_checked": [], "rules": [], "rows": [],
                       "dataflow": {"status": "na", "reason": "", "total": None, "here": "", "kinds": []}}


def test_payload_names_each_part_sorts_rules_and_carries_a_partial_rule(tmp_path: Path):
    root = tmp_path.resolve()
    doc = "{ id: string; title: string; createdAt: string }"
    (root / "a").mkdir()
    (root / "a" / "api.ts").write_text(f"export type Doc = {doc};\n", encoding="utf-8")
    (root / "a" / "view.ts").write_text(f"type Doc = {doc};\n", encoding="utf-8")
    tools = [DuplicateTypeTool(root)]
    result = run_tools(root, tools)
    api, view_ts, broken = root / "a" / "api.ts", root / "a" / "view.ts", root / "a" / "broken.ts"
    got = surface.payload(_view(root, result, api, view_ts), at="a")
    assert (got["status"], got["reason"], got["at"], got["complete"]) == ("ok", "", "a", True)
    assert {level: c["count"] for level, c in got["levels"].items()}["style"] == 1 and got["checks"] == [t.summary() for t in result.tools]

    # Rules list in rule order, not rank order: `zzz-rule` ranks first (high confidence), `aaa-rule` sorts first.
    ranked = FindingsResult(root=str(root), status="ok", tools=result.tools, findings=[
        *result.findings, _finding(root / "a" / "api.ts", rule="zzz-rule", confidence="high"), _finding(root / "a" / "view.ts", rule="aaa-rule"),
    ])
    assert [r["rule"] for r in surface.payload(_view(root, ranked, api, view_ts))["rules"]] == ["duplicate-type", "aaa-rule", "zzz-rule"]

    # A file the checker could not read makes its rule partial, with why.
    result.tools[0].unread = {str(broken): "parse error"}
    got = surface.payload(_view(root, result, api, view_ts, broken))
    (rule,) = got["rules"]
    assert rule["status"] == "partial" and "parse error" in rule["reason"]
    assert not got["complete"] and any("broken.ts (parse error)" in g["reason"] for g in got["not_checked"])


def test_a_rule_counts_what_the_tree_counts_and_names_its_rows_on_skipped_files(tmp_path: Path):
    from tests.test_dataflow_facts import _result
    from app.services.dataflow.facts import FactsReport

    root = tmp_path.resolve()
    seen, skipped = root / "src" / "a.ts", root / "ignored" / "b.ts"
    flow = FactsReport(str(root), "ok", result=_result())
    result = FindingsResult(root=str(root), status="ok", findings=[_finding(seen, rule="TS2322"), _finding(skipped, rule="TS2322")])
    view = _view(root, result, seen, flow=flow)
    got = surface.payload(view)
    (ts,) = [r for r in got["rules"] if r["rule"] == "TS2322"]
    # The rule's count is the column's at the root; the row on the skipped file is listed and named apart.
    assert (ts["count"], ts["outside"]) == (view.cells("TS2322")["counts"][""], 1) == (1, 1)
    # Data flow's rows on skipped files are named too: every data-flow file is skipped in this scan.
    flow_rows = [r for r in got["rows"] if r["source"] == "dataflow"]
    assert got["outside"] == 1 + len(flow_rows) and got["dataflow"]["total"] == 0
    # A rule found only on a skipped file, and not measured in the scanned one, is N/A (the column's cell), not 0.
    result = FindingsResult(root=str(root), status="ok", findings=[_finding(skipped, rule="only-outside")])
    view = _view(root, result, seen)
    got = surface.payload(view)
    (rule,) = got["rules"]
    assert (rule["count"], rule["outside"]) == (view.cell("only-outside")["count"], 1) == (None, 1)
    # Each level is the column's cell for that level alone, so N/A there is N/A here.
    for level, cell in got["levels"].items():
        assert cell["count"] == view.cell(level=level)["count"]


def test_a_rule_is_na_where_none_of_its_checkers_read_a_file(tmp_path: Path):
    from tests.test_dataflow_facts import _result
    from app.services.dataflow.facts import FactsReport

    root = tmp_path.resolve()
    src, extras, py = root / "src" / "a.ts", root / "extras" / "c.ts", root / "tools" / "x.py"
    tsc = ToolRun(id="tsc:tsconfig.json", tool="tsc", label="tsc (tsconfig.json)", source="project", root=str(root),
                  extensions=[".ts"], files=[str(src)])
    own = ToolRun(id="srcly-ts", tool="srcly-ts", label="srcly TS rules", source="srcly defaults", root=str(root), extensions=[".ts"])
    result = FindingsResult(root=str(root), status="ok", tools=[tsc, own], findings=[_finding(src, rule="TS2322")])
    flow = FactsReport(str(root), "ok", result=_result())
    view = _view(root, result, src, extras, py, flow=flow)

    cells = view.cells("TS2322")
    # tsc read only src: extras and tools are N/A for TS2322 though srcly's own rules read extras; never 0.
    assert set(cells["na"]) == {"extras", "extras/c.ts", "tools", "tools/x.py"}
    assert "tsconfig" in cells["na"]["extras/c.ts"] and ".py" in cells["na"]["tools/x.py"]
    # The root counts src's finding, partly: not every file below was checked for the rule.
    assert cells["counts"][""] == 1 and "" in cells["partial"]
    # A data-flow rule is N/A outside the data-flow program.
    assert set(view.cells("impossible-defense")["na"]) == {"", "src", "src/a.ts", "extras", "extras/c.ts", "tools", "tools/x.py"}
    # In the program, a rule data flow did not measure there is N/A with facts' own reason, as its metric column.
    from app.services.dataflow.facts import NO_JSX, NO_NULL_PROOF

    app, page = root / "src" / "app.ts", root / "src" / "View.tsx"
    plain = _view(root, FindingsResult(root=str(root), status="ok"), app, page, flow=FactsReport(str(root), "ok", result=_result(null_proof=False)))
    assert plain.cells("repeated-fork")["na"].get("src/app.ts") == NO_JSX and "src/View.tsx" not in plain.cells("repeated-fork")["na"]
    assert plain.cells("impossible-defense")["na"].get("src/View.tsx") == NO_NULL_PROOF


@pytest.mark.parametrize("outcome", ["failed", "timed-out", "skipped"])
def test_a_failed_tsc_leaves_every_file_a_lower_bound_and_a_skipped_one_only_its_folder(tmp_path: Path, outcome):
    # web's program imports shared's source; when web's tsc fails it never said which files it read,
    # so shared's count is "at least" (X12). A planned skip never ran past its own folder.
    root = tmp_path.resolve()
    web, value = root / "web" / "src" / "index.ts", root / "shared" / "src" / "value.ts"
    failed = ToolRun(id="tsc:web/tsconfig.json", tool="tsc", label="tsc (web/tsconfig.json)", source="project",
                     root=str(root), extensions=[".ts"], home=str(root / "web"), outcome=outcome,
                     status="na", reason="tsc (web/tsconfig.json) failed: out of memory")
    shared = ToolRun(id="tsc:shared/tsconfig.json", tool="tsc", label="tsc (shared/tsconfig.json)", source="project",
                     root=str(root), extensions=[".ts"], home=str(root / "shared"), files=[str(value)])
    result = FindingsResult(root=str(root), status="ok", tools=[failed, shared], findings=[_finding(value, rule="TS2322")])
    cells = _view(root, result, web, value).cells("TS2322")

    assert cells["counts"]["shared"] == 1
    assert ("web/tsconfig.json" in cells["partial"].get("shared", "")) == (outcome != "skipped")
