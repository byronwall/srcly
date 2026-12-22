"""Projection cells from runs shaped as their checkers record them (``tools.run``, ``tsc_scopes``, ``RuffTool.coverage``).

Expected states come from the design's state table (coverage/design.md): a rule a checker could not check reads N/A
with why; off only where every checker that covers the file has it off; a folder is partial when some file below
was measured and others were not, even at 0; a file outside every checker's domain is N/A without making its folder
partial; with no rule picked, a file every covering checker read is measured. The CLI reads the same cells.
"""

from pathlib import Path

from app.services.findings import listing, surface
from app.services.findings.model import Finding, FindingsResult, ToolRun
from app.services.findings.projection import Projection
from app.services.findings.tools import Tool

NOCHECK = "The file starts with // @ts-nocheck: tsc checks only its syntax"
UNCHECKED = "layer `app` matches no file"


class _Boundaries(Tool):
    rules = ("boundary",)


def _finding(path: Path, rule: str, tool: str, severity: str = "warning") -> Finding:
    return Finding(path=str(path), line=1, end_line=1, column=1, rule=rule, message="m", severity=severity, tool=tool)


def _scan(root: Path):
    a, b, c = (root / "web" / n for n in ("a.ts", "b.ts", "c.ts"))
    m, bad, doc = root / "py" / "m.py", root / "py" / "bad.py", root / "docs" / "readme.md"
    web = [str(a), str(b), str(c)]
    tsc = ToolRun(id="tsc:web/tsconfig.json", tool="tsc", label="tsc (web/tsconfig.json)", source="project", root=str(root),
                  extensions=[".ts"], files=web, scopes=[
                      {"files": [str(c)], "on": ["TS1005"], "why": NOCHECK},
                      {"files": None, "on": None, "off": {}, "partial": {"TS6133": "Only noUnusedLocals is on: unused parameters are not reported"}},
                  ])
    # A second program over a.ts (a test tsconfig) with both unused options off.
    tests = ToolRun(id="tsc:web/tsconfig.test.json", tool="tsc", label="tsc (web/tsconfig.test.json)", source="project", root=str(root),
                    extensions=[".ts"], files=[str(a)], scopes=[
                        {"files": None, "on": None, "off": {"TS6133": "noUnusedLocals and noUnusedParameters are off"}, "partial": {}}])
    ruff = ToolRun(id="ruff", tool="ruff", label="ruff", source="srcly defaults", root=str(root), extensions=[".py"], files=[str(m)],
                   rules=["F401", "F841"], unread={str(bad): "syntax error"},
                   scopes=[{"files": [str(m)], "on": ["F401", "F841", "syntax", "invalid-syntax"], "off": {}, "unknown": {}}])
    bounds = ToolRun(id="srcly-boundaries", tool="srcly-boundaries", label="srcly boundaries", source="project", root=str(root),
                     extensions=[".py", ".ts"], files=[str(a), str(b)], rules=["boundary"], unchecked={"boundary": UNCHECKED},
                     scopes=[{"files": None, "on": None}])
    found = [_finding(a, "boundary", "srcly-boundaries"), _finding(a, "TS2345", "tsc:web/tsconfig.json", "error")]
    result = FindingsResult(root=str(root), status="ok", tools=[tsc, tests, ruff, bounds], findings=found)
    return result, frozenset(str(p) for p in (a, b, c, m, bad, doc))


def test_cells_read_each_checkers_coverage(tmp_path: Path):
    root = tmp_path.resolve()
    result, files = _scan(root)
    view = Projection(root, result, None, files)

    # A rule its checker could not check: N/A with why, and a lower bound where it found something.
    b = view.cell("boundary", at="web/b.ts")
    assert (b["count"], b["state"]) == (None, "unchecked") and UNCHECKED in b["reason"]
    a = view.cell("boundary", at="web/a.ts")
    assert (a["count"], a["state"]) == (1, "partial") and UNCHECKED in a["reason"]
    # Two programs over one file: partial in one and off in the other is partial, not off.
    assert view.cell("TS6133", at="web/a.ts")["state"] == "partial"
    assert view.cell("TS6133", at="web/b.ts")["state"] == "partial"
    # A folder where the rule ran on some files (a.ts, b.ts) and not on the nocheck file: partial, at 0.
    web = view.cell("TS2322", at="web")
    assert (web["count"], web["state"]) == (0, "partial") and "@ts-nocheck" in web["reason"]
    # With no rule picked, a file every covering checker read is measured, whatever rules its config has on.
    assert view.cell(at="py/m.py") == {"count": 0, "errors": 0, "state": "measured", "reason": ""}
    # Errors count where the error is.
    assert view.cells("TS2345")["counts"] == {"": 1, "web": 1, "web/a.ts": 1}


