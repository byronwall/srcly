"""The Findings payload, the picked-rule counts and the tree's folder N/A, pinned where the break-it sweep found survivors."""

from pathlib import Path

from app.services.findings import surface
from app.services.findings.duplicate_types import DuplicateTypeTool
from app.services.findings.model import Finding, FindingsResult, ToolRun
from app.services.findings.overlay import RUNNING_REASON, apply_to_tree
from app.services.findings.runner import run_tools


def _finding(path, line=1, rule="duplicate-helper", sites=(), message="copies `go`", confidence="medium", fix=None) -> Finding:
    return Finding(path=str(path), line=line, end_line=line, column=1, rule=rule, message=message, severity="warning",
                   tool="srcly-dup-helpers", sites=[{"path": str(p), "line": n} for p, n in sites], confidence=confidence, fix=fix)


def _node(path: Path, children=None):
    n = {"name": path.name, "path": str(path), "type": "folder" if children is not None else "file", "metrics": {}}
    return {**n, "children": children} if children is not None else n


def test_a_folder_with_no_checked_file_is_na_with_the_reason_never_0(tmp_path: Path):
    root = tmp_path.resolve()
    ts, py = root / "a" / "x.ts", root / "c" / "y.py"
    run = ToolRun(id="dup", tool="srcly-dup-helpers", label="dup", source="srcly defaults", root=str(root), extensions=[".ts"])
    for status, reason in (("ok", "No file below was checked"), ("running", RUNNING_REASON)):
        result = FindingsResult(root=str(root), status=status, tools=[run] if status == "ok" else [])
        tree = _node(root, [_node(root / "a", [_node(ts)]), _node(root / "c", [_node(py)])])
        apply_to_tree(tree, result)
        c = tree["children"][1]
        assert (c["metrics"]["finding_count"], c["metrics"]["na_reasons"]["finding_count"]) == (None, reason)


def test_a_picked_rule_or_level_counts_only_its_findings(tmp_path: Path):
    root = tmp_path.resolve()
    result = FindingsResult(root=str(root), status="ok", findings=[
        _finding(root / "a" / "x.ts"), _finding(root / "b" / "y.ts", rule="TS2322"),
    ])
    assert surface.counts(root, result, rule="duplicate-helper") == {"": 1, "a": 1, "a/x.ts": 1}
    assert surface.counts(root, result, level="bug") == {"": 1, "b": 1, "b/y.ts": 1}


def test_rows_say_where_below_a_folder_keep_the_message_and_name_an_outside_site(tmp_path: Path):
    root = tmp_path.resolve()
    outside = root.parent / "elsewhere.ts"
    fix = {"title": "dedupe", "edits": []}
    result = FindingsResult(root=str(root), status="ok", findings=[
        _finding(root / "a" / "x.ts", sites=[(outside, 4)], message="two\nlines", confidence="high", fix=fix),
        _finding(root / "a" / "y.ts", confidence="medium", fix=fix),
        _finding(root / "a" / "z.ts", confidence="high"),
    ])
    got = {r["path"]: r for r in surface.rows(root, result, "a")}
    assert [got[p]["under"] for p in ("a/x.ts", "a/y.ts")] == [["x.ts"], ["y.ts"]]
    assert got["a/x.ts"]["message"] == "two\nlines"
    assert got["a/x.ts"]["sites"] == [{"path": str(outside), "line": 4, "inside": False}]
    assert [got[p]["has_safe_fix"] for p in ("a/x.ts", "a/y.ts", "a/z.ts")] == [True, False, False]


def test_dataflow_rows_are_warnings(tmp_path: Path):
    from tests.test_dataflow_facts import _result
    from app.services.dataflow.facts import FactsReport

    root = tmp_path.resolve()
    got = surface.payload(root, FindingsResult(root=str(root), status="ok"), [], flow=FactsReport(str(root), "ok", result=_result()))
    assert got["rows"] and {r["severity"] for r in got["rows"]} == {"warning"}


def test_payload_when_checks_did_not_run_names_why_and_counts_nothing(tmp_path: Path):
    root = tmp_path.resolve()
    for status, reason in (("na", "Checks did not start"), ("running", "")):
        got = surface.payload(root, FindingsResult(root=str(root), status=status, reason=reason), [], at="a")
        assert got == {"status": status, "reason": reason, "at": "a", "total": None, "complete": False, "outside": 0,
                       "levels": {}, "checks": [], "not_checked": [], "dataflow": {"status": "na", "reason": "", "total": None},
                       "rules": [], "rows": []}


