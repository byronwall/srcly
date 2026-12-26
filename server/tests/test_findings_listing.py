import json
import re
from pathlib import Path

from app.run import main
from app.services.findings import listing
from app.services.findings.astgrep import rule_ids
from app.services.findings.duplicate_types import DuplicateTypeTool
from app.services.findings.runner import run_tools
from app.services.findings.tools import MissingTool

DOC = "{ id: string; title: string; createdAt: string }"


def test_findings_lists_one_rule_with_a_count_and_never_reads_a_failed_checker_as_zero(tmp_path: Path, capsys):
    root = tmp_path.resolve()
    (root / "api.ts").write_text(f"export type Doc = {DOC};\n", encoding="utf-8")
    (root / "view.ts").write_text(f"const x: any = 1;\ntype Doc = {DOC};\n", encoding="utf-8")

    main(["findings", str(root), "--rule", "duplicate-type", "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 1
    assert [(f["path"], f["line"], f["rule"]) for f in payload["findings"]] == [("view.ts", 2, "duplicate-type")]

    main(["findings", str(root), "--rule", "duplicate-type"])
    out = capsys.readouterr().out
    assert out.startswith("view.ts:2 duplicate-type [style, medium] `Doc` copies")
    assert "duplicate-type: 1\n" in out

    # --summary: the counts with no finding lines. A ruff code is not "misspelled"; an unknown word is.
    main(["findings", str(root), "--summary", "--rule", "duplicate-type", "--rule", "F401", "--rule", "duplicat-type"])
    out = capsys.readouterr().out
    assert out.startswith("duplicate-type: 1\nF401: N/A (")
    assert "not a known rule: duplicat-type." in out
    # `boundary` without a [boundaries] table is known: its row says what it lacks, not "check the spelling".
    main(["findings", str(root), "--summary", "--rule", "boundary"])
    out = capsys.readouterr().out
    assert out.startswith("boundary: N/A (no [boundaries] table in srcly.toml")
    assert "not a known rule" not in out

    # The project's eslint cannot run: srcly's own rule still has a count, an eslint rule does not.
    tools = [DuplicateTypeTool(root), MissingTool("eslint", "eslint", "eslint", root, (".ts",), "eslint is not installed")]
    got = listing.build(root, run_tools(root, tools), tools, ["duplicate-type", "no-debugger"])
    assert [(r["rule"], r["count"]) for r in got["rules"]] == [("duplicate-type", 1), ("no-debugger", None)]
    assert got["count"] is None
    assert "no-debugger: N/A (eslint failed: eslint is not installed" in listing.render(got)

    # The rule's own checker failed: N/A, not 0.
    broken = MissingTool("srcly-dup-types", "srcly-dup-types", "srcly duplicate types", root, (".ts",), "timed out")
    broken.rules = DuplicateTypeTool.rules
    assert "duplicate-type: N/A (srcly duplicate types failed: timed out" in listing.render(listing.build(root, run_tools(root, [broken]), [broken], ["duplicate-type"]))

    # An ast-grep id may also be an eslint rule's name: a failed eslint blocks it. A trailing comment is not part of the id.
    (root / "pack.yml").write_text('id: no-debugger # ours\nlanguage: typescript\n', encoding="utf-8")
    assert rule_ids([root / "pack.yml"]) == ("no-debugger",)
    pack = MissingTool("ast-grep", "ast-grep", "ast-grep", root, (".ts",), "")
    pack.rules = ("no-debugger",)
    pack.check = lambda: ([], [str(root / "view.ts")])
    both = [pack, tools[1]]
    assert listing.build(root, run_tools(root, both), both, ["no-debugger"])["count"] is None
    # #491: the same for an id that is a ruff code: a failed ruff blocks it.
    pack.rules = ("F401",)
    ruff = MissingTool("ruff", "ruff", "ruff", root, (".py",), "ruff crashed")
    assert listing.build(root, run_tools(root, [pack, ruff]), [pack, ruff], ["F401"])["rules"][0]["status"] == "partial"

    # A tsconfig without tsc: its rules are N/A, srcly's own rule is not, and the total is
    # the partial count of the checkers that ran, with the part that did not run named.
    (root / "tsconfig.json").write_text("{}", encoding="utf-8")
    main(["findings", str(root), "--rule", "TS2322", "--rule", "duplicate-type", "--format", "json"])
    got = json.loads(capsys.readouterr().out)
    assert [(r["rule"], r["count"], r["partial"]) for r in got["rules"]] == [("TS2322", None, False), ("duplicate-type", 1, False)]
    assert "no node_modules/.bin/tsc" in got["rules"][0]["reason"]
    assert (got["count"], got["partial"], got["found"]) == (None, True, 1)
    main(["findings", str(root), "--summary"])
    out = capsys.readouterr().out
    assert "TS2322" not in out.split("Total")[0]
    # #722: a script that matches `Total: <number>` (or `<rule>: <number>`) must not read a partial count as complete.
    assert not re.search(r"^Total: \d", out, re.M)
    total = next(line for line in out.splitlines() if line.startswith("Total"))
    assert total.startswith("Total (partial): 2 (from the checkers that ran; not counted: ") and "tsc (tsconfig.json) not run" in total
    # The tsc that cannot run is planned as skipped, so the code viewer reads the file's count as a lower bound (X7).
    from app.services.findings import overlay
    from app.services.findings.runner import plan_tools

    planned = plan_tools(root)
    shown = overlay.file_findings(str(root / "view.ts"), run_tools(root, planned))
    assert shown["status"] == "partial" and shown["findings"] and "tsc (tsconfig.json) not run: no node_modules/.bin/tsc" in shown["reason"]

    # ruff says which rules its settings turn on: one it has on and found nothing for is 0 (srcly's defaults
    # select B), one it has off is N/A, never 0.
    (root / "ok.py").write_text("x = 1\n", encoding="utf-8")
    main(["findings", str(root), "--rule", "B006", "--rule", "D100"])
    out = capsys.readouterr().out
    assert "B006: 0" in out and "D100: N/A (D100 is off for this file in ruff" in out

    # A checker that found no file to check says nothing about the code.
    (root / "api.ts").unlink()
    (root / "view.ts").unlink()
    empty = [DuplicateTypeTool(root)]
    for rules in (["duplicate-type"], ["F401"], []):
        assert listing.build(root, run_tools(root, empty), empty, rules)["count"] is None


def test_findings_rank_by_stakes_then_confidence_and_the_act_first_list_keeps_room_for_dead_code():
    from app.services.findings import stakes

    def row(path, rule, confidence="medium"):
        return {"path": path, "line": 1, "column": 1, "rule": rule, "confidence": confidence,
                "stakes": stakes.level(rule), "pushed_down": stakes.pushed_down(path)}

    rows = [
        row("src/a.ts", "non-null-chain"),
        row("src/a.ts", "unused-export", "low"),
        row("src/a.test.ts", "untested-property-target"),
        row("docs/x.py", "B023"),
        row("src/b.ts", "unused-export", "high"),
        row(".claude/skills/s.js", "silent-catch-effect"),
        row("src/z.ts", "unreachable-file", "high"),
        row("src/c.ts", "TS2322"),
        row("src/d.ts", "untested-property-target"),
    ]
    ranked = sorted(rows, key=stakes.rank_key)
    assert [(r["path"], r["rule"]) for r in ranked] == [
        # bug: srcly's own rule before a project tool's; dead: high, a dead file before an export, then low.
        ("src/d.ts", "untested-property-target"),
        ("src/c.ts", "TS2322"),
        ("src/z.ts", "unreachable-file"),
        ("src/b.ts", "unused-export"),
        ("src/a.ts", "unused-export"),
        ("src/a.ts", "non-null-chain"),
        # Tests, docs/ and .claude/ last, whatever their stakes.
        ("src/a.test.ts", "untested-property-target"),
        (".claude/skills/s.js", "silent-catch-effect"),
        ("docs/x.py", "B023"),
    ]
    assert [r["pushed_down"] for r in ranked[-3:]] == ["test", ".claude/", "docs/"]

    # Many bugs do not fill the list: dead code keeps half of it, and a short level hands its places on.
    many = sorted([row(f"src/p{i}.ts", "untested-property-target") for i in range(6)] + rows, key=stakes.rank_key)
    top = stakes.act_first(many, 4)
    assert [r["rule"] for r in top] == ["untested-property-target", "untested-property-target", "unreachable-file", "unused-export"]
    assert [r["stakes"] for r in stakes.act_first(ranked, 5)] == ["bug", "bug", "dead", "dead", "dead"]

    # One rule takes at most `cap` places: 121 boundary hits took 10 of 10 on explorEDA (TASK-0139).
    flood = sorted([row(f"src/b{i}.ts", "boundary") for i in range(12)] + rows, key=stakes.rank_key)
    top = stakes.act_first(flood, 6, cap=2)
    assert [r["rule"] for r in top].count("boundary") == 2
    assert [r["rule"] for r in top] == ["boundary", "boundary", "untested-property-target", "unreachable-file", "unused-export", "unused-export"]
    picked = listing.pick(flood, 6, cap=2)
    assert picked["more"]["boundary"] == 10 and "Capped at 2 per rule: boundary 2 of 12." in listing.more_lines(picked, len(flood))

    # One file's list (`srcly explain --at`) names every rule in it, even past `n`.
    named = listing.spread(flood, 3)
    assert {r["rule"] for r in named} == {r["rule"] for r in flood} and named == [r for r in flood if r in named]


def test_a_findings_own_stakes_rank_it_above_its_rules_level(tmp_path):
    from app.services.findings import stakes
    from app.services.findings.model import Finding

    def finding(name, rule, own=None):
        return Finding(path=str(tmp_path / name), line=1, end_line=1, column=1, rule=rule, message="m",
                       severity="warning", tool="t", stakes=own)

    rows = listing.ranked(tmp_path, [finding("a.ts", "import-cycle"), finding("b.ts", "unused-export"), finding("c.ts", "import-cycle", "bug")])
    assert [(r["path"], r["stakes"]) for r in rows] == [("c.ts", "bug"), ("b.ts", "dead"), ("a.ts", "style")]
    assert stakes.level("import-cycle") == "style"


def test_the_report_section_names_the_checkers_that_did_not_run(tmp_path):
    from app.services.findings.model import Finding, FindingsResult, ToolRun

    def run(id, **kw):
        return ToolRun(id=id, tool=id, label=id, source="srcly defaults", root=str(tmp_path), extensions=[".ts"], **kw)

    found = Finding(path=str(tmp_path / "a.ts"), line=3, end_line=3, column=1, rule="explicit-any", message="m", severity="warning", tool="srcly-ts")
    result = FindingsResult(root=str(tmp_path), status="ok", tools=[run("srcly-ts"), run("srcly-boundaries", status="na", reason="timed out after 120s")], findings=[found])
    text = listing.report_section(listing.ranked(tmp_path, result.findings), result)
    # 1 finding is what the checkers that ran found, not the repo's count.
    assert "1 findings from the checkers that ran (1 not checked, below)" in text
    assert "Not checked: srcly-boundaries: timed out after 120s" in text and "| explicit-any | `a.ts:3` |" in text
    assert "Not checked: untested-property-target: not run by `srcly report`" in text
    assert "`srcly findings --all` lists every finding" in text or "Capped" not in text

    # A folder no checker reads (docs only) is not "every checker passed" (TASK-0139 X9).
    docs = FindingsResult(root=str(tmp_path), status="ok", tools=[run("srcly-ts", files=[])], findings=[])
    text = listing.report_section([], docs)
    assert "No rule findings from the checkers that ran." in text and "Not checked: no checker read a file here" in text


def test_a_rule_that_could_not_finish_never_reads_as_a_clean_count(tmp_path):
    """#791, #491: every surface (CLI rows, report, the app's tool summary and file counts) carries the run status."""
    import os

    from app.services.findings import overlay
    from app.services.findings.builtin_ts import BuiltinTsTool
    from app.services.findings.model import Finding, FindingsResult, ToolRun

    root = tmp_path.resolve()

    def run(id, **kw):
        return ToolRun(id=id, tool=id, label=id, source="srcly defaults", root=str(root), extensions=[".ts"], **kw)

    rows = [
        Finding(path=str(root / f"f{i}.ts"), line=1, end_line=1, column=1, rule="explicit-any", message="m", severity="warning", tool="srcly-ts")
        for i in range(30)
    ]
    boundary = run("srcly-boundaries", unchecked={"boundary": "`boundary` could not finish: the import graph timed out"})
    result = FindingsResult(root=str(root), status="ok", tools=[run("srcly-ts"), boundary], findings=rows)

    # The app's view of the tool keeps what it could not check, and its status.
    summary = boundary.summary()
    assert summary["outcome"] == "ran" and summary["unchecked"] == {"boundary": "`boundary` could not finish: the import graph timed out"}
    from app.models import FindingsTool

    assert FindingsTool(**summary).unchecked == summary["unchecked"]

    # The report names it, and its follow-up command names the root, so it works from any folder (#845).
    text = listing.report_section(listing.ranked(root, result.findings), result)
    assert "Not checked: srcly-boundaries: `boundary` could not finish" in text
    assert f"`srcly findings {root} --all` lists every finding" in text

    # A file the checker could not read: N/A in the app, and the rule's count is not a number (#491).
    (root / "ok.ts").write_text("const x: any = 1;\n", encoding="utf-8")
    locked = root / "locked.ts"
    locked.write_text("const y: any = 1;\n", encoding="utf-8")
    locked.chmod(0)
    try:
        if os.access(locked, os.R_OK):
            return  # root can read anything
        tool = BuiltinTsTool(root)
        ran = run_tools(root, [tool])
        got = listing.build(root, ran, [tool], ["explicit-any"])
    finally:
        locked.chmod(0o644)
    row = got["rules"][0]
    assert (row["count"], row["status"], row["found"]) == (None, "partial", 1)
    assert "could not check 1 file: locked.ts (permission denied)" in row["reason"]
    assert overlay.file_counts(str(locked), ran)[:2] == (None, None) and "permission denied" in overlay.file_counts(str(locked), ran)[2]
    assert overlay.file_counts(str(root / "ok.ts"), ran)[0] == 1


def test_an_eslint_parse_error_leaves_that_file_unchecked(tmp_path):
    """#491: ESLint reports `no-debugger` in one file and a fatal parse error in another: the count is partial."""
    from app.services.findings.typescript import parse_eslint

    a, b = str(tmp_path / "a.ts"), str(tmp_path / "b.ts")
    out = json.dumps([
        {"filePath": a, "messages": [{"ruleId": "no-debugger", "line": 2, "message": "Unexpected 'debugger'.", "severity": 2}]},
        {"filePath": b, "messages": [{"ruleId": None, "fatal": True, "line": 7, "message": "Parsing error", "severity": 2}]},
    ])
    _findings, files, unread, hidden = parse_eslint(out, "eslint")
    assert files == [a, b] and unread == {b: "parse error at line 7"} and hidden == {}


def test_an_ast_grep_rule_with_no_file_in_its_language_is_not_a_clean_zero(tmp_path, in_process):
    """#491: a mixed-language pack; the Python rule checked no file, so its count is N/A, not 0 from the TS files."""
    from app.services.findings.astgrep import AstGrepTool

    root = tmp_path.resolve()
    rules = root / ".srcly" / "rules"
    rules.mkdir(parents=True)
    (rules / "ts.yml").write_text("id: no-ts-thing\nlanguage: typescript\nrule:\n  pattern: thing()\n", encoding="utf-8")
    (rules / "py.yml").write_text('"id": no-py-thing\nlanguage: python\nrule:\n  pattern: thing()\n', encoding="utf-8")
    (root / "a.ts").write_text("export const x = 1;\n", encoding="utf-8")
    tool = AstGrepTool(root, Path("/bin/true"), rules)
    assert tool.rules == ("no-py-thing", "no-ts-thing")  # a quoted `"id":` key is read too
    tool.check = lambda: (setattr(tool, "idle", ["no-py-thing"]) or ([], [str(root / "a.ts")]))
    got = listing.build(root, run_tools(root, [tool]), [tool], ["no-py-thing", "no-ts-thing"])
    assert [(r["rule"], r["count"], r["status"]) for r in got["rules"]] == [("no-py-thing", None, "not-applicable"), ("no-ts-thing", 0, "ran")]
    assert got["count"] == 0  # the total counts what ran


def test_a_tsc_project_error_is_kept_when_tsc_also_checked_files(tmp_path, monkeypatch):
    """#491: `error TS6053` (a `files` entry is missing) with listed files used to vanish."""
    from app.services.findings import typescript
    from app.services.findings.tools import ProcessOutput

    root = tmp_path.resolve()
    config = root / "tsconfig.json"
    config.write_text('{"files": ["a.ts", "gone.ts"]}', encoding="utf-8")
    (root / "a.ts").write_text("export const x = 1;\n", encoding="utf-8")
    out = f"error TS6053: File '{root}/gone.ts' not found.\n{root}/a.ts\n"
    monkeypatch.setattr(typescript, "run_process", lambda *a, **k: ProcessOutput(2, out, ""))
    tool = typescript.TscTool(root, config, Path("/bin/true"), root, False)
    findings, files = tool.check()
    assert files == [str(root / "a.ts")]
    assert [(f.rule, f.path) for f in findings] == [("TS6053", str(config))]


def test_a_mistyped_tsc_code_after_a_clean_tsc_is_no_clean_zero(tmp_path):
    """#491: `TS23222` is no TypeScript diagnostic, so a clean tsc says nothing about it; `TS2322` is a real 0."""
    from app.services.findings.model import FindingsResult
    from app.services.findings.tools import Tool, run

    root = tmp_path.resolve()
    (root / "a.ts").write_text("export const a = 1;\n", encoding="utf-8")
    tsc = Tool(id="tsc:tsconfig.json", tool="tsc", label="tsc", source="project", root=root, extensions=(".ts",), timeout=10)
    tsc.check = lambda: ([], [str(root / "a.ts")])
    tool_run, _ = run(tsc)
    got = listing.build(root, FindingsResult(root=str(root), status="ok", tools=[tool_run], findings=[]), [tsc], ["TS2322", "TS23222"])
    assert [(r["rule"], r["count"], r["status"]) for r in got["rules"]] == [("TS2322", 0, "ran"), ("TS23222", None, "unknown")]
    assert "not a TypeScript diagnostic code" in got["rules"][1]["reason"]
    assert got["unknown_rules"] == ["TS23222"]
