"""The ``boundary`` rule on ``rule_fixtures/boundaries``: each file's comment says what the rule must do."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from app.services.findings import boundaries
from app.services.findings.tools import run

FIXTURE = Path(__file__).parent / "rule_fixtures" / "boundaries"


def _repo(tmp_path: Path) -> Path:
    root = tmp_path.resolve() / "repo"
    shutil.copytree(FIXTURE, root)
    # Kept out of the fixture folder: a package.json there would make server/ read as a TypeScript root.
    (root / "package.json").write_text('{ "name": "fixture", "dependencies": { "react": "^19.0.0" } }\n', encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def test_boundaries_find_value_paths_and_skip_types_and_server_files(tmp_path: Path):
    root = _repo(tmp_path)
    [tool] = boundaries.plan(root)
    tool_run, found = run(tool)
    assert tool_run.ok, tool_run.reason
    got = sorted((Path(f.path).relative_to(root).as_posix(), f.line, f.message) for f in found)
    assert got == [
        (
            "src/lib/bad.ts",
            2,
            '"lib never imports UI": src/lib/bad.ts:2 imports "../ui/button" → src/ui/button.tsx, which matches src/ui/**',
        ),
        (
            "src/lib/registry.ts",
            1,
            '"headless entries never load React": src/headless.ts reaches react: '
            "headless.ts → lib/compile.ts → lib/registry.ts:1 (react)",
        ),
    ]
    # "~/missing" could lead anywhere: the rule names the file it could not check, never calls it clean.
    assert set(tool_run.unchecked) == {"boundary"}
    assert '"unknown stays unknown"' in tool_run.unchecked["boundary"]
    assert 'src/unknown.ts:2 imports "~/missing"' in tool_run.unchecked["boundary"]
    assert "headless entries" not in tool_run.unchecked["boundary"]

    # A scan of a subfolder lists what the repo's rules find in it.
    [sub] = boundaries.plan(root / "src" / "lib")
    assert [Path(f.path).name for f in run(sub)[1]] == ["bad.ts", "registry.ts"]

    # No [boundaries] table: no tool, so no finding and no change for the project.
    (root / "srcly.toml").write_text('[layers]\nui = ["src/ui/**"]\n', encoding="utf-8")
    assert boundaries.plan(root) == []
