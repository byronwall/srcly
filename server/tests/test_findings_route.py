"""The Findings view's rows: one per finding, ranked as ``srcly findings`` ranks them, scoped by folder."""

from pathlib import Path

from app.services.findings import listing, surface
from app.services.findings.duplicate_types import DuplicateTypeTool
from app.services.findings.model import Finding, FindingsResult
from app.services.findings.projection import Projection
from app.services.findings.runner import run_tools
from app.services.findings.tools import MissingTool


def _finding(path: Path, line: int, sites=(), rule="duplicate-helper", message="copies `go`") -> Finding:
    return Finding(path=str(path), line=line, end_line=line, column=1, rule=rule, message=message,
                   severity="warning", tool="srcly-dup-helpers", sites=[{"path": str(p), "line": n} for p, n in sites])


def _view(root: Path, result: FindingsResult, *files: Path, flow=None) -> Projection:
    return Projection(root, result, flow, frozenset(str(f) for f in files))


def test_rows_scope_by_folder_open_an_in_scope_place_and_keep_two_findings_on_one_line(tmp_path: Path):
    root = tmp_path.resolve()
    app, old, lib = root / "app" / "x.ts", root / "app-old" / "y.ts", root / "lib" / "z.ts"
    elsewhere = root.parent / "elsewhere.ts"
    findings = [
        _finding(old, 3, sites=[(lib, 5)]),
        _finding(app, 1, sites=[(app, 9)]),
        _finding(app, 1, sites=[(app, 9)]),  # the same finding twice on one line: two rows, two ids
        _finding(elsewhere, 2, message="a checker read a file outside the scan"),
    ]
    result = FindingsResult(root=str(root), status="ok", findings=findings)

    view = _view(root, result, app, old, lib)
    every = surface.rows(view)
    # The same order as the CLI's ranked rows, and an id per finding.
    assert [r["id"] for r in every] == [r["id"] for r in listing.ranked(root, findings)]
    assert sorted(r["id"] for r in every) == [0, 1, 2, 3]
    outside = next(r for r in every if r["id"] == 3)
    assert outside["open"] is None  # outside the scan: listed, with no jump
    assert outside["outside"] and not any(r["outside"] for r in every if r["id"] != 3)
    # The root's total is the tree's: a finding on no scanned file is named beside it, never in it.
    got = surface.payload(view)
    assert (got["total"], got["outside"]) == (3, 1) and view.cells()["counts"][""] == 3
    # A file the scan skipped (git-ignored) is no place, as the tree has no node for it: `lib` holds nothing.
    scanned = _view(root, result, app, old)
    assert surface.rows(scanned, "lib") == [] and "lib" not in scanned.cells()["counts"]

    # `app-old` is not under `app`.
    assert sorted(r["id"] for r in surface.rows(view, "app")) == [1, 2]
    # A finding whose own file is out of scope opens at its site that is in scope.
    (in_lib,) = surface.rows(view, "lib")
    assert (in_lib["id"], in_lib["path"], in_lib["open"]) == (0, "app-old/y.ts", {"path": "lib/z.ts", "line": 5})
    assert in_lib["sites"] == [{"path": "lib/z.ts", "line": 5, "inside": True}]


def test_payload_counts_what_was_found_and_names_a_checker_that_did_not_run(tmp_path: Path):
    root = tmp_path.resolve()
    doc = "{ id: string; title: string; createdAt: string }"
    (root / "api.ts").write_text(f"export type Doc = {doc};\n", encoding="utf-8")
    (root / "view.ts").write_text(f"type Doc = {doc};\n", encoding="utf-8")
    tools = [DuplicateTypeTool(root), MissingTool("eslint", "eslint", "eslint", root, (".ts",), "eslint is not installed")]
    result = run_tools(root, tools)

    got = surface.payload(_view(root, result, root / "api.ts", root / "view.ts"))
    assert got["total"] == len(result.findings) == 1
    assert not got["complete"]  # eslint did not run, so the total is not the whole story
    assert any("eslint is not installed" in c["reason"] for c in got["not_checked"])
    assert got["rules"] == [{"rule": "duplicate-type", "stakes": "style", "source": "checks", "count": 1, "outside": 0, "status": "ran", "reason": ""}]

    running = surface.payload(_view(root, FindingsResult(root=str(root), status="running"), root / "api.ts"))
    assert (running["status"], running["total"], running["rows"]) == ("running", None, [])