def test_the_view_and_the_cli_read_the_same_cells(tmp_path: Path):
    root = tmp_path.resolve()
    result, files = _scan(root)
    view = Projection(root, result, None, files)

    # The Findings view: N/A where no checker reads the files, partial where one could not read a file.
    docs = surface.payload(view, at="docs")
    assert (docs["total"], docs["partial"]) == (0, None) and ".md" in docs["here"]
    py = surface.payload(view, at="py")
    assert (py["total"], py["here"]) == (0, None) and "could not check" in py["partial"]

    # The CLI: a srcly rule with a count while its checker could not check it in full reads partial, with why.
    tools = [_Boundaries(id="srcly-boundaries", tool="srcly-boundaries", label="srcly boundaries", source="project", root=root,
                         extensions=(".py", ".ts"))]
    (entry,) = listing.build(root, result, tools, rules=["boundary"])["rules"]
    assert (entry["status"], entry["found"], entry["partial"]) == ("partial", 1, True) and UNCHECKED in entry["reason"]


def test_the_cli_reads_the_projections_root_cell_for_every_rule(tmp_path: Path):
    # One rule at a time, the CLI's status and count are the root cell's: measured is ran, a lower bound is
    # partial, and no count is never a number. TS6133 is a real code (its diag() call spans lines in typescript.js).
    from app.services.findings.typescript import TscTool, diagnostic_codes

    root = tmp_path.resolve()
    result, files = _scan(root)
    view = Projection(root, result, None, files)
    tools = []
    for run in result.tools:
        if run.tool == "tsc":
            tools.append(TscTool(root, root / run.id.split(":", 1)[1], Path("tsc"), root))
        else:
            tool = Tool(id=run.id, tool=run.tool, label=run.label, source=run.source, root=root, extensions=tuple(run.extensions))
            tool.rules = tuple(run.rules or ())
            tools.append(tool)
    rules = ["boundary", "TS2345", "TS2322", "TS6133", "TS6196", "TS1005", "F401", "F841", "E501"]
    for rule in rules:
        (entry,) = listing.build(root, result, tools, rules=[rule])["rules"]
        cell = view.cell(rule)
        got = (entry["found"] if cell["count"] is not None else None, entry["status"])
        want = {"measured": "ran", "partial": "partial"}.get(cell["state"])
        assert got[0] == cell["count"], rule
        assert (got[1] == want) if want else got[1] not in ("ran", "partial"), (rule, entry["status"], cell)
    codes = diagnostic_codes()
    assert codes is None or {"TS6133", "TS6196", "TS6198"} <= codes


def test_a_level_is_read_from_the_checkers_that_can_report_it(tmp_path: Path):
    """#1149: a folder that only a dead-code check read has no Bug number; one that tsc read has 0."""
    root = tmp_path.resolve()
    dead, typed = root / "js" / "a.js", root / "ts" / "b.ts"
    ran = lambda name, f, rules: ToolRun(id=name, tool=name, label=name, source="project", root=str(root), extensions=[f.suffix], files=[str(f)], rules=rules)  # noqa: E731
    result = FindingsResult(root=str(root), status="ok", tools=[ran("srcly-reachability", dead, ["unused-export"]), ran("tsc", typed, None)], findings=[])
    view = Projection(root, result, None, frozenset({str(dead), str(typed)}))
    bug, unused = view.cells(level="bug"), view.cells(level="dead")
    assert bug["na"] == {"js": "No checker of bug-level rules for .js files", "js/a.js": "No checker of bug-level rules for .js files"}
    assert "js" not in unused["na"] and set(unused["na"]) == {"ts", "ts/b.ts"}
    assert view.cell(level="bug", at="ts")["count"] == 0 and view.cell(at="js")["count"] == 0


def test_a_reused_scan_is_the_one_a_file_reads(tmp_path: Path, monkeypatch):
    """#1107: inner, outer, then inner again: the viewer reads the inner folder's checks."""
    from app.services.findings import jobs

    monkeypatch.setattr(jobs.FindingsJob, "run", lambda self: None)
    monkeypatch.setattr(jobs.runner, "tools_signature", lambda root: "s")
    manager, inner = jobs.FindingsJobManager(), tmp_path / "in"
    first = manager.start(inner, "f")
    outer = manager.start(tmp_path, "f")
    assert manager.for_file(inner / "a.ts") is outer
    assert manager.start(inner, "f") is first and manager.for_file(inner / "a.ts") is first
    # Two tabs on one file: each reads the scan it shows. A root that does not hold the file does not count.
    assert manager.for_file(inner / "a.ts", str(tmp_path)) is outer and manager.for_file(inner / "a.ts", str(inner)) is first
    assert manager.for_file(tmp_path / "b.ts", str(inner)) is outer
