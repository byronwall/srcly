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
            "py/kit/alpha.py",
            2,
            "2 files import each other in a cycle: py/kit/alpha.py → py/kit/beta.py → py/kit/alpha.py. "
            'Removing this import of "kit" breaks it. Files: py/kit/alpha.py, py/kit/beta.py.',
        ),
        (
            "py/shapes/area.py",
            3,
            "2 files import each other in a cycle: py/shapes/area.py → py/shapes/units.py → py/shapes/area.py. "
            'Removing this import of "shapes.units" breaks it. Files: py/shapes/area.py, py/shapes/units.py.',
        ),
        (
            # One statement loads three files of the cycle; removing it beats any single pair.
            "py/shop/cart.py",
            2,
            "4 files import each other in a cycle: py/shop/cart.py → py/shop/__init__.py → py/shop/cart.py. "
            'Removing this import of "shop" breaks it. Files: py/shop/__init__.py, py/shop/cart.py, py/shop/pricing.py, py/shop/tax.py.',
        ),
        (
            "py/tools/__init__.py",
            3,
            "2 files import each other in a cycle: py/tools/__init__.py → py/tools/paint.py → py/tools/__init__.py. "
            'Removing this import of "tools.paint" breaks it. Files: py/tools/__init__.py, py/tools/paint.py.',
        ),
        (
            "src/a.ts",
            2,
            "3 files import each other in a cycle: src/a.ts → src/b.ts → src/a.ts. "
            'Removing this import of "./b" (and the one on line 3) breaks it. Files: src/a.ts, src/b.ts, src/c.ts.',
        ),
        (
            "src/app-shell.ts",
            1,
            "2 files import each other in a cycle: src/app-shell.ts → src/boot.ts → src/app-shell.ts. "
            'Removing this import of "./boot" breaks it. Files: src/app-shell.ts, src/boot.ts.',
        ),
        (
            "src/board.ts",
            2,
            "3 files import each other in a cycle: src/board.ts → src/panel/index.ts → src/panel/chart.ts → src/board.ts. "
            'Removing this import of "./panel" breaks it. Files: src/board.ts, src/panel/chart.ts, src/panel/index.ts.',
        ),
    ]
    # A test file is left out, so it is not listed as checked either.
    assert not any(p.endswith(".test.ts") for p in tool_run.files)
    # A folder scan lists what the repo scan lists inside it.
    assert [Path(f.path).name for f in run(import_cycles.ImportCycleTool(repo / "src"))[1]] == ["a.ts", "app-shell.ts", "board.ts"]
