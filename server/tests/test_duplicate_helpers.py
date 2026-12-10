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


def test_a_space_inside_a_string_is_part_of_the_body():
    spaced, tight = (duplicate_helpers.helpers("a.ts", f"export function formatBytes(n: number) {{ return `${{n}}{gap}B`; }}".encode())[0] for gap in (" ", ""))
    assert spaced.body != tight.body
