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
