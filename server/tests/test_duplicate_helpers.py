"""The ``duplicate-helper`` rule on ``rule_fixtures/duplicate_helpers``: each file's comment says what the rule must do."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from app.services.findings import duplicate_helpers
from app.services.findings.tools import run

FIXTURE = Path(__file__).parent / "rule_fixtures" / "duplicate_helpers"


def test_a_helper_copied_into_three_files_names_the_copy_that_differs():
    files = sorted(p.relative_to(FIXTURE).as_posix() for p in FIXTURE.rglob("*.ts"))
    found, checked = duplicate_helpers.check_files(FIXTURE.resolve(), files, "t", float("inf"))
    assert len(checked) == 3  # the test file is skipped
    assert [(Path(f.path).name, f.line, f.message) for f in found] == [
        (
            "admin.ts",
            2,
            "`formatBytes` is declared in 3 files. 2 have the same body (src/archive.ts:2, src/uploads.ts:2); "
            "this copy differs. Check which is right, then keep one and import it.",
        )
    ]


def test_a_folder_scan_counts_copies_outside_the_folder(tmp_path: Path):
    repo = tmp_path.resolve() / "repo"
    shutil.copytree(FIXTURE, repo)
    (repo / "src" / "admin").mkdir()
    (repo / "src" / "admin.ts").rename(repo / "src" / "admin" / "admin.ts")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    tool_run, found = run(duplicate_helpers.DuplicateHelperTool(repo / "src" / "admin"))
    assert tool_run.ok, tool_run.reason
    assert [(Path(f.path).name, f.line) for f in found] == [("admin.ts", 2)]
    assert "(src/archive.ts:2, src/uploads.ts:2)" in found[0].message


def test_string_text_counts_exactly_and_template_code_is_code():
    def body(code: str) -> str:
        return duplicate_helpers.helpers("a.ts", f"export function formatBytes(n: number) {{ {code} }}".encode())[0].body

    # Text is output: a space, a second space, an entity's `;` each change it.
    assert body("return `${n} B`;") != body("return `${n}B`;")
    assert body("return `${n}  B`;") != body("return `${n} B`;")
    assert body('return String(n).replace(/&/g, "&amp;");') != body('return String(n).replace(/&/g, "&amp");')
    # Code inside ${...} is code: its spacing does not count.
    assert body("return `${n / 1024} KB`;") == body("return `${n/1024} KB`")


def test_only_what_runs_counts():
    def body(code: str) -> str:
        return duplicate_helpers.helpers("a.ts", code.encode())[0].body

    same = [
        # A trailing comma (srcly's locationForNode, spanOf).
        ("function fooBar(a){ return { x: a, y: 1 }; }", "function fooBar(a){ return {\n x: a,\n y: 1,\n }; }"),
        # `=> e` is `{ return e }` (srcly's baseName, sameSpan, spanKey).
        ("const fooBar = (a: string) => a.slice(1);", "function fooBar(a: string): string { return a.slice(1); }"),
        # Types in the body (srcly's countBy).
        ("function fooBar(v: string[]) { return v.reduce((acc, x) => acc, {}); }",
         "function fooBar(v: string[]) { return v.reduce((acc: Record<string, number>, x) => acc, {} as Record<string, number>); }"),
        # Locals by position (explorEDA's toLinear, Visual Notes' addDays), braces and parentheses.
        ("function fooBar(a) { const next = a + 1; if (a) return next; for (const k of a) g(k); return a.map(x => ({ x })); }",
         "function fooBar(b) { const result = b + 1; if (b) { return result; } for (const j of b) { g(j); } return b.map((y) => { return { x: y }; }); }"),
    ]
    for a, b in same:
        assert body(a) == body(b), (a, b)
    differ = [
        # A shorthand property keeps its key.
        ("function fooBar(a){ const next = a; return { next }; }", "function fooBar(a){ const result = a; return { result }; }"),
        # `[a,,]` has 2 items, `[a,]` has 1.
        ("function fooBar(a){ return [a,,]; }", "function fooBar(a){ return [a,]; }"),
        ("function fooBar(a){ if (a) x(); else y(); }", "function fooBar(a){ if (a) { x(); y(); } }"),
        # A module-level name is not a local.
        ("function fooBar(a){ return g(a); }", "function fooBar(a){ return h(a); }"),
    ]
    for a, b in differ:
        assert body(a) != body(b), (a, b)
