"""The Findings view's rows: one per finding, ranked as ``srcly findings`` ranks them, scoped by folder."""

from pathlib import Path

from app.services.findings import listing, surface
from app.services.findings.duplicate_types import DuplicateTypeTool
from app.services.findings.model import Finding, FindingsResult
from app.services.findings.runner import run_tools
from app.services.findings.tools import MissingTool


def _finding(path: Path, line: int, sites=(), rule="duplicate-helper", message="copies `go`") -> Finding:
    return Finding(path=str(path), line=line, end_line=line, column=1, rule=rule, message=message,
                   severity="warning", tool="srcly-dup-helpers", sites=[{"path": str(p), "line": n} for p, n in sites])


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

    every = surface.rows(root, result)
    # The same order as the CLI's ranked rows, and an id per finding.
    assert [r["id"] for r in every] == [r["id"] for r in listing.ranked(root, findings)]
    assert sorted(r["id"] for r in every) == [0, 1, 2, 3]
    outside = next(r for r in every if r["id"] == 3)
    assert outside["open"] is None  # outside the scan: listed, with no jump

    # `app-old` is not under `app`.
    assert sorted(r["id"] for r in surface.rows(root, result, "app")) == [1, 2]
    # A finding whose own file is out of scope opens at its site that is in scope.
    (in_lib,) = surface.rows(root, result, "lib")
    assert (in_lib["id"], in_lib["path"], in_lib["open"]) == (0, "app-old/y.ts", {"path": "lib/z.ts", "line": 5})
    assert in_lib["sites"] == [{"path": "lib/z.ts", "line": 5, "inside": True}]


def test_payload_counts_what_was_found_and_names_a_checker_that_did_not_run(tmp_path: Path):
    root = tmp_path.resolve()
    doc = "{ id: string; title: string; createdAt: string }"
    (root / "api.ts").write_text(f"export type Doc = {doc};\n", encoding="utf-8")
    (root / "view.ts").write_text(f"type Doc = {doc};\n", encoding="utf-8")
    tools = [DuplicateTypeTool(root), MissingTool("eslint", "eslint", "eslint", root, (".ts",), "eslint is not installed")]
    result = run_tools(root, tools)

    got = surface.payload(root, result, tools)
    assert got["total"] == len(result.findings) == 1
    assert not got["complete"]  # eslint did not run, so the total is not the whole story
    assert any("eslint is not installed" in c["reason"] for c in got["not_checked"])
    assert got["rules"] == [{"rule": "duplicate-type", "stakes": "style", "count": 1, "status": "ran", "reason": ""}]

    running = surface.payload(root, FindingsResult(root=str(root), status="running"), [])
    assert (running["status"], running["total"], running["rows"]) == ("running", None, [])