def test_payload_names_each_part_sorts_rules_and_carries_a_partial_rule(tmp_path: Path):
    root = tmp_path.resolve()
    doc = "{ id: string; title: string; createdAt: string }"
    (root / "a").mkdir()
    (root / "a" / "api.ts").write_text(f"export type Doc = {doc};\n", encoding="utf-8")
    (root / "a" / "view.ts").write_text(f"type Doc = {doc};\n", encoding="utf-8")
    tools = [DuplicateTypeTool(root)]
    result = run_tools(root, tools)
    got = surface.payload(root, result, tools, at="a")
    assert (got["status"], got["reason"], got["at"], got["complete"]) == ("ok", "", "a", True)
    assert got["levels"] == {"style": 1} and got["checks"] == [t.summary() for t in result.tools]

    # Rules list in rule order, not rank order: `zzz-rule` ranks first (high confidence), `aaa-rule` sorts first.
    ranked = FindingsResult(root=str(root), status="ok", tools=result.tools, findings=[
        *result.findings, _finding(root / "a" / "api.ts", rule="zzz-rule", confidence="high"), _finding(root / "a" / "view.ts", rule="aaa-rule"),
    ])
    assert [r["rule"] for r in surface.payload(root, ranked, tools)["rules"]] == ["duplicate-type", "aaa-rule", "zzz-rule"]

    # A file the checker could not read makes its rule partial, with why.
    result.tools[0].unread = {str(root / "a" / "broken.ts"): "parse error"}
    (rule,) = surface.payload(root, result, tools)["rules"]
    assert rule["status"] == "partial" and "broken.ts (parse error)" in rule["reason"]


def test_a_rule_counts_what_the_tree_counts_and_names_its_rows_on_skipped_files(tmp_path: Path):
    from tests.test_dataflow_facts import _result
    from app.services.dataflow.facts import FactsReport

    root = tmp_path.resolve()
    seen, skipped = root / "src" / "a.ts", root / "ignored" / "b.ts"
    flow = FactsReport(str(root), "ok", result=_result())
    result = FindingsResult(root=str(root), status="ok", findings=[_finding(seen, rule="TS2322"), _finding(skipped, rule="TS2322")])
    got = surface.payload(root, result, [], flow=flow, files=frozenset({str(seen)}))
    (ts,) = [r for r in got["rules"] if r["rule"] == "TS2322"]
    # The rule's count is the column's at the root; the row on the skipped file is listed and named apart.
    assert (ts["count"], ts["outside"]) == (surface.counts(root, result, "TS2322", files=frozenset({str(seen)}))[""], 1)
    # Data flow's rows on skipped files are named too: every data-flow file is skipped in this scan.
    flow_rows = [r for r in got["rows"] if r["source"] == "dataflow"]
    assert got["outside"] == 1 + len(flow_rows) and got["dataflow"]["total"] == 0


def test_a_rule_is_na_where_none_of_its_checkers_read_a_file(tmp_path: Path):
    from tests.test_dataflow_facts import _result
    from app.services.dataflow.facts import FactsReport

    root = tmp_path.resolve()
    src, extras, py = root / "src" / "a.ts", root / "extras" / "c.ts", root / "tools" / "x.py"
    tsc = ToolRun(id="tsc:tsconfig.json", tool="tsc", label="tsc (tsconfig.json)", source="project", root=str(root),
                  extensions=[".ts"], files=[str(src)])
    own = ToolRun(id="srcly-ts", tool="srcly-ts", label="srcly TS rules", source="srcly defaults", root=str(root), extensions=[".ts"])
    result = FindingsResult(root=str(root), status="ok", tools=[tsc, own], findings=[_finding(src, rule="TS2322")])
    files = frozenset({str(src), str(extras), str(py)})

    class Planned:  # the planned tool the rule list reads: tsc names TS codes
        id, tool, label, rules = "tsc:tsconfig.json", "tsc", "tsc (tsconfig.json)", ()

    na = surface.unchecked(root, result, "TS2322", [Planned()], files=files)
    # tsc read only src: extras and tools are N/A for TS2322 though srcly's own rules read extras.
    assert set(na) == {"extras", "extras/c.ts", "tools", "tools/x.py"} and "tsc (tsconfig.json)" in na["extras/c.ts"]
    # A data-flow rule is N/A outside the data-flow program.
    flow = FactsReport(str(root), "ok", result=_result())
    assert set(surface.unchecked(root, result, "impossible-defense", [], flow, files)) == {"", "src", "src/a.ts", "extras", "extras/c.ts", "tools", "tools/x.py"}
    assert surface.unchecked(root, result, "TS2322", [Planned()]) == {}
