"""The ``import-cycle`` rule on ``rule_fixtures/import_cycles``: each file's comment says what the rule must do."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from app.services.findings import import_cycles
from app.services.findings.tools import run

FIXTURE = Path(__file__).parent / "rule_fixtures" / "import_cycles"


def test_one_finding_per_cycle_on_the_import_that_breaks_it(tmp_path: Path):
    repo = tmp_path.resolve() / "repo"
    shutil.copytree(FIXTURE, repo)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    tool_run, found = run(import_cycles.ImportCycleTool(repo))
    assert tool_run.ok, tool_run.reason
    assert [(Path(f.path).relative_to(repo).as_posix(), f.line, f.message) for f in found] == [
        (
            "py/shapes/area.py",
            3,
            '2 files import each other in a cycle: py/shapes/area.py → py/shapes/units.py → py/shapes/area.py. '
            'Removing this import of "shapes.units" breaks it. Files: py/shapes/area.py, py/shapes/units.py.',
        ),
        (
            "src/a.ts",
            2,
            '3 files import each other in a cycle: src/a.ts → src/b.ts → src/a.ts. '
            'Removing this import of "./b" breaks it. Files: src/a.ts, src/b.ts, src/c.ts.',
        ),
    ]
    # A folder scan lists what the repo scan lists inside it.
    assert [Path(f.path).name for f in run(import_cycles.ImportCycleTool(repo / "src"))[1]] == ["a.ts"]