def test_a_folder_counts_a_shared_finding_once_and_agrees_with_the_view(tmp_path: Path):
    from app.services.findings.overlay import apply_to_tree
    from app.services.findings.model import ToolRun

    root = tmp_path.resolve()
    a1, a2, b = root / "a" / "one.ts", root / "a" / "two.ts", root / "b" / "three.ts"
    for f in (a1, a2, b):
        f.parent.mkdir(exist_ok=True)
        f.write_text("export {};\n", encoding="utf-8")
    findings = [_finding(a1, 1, sites=[(a2, 1), (b, 1)]), _finding(a2, 3)]
    run = ToolRun(id="srcly-dup-helpers", tool="srcly-dup-helpers", label="dup", source="srcly defaults", root=str(root), extensions=[".ts"])
    result = FindingsResult(root=str(root), status="ok", tools=[run], findings=findings)

    def node(path: Path, children=None):
        n = {"name": path.name, "path": str(path), "type": "folder" if children is not None else "file", "metrics": {}}
        return {**n, "children": children} if children is not None else n

    tree = node(root, [node(root / "a", [node(a1), node(a2)]), node(root / "b", [node(b)])])
    apply_to_tree(tree, result)
    count = lambda n: n["metrics"]["finding_count"]
    a, bb = tree["children"]
    # A file counts every finding that names it; a folder counts a finding once.
    assert [count(f) for f in a["children"]] == [1, 2]
    assert (count(a), count(bb), count(tree)) == (2, 1, 2)
    # The view's total at each folder is the tree's count there.
    for folder, n in (("", tree), ("a", a), ("b", bb)):
        assert surface.payload(_view(root, result, a1, a2, b), at=folder)["total"] == count(n)
    # One level below the root, the shared finding sits in both folders.
    assert sorted((r["id"], tuple(r["under"])) for r in surface.rows(_view(root, result, a1, a2, b))) == [(0, ("a", "b")), (1, ("a",))]
    # The rule column counts the same way: once per folder, on every file named.
    assert _view(root, result, a1, a2, b).cells()["counts"] == {"": 2, "a": 2, "a/one.ts": 1, "a/two.ts": 2, "b": 1, "b/three.ts": 1}

    # A tool that failed on `b` does not hide what the other tool found there: the file and `b` still count it.
    skipped = ToolRun(id="tsc:b", tool="tsc", label="tsc (b)", source="project", root=str(root / "b"), extensions=[".ts"],
                      status="na", reason="not installed")
    partial = FindingsResult(root=str(root), status="ok", tools=[run, skipped], findings=findings)
    tree = node(root, [node(root / "a", [node(a1), node(a2)]), node(root / "b", [node(b)])])
    apply_to_tree(tree, partial)
    b_folder = tree["children"][1]
    view = _view(root, partial, a1, a2, b)
    assert b_folder["children"][0]["metrics"]["finding_count"] == 1
    assert (count(b_folder), count(tree)) == (1, 2) == (view.cells()["counts"]["b"], surface.payload(view)["total"])
    assert any("not installed" in g["reason"] for g in surface.payload(view)["not_checked"])


def test_dataflow_findings_rank_with_the_checks_and_never_move_the_checks_total(tmp_path: Path):
    from tests.test_dataflow_facts import _result
    from app.services.dataflow.facts import NOT_RUN, STALE, FactsReport

    root = tmp_path.resolve()
    (root / "src").mkdir()
    for name in ("app.ts", "View.tsx"):
        (root / "src" / name).write_text("export {};\n", encoding="utf-8")
    result = FindingsResult(root=str(root), status="ok", findings=[_finding(root / "src" / "app.ts", 4)])

    src = (root / "src" / "app.ts", root / "src" / "View.tsx")
    got = surface.payload(_view(root, result, *src, flow=FactsReport(str(root), "ok", result=_result())))
    assert got["total"] == 1  # the checks' count, as the tree shows it
    # The five faults of the saved facts; the outside write and the I/O site are facts, not rows.
    kinds = got["dataflow"].pop("kinds")
    assert got["dataflow"] == {"status": "ok", "reason": "", "total": 5, "here": ""}
    # Every kind it can list, and they add up to the subtotal.
    assert {k["rule"] for k in kinds} == {"impossible-defense", "repeated-fork", "context-relay", "broad-prop-bundle", "dropped-promise"}
    assert sum(k["count"] or 0 for k in kinds) == 5
    flow_rows = [r for r in got["rows"] if r["source"] == "dataflow"]
    assert {(r["rule"], r["stakes"], r["tool"]) for r in flow_rows} >= {("impossible-defense", "dead", "data flow"), ("context-relay", "style", "data flow")}
    assert [r["id"] for r in got["rows"] if r["source"] == "checks"] == [0]  # check ids stay put
    assert not {"outside-write", "io-site"} & {r["rule"] for r in flow_rows}
    # One rank order across both sources: the dropped promise (a bug) first, then dead, then style.
    assert [r["stakes"] for r in got["rows"]][:2] == ["bug", "dead"] and got["rows"][-1]["stakes"] == "style"
    assert {"rule": "impossible-defense", "stakes": "dead", "source": "dataflow", "count": 2, "outside": 0, "status": "ran", "reason": ""} in got["rules"]
    assert surface.payload(_view(root, result, *src, flow=FactsReport(str(root), "ok", result=_result())), at="src/View.tsx")["dataflow"]["total"] == 2
    # A file with no JSX has no forks to look for: N/A with why, not 0.
    plain = surface.payload(_view(root, result, *src, flow=FactsReport(str(root), "ok", result=_result())), at="src/app.ts")["dataflow"]["kinds"]
    fork = next(k for k in plain if k["rule"] == "repeated-fork")
    assert fork["count"] is None and "JSX" in fork["reason"]

    # Never run, or run on older source: no rows, the reason named, no subtotal.
    for reason in (NOT_RUN, STALE):
        none = surface.payload(_view(root, result, *src, flow=FactsReport(str(root), "na", reason)))
        assert none["dataflow"] == {"status": "na", "reason": reason, "total": None, "here": "", "kinds": []}
        assert [r["source"] for r in none["rows"]] == ["checks"]
