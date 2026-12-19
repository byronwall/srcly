"""The ``import-cycle`` rule on ``rule_fixtures/import_cycles``: each file's comment says what the rule must do."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from app.services.findings import import_cycles, overlay
from app.services.findings.model import FindingsResult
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
            'Removing the import of "kit" at py/kit/alpha.py:2 breaks it. Files: py/kit/alpha.py, py/kit/beta.py.',
        ),
        (
            "py/shapes/area.py",
            3,
            "2 files import each other in a cycle: py/shapes/area.py → py/shapes/units.py → py/shapes/area.py. "
            'Removing the import of "shapes.units" at py/shapes/area.py:3 breaks it. Files: py/shapes/area.py, py/shapes/units.py.',
        ),
        (
            # One statement loads three files of the cycle; removing it beats any single pair.
            "py/shop/cart.py",
            2,
            "A 2-file loop inside a 4-file import cycle: py/shop/cart.py → py/shop/__init__.py → py/shop/cart.py. "
            'Removing the import of "shop" at py/shop/cart.py:2 breaks it. Files: py/shop/__init__.py, py/shop/cart.py, py/shop/pricing.py, py/shop/tax.py.',
        ),
        (
            "py/tools/__init__.py",
            3,
            "2 files import each other in a cycle: py/tools/__init__.py → py/tools/paint.py → py/tools/__init__.py. "
            'Removing the import of "tools.paint" at py/tools/__init__.py:3 breaks it. Files: py/tools/__init__.py, py/tools/paint.py.',
        ),
        (
            "src/a.ts",
            2,
            "A 2-file loop inside a 3-file import cycle: src/a.ts → src/b.ts → src/a.ts. "
            'Removing the import of "./b" at src/a.ts:2 (and the one on line 3) breaks it. '
            "It brings in b and both, which src/a.ts reads only inside functions. Files: src/a.ts, src/b.ts, src/c.ts.",
        ),
        (
            "src/app-shell.ts",
            1,
            "2 files import each other in a cycle: src/app-shell.ts → src/boot.ts → src/app-shell.ts. "
            'Removing the import of "./boot" at src/app-shell.ts:1 breaks it. '
            "It brings in ready, which src/app-shell.ts reads only inside functions. Files: src/app-shell.ts, src/boot.ts.",
        ),
        (
            # a-registry.ts comes first by path, but its one barrel statement reads DEFAULT_SIZE while the file loads.
            "src/barrel/b-panel.ts",
            1,
            "A 2-file loop inside a 3-file import cycle: src/barrel/b-panel.ts → src/barrel/a-registry.ts → src/barrel/b-panel.ts. "
            'Removing the import of "./a-registry" at src/barrel/b-panel.ts:1 breaks it. '
            "It brings in SIZE, which src/barrel/b-panel.ts reads only inside functions. "
            "Files: src/barrel/a-registry.ts, src/barrel/b-panel.ts, src/barrel/index.ts.",
        ),
        (
            "src/board.ts",
            2,
            "3 files import each other in a cycle: src/board.ts → src/panel/index.ts → src/panel/chart.ts → src/board.ts. "
            'Removing the import of "./panel" at src/board.ts:2 breaks it. '
            "It brings in table, which src/board.ts reads only inside functions. Files: src/board.ts, src/panel/chart.ts, src/panel/index.ts.",
        ),
        (
            # definition.ts comes first by path, but it reads view.ts's export while it loads: the import stays.
            "src/chart/view.ts",
            2,
            "2 files import each other in a cycle: src/chart/view.ts → src/chart/definition.ts → src/chart/view.ts. "
            'Removing the import of "./definition" at src/chart/view.ts:2 breaks it. '
            "It brings in LIMIT, which src/chart/view.ts reads only inside functions. Files: src/chart/definition.ts, src/chart/view.ts.",
        ),
        (
            "src/dexport/z-panel.ts",
            2,
            "2 files import each other in a cycle: src/dexport/z-panel.ts → src/dexport/a-setup.ts → src/dexport/z-panel.ts. "
            'Removing the import of "./a-setup" at src/dexport/z-panel.ts:2 breaks it. '
            "It brings in registry, which src/dexport/z-panel.ts reads only inside functions. "
            "Load-order risk: src/dexport/a-setup.ts reads the default export of src/dexport/z-panel.ts while it loads (line 2). "
            "If src/dexport/z-panel.ts loads first, it is not set yet: native ESM throws, and a bundle reads undefined. "
            "Files: src/dexport/a-setup.ts, src/dexport/z-panel.ts.",
        ),
        (
            # index.ts comes first by path, but its import is a re-export.
            "src/entry/project.ts",
            2,
            "2 files import each other in a cycle: src/entry/project.ts → src/entry/index.ts → src/entry/project.ts. "
            'Removing the import of "./index" at src/entry/project.ts:2 breaks it. '
            "It brings in Entry, which src/entry/project.ts reads only inside functions. Files: src/entry/index.ts, src/entry/project.ts.",
        ),
        (
            # A flag test is no entry check: register() runs while a-reader.ts loads, so value is read too early.
            "src/flag/z-provider.ts",
            1,
            "2 files import each other in a cycle: src/flag/z-provider.ts → src/flag/a-reader.ts → src/flag/z-provider.ts. "
            'Removing the import of "./a-reader" at src/flag/z-provider.ts:1 breaks it. '
            "It brings in LIMIT, which src/flag/z-provider.ts reads only inside functions. "
            "Load-order risk: src/flag/a-reader.ts reads value, a const of src/flag/z-provider.ts, while it loads (line 8). "
            "If src/flag/z-provider.ts loads first, value is not set yet: native ESM throws, and a bundle reads undefined. "
            "Files: src/flag/a-reader.ts, src/flag/z-provider.ts.",
        ),
        (
            # No one import breaks it without one the definition reads while it loads: move the names both files import.
            "src/gauge/Gauge.ts",
            2,
            "A 2-file loop inside a 3-file import cycle: src/gauge/Gauge.ts → src/gauge/definition.ts → src/gauge/Gauge.ts. "
            "Moving MAX_STEPS and MIN_STEPS out of src/gauge/definition.ts to a file of their own breaks it: "
            "2 files import them back (src/gauge/Gauge.ts:2, src/gauge/GaugePanel.ts:1), and read them only inside functions. "
            "Files: src/gauge/Gauge.ts, src/gauge/GaugePanel.ts, src/gauge/definition.ts.",
        ),
        (
            # The read sits under an entry-point check, so it never runs while z-provider.ts waits on this file.
            "src/guard/a-reader.ts",
            4,
            "2 files import each other in a cycle: src/guard/a-reader.ts → src/guard/z-provider.ts → src/guard/a-reader.ts. "
            'Removing the import of "./z-provider" at src/guard/a-reader.ts:4 breaks it. '
            "It brings in value, which src/guard/a-reader.ts reads only inside functions. "
            "Files: src/guard/a-reader.ts, src/guard/z-provider.ts.",
        ),
        (
            "src/helper/z-panel.ts",
            1,
            "2 files import each other in a cycle: src/helper/z-panel.ts → src/helper/a-registry.ts → src/helper/z-panel.ts. "
            'Removing the import of "./a-registry" at src/helper/z-panel.ts:1 breaks it. '
            "It brings in registry, which src/helper/z-panel.ts reads only inside functions. "
            "Load-order risk: src/helper/a-registry.ts reads Panel, a const of src/helper/z-panel.ts, while it loads (line 4). "
            "If src/helper/z-panel.ts loads first, Panel is not set yet: native ESM throws, and a bundle reads undefined. "
            "Files: src/helper/a-registry.ts, src/helper/z-panel.ts.",
        ),
        (
            "src/hub/alpha.ts",
            3,
            "A 2-file loop inside a 5-file import cycle: src/hub/alpha.ts → src/hub/beta.ts → src/hub/alpha.ts. "
            "Moving BETA out of src/hub/beta.ts to a file of its own breaks it: "
            "2 files import it back (src/hub/alpha.ts:3, src/hub/gamma.ts:1), and read it only inside functions. "
            "Files: src/hub/alpha.ts, src/hub/beta.ts, src/hub/delta.ts, src/hub/epsilon.ts, src/hub/gamma.ts.",
        ),
        (
            "src/iife/thing.ts",
            1,
            "2 files import each other in a cycle: src/iife/thing.ts → src/iife/def.ts → src/iife/thing.ts. "
            'Removing the import of "./def" at src/iife/thing.ts:1 breaks it. '
            "It brings in SIZE, which src/iife/thing.ts reads only inside functions. "
            "Load-order risk: src/iife/def.ts reads Thing, a const of src/iife/thing.ts, while it loads (line 5). "
            "If src/iife/thing.ts loads first, Thing is not set yet: native ESM throws, and a bundle reads undefined. "
            "Files: src/iife/def.ts, src/iife/thing.ts.",
        ),
        (
            # status.ts's import of recover.ts breaks it too, but the import against [layers] is the fault.
            "src/layers/core/rows.ts",
            3,
            "3 files import each other in a cycle: src/layers/core/rows.ts → src/layers/ui/status.ts → src/layers/ui/recover.ts → src/layers/core/rows.ts. "
            "Moving isActive out of src/layers/ui/status.ts to a file of its own breaks it: "
            "2 files import it back (src/layers/core/rows.ts:3, src/layers/ui/recover.ts:2), and read it only inside functions. "
            'src/layers/core/rows.ts ("transforms") importing src/layers/ui/status.ts ("ui") goes against [layers], which lists "ui" below "transforms". '
            "Files: src/layers/core/rows.ts, src/layers/ui/recover.ts, src/layers/ui/status.ts.",
        ),
        (
            "src/move/cells.ts",
            3,
            "A 2-file loop inside a 3-file import cycle: src/move/cells.ts → src/move/flows.ts → src/move/cells.ts. "
            'Removing the import of "./flows" at src/move/cells.ts:3 leaves 2 of them in cycles. '
            "It brings in flow, which src/move/cells.ts reads only inside functions. "
            "Files: src/move/cells.ts, src/move/flows.ts, src/move/support.ts.",
        ),
        (
            # z-entry.ts's import goes against [layers], but it also feeds a public re-export.
            "src/public/a-panel.ts",
            1,
            "2 files import each other in a cycle: src/public/a-panel.ts → src/public/z-entry.ts → src/public/a-panel.ts. "
            'Removing the import of "./z-entry" at src/public/a-panel.ts:1 breaks it. '
            "It brings in panelFactory, which src/public/a-panel.ts reads only inside functions. "
            "Files: src/public/a-panel.ts, src/public/z-entry.ts.",
        ),
        (
            # Moving BETA and BETA_EXTRA touches 2 files but 4 import statements; moving ALPHA touches 3.
            "src/split/beta.ts",
            1,
            "A 2-file loop inside a 5-file import cycle: src/split/beta.ts → src/split/alpha.ts → src/split/beta.ts. "
            "Moving ALPHA out of src/split/alpha.ts to a file of its own breaks it: "
            "3 files import it back (src/split/beta.ts:1, src/split/delta.ts:1, src/split/epsilon.ts:1), and read it only inside functions. "
            "Files: src/split/alpha.ts, src/split/beta.ts, src/split/delta.ts, src/split/epsilon.ts, src/split/gamma.ts.",
        ),
        (
            "src/tdz/widget.ts",
            2,
            "2 files import each other in a cycle: src/tdz/widget.ts → src/tdz/definition.ts → src/tdz/widget.ts. "
            'Removing the import of "./definition" at src/tdz/widget.ts:2 breaks it. '
            "It brings in SIZE, which src/tdz/widget.ts reads only inside functions. "
            "Load-order risk: src/tdz/definition.ts reads Widget, a const of src/tdz/widget.ts, while it loads (line 6). "
            "If src/tdz/widget.ts loads first, Widget is not set yet: native ESM throws, and a bundle reads undefined. "
            "Files: src/tdz/definition.ts, src/tdz/widget.ts.",
        ),
    ]
    # The loop drawn runs through the file the finding sits on, and the finding counts on every file in it.
    for f in found:
        drawn = f.message.split(": ", 1)[1].split(". ", 1)[0].split(" → ")
        assert drawn[0] == Path(f.path).relative_to(repo).as_posix()
        assert {(repo / p).as_posix() for p in drawn} <= f.files(), f.message
    # Both imports the src/a.ts cut removes get a line mark; the read a load-order risk names is a place too.
    result = FindingsResult(root=str(repo), status="ok", tools=[tool_run], findings=found)
    assert [m["line"] for m in overlay.markers_for(str(repo / "src/a.ts"), result)["finding_count"]] == [2, 3]
    [tdz] = [f for f in found if f.path.endswith("src/tdz/widget.ts")]
    assert tdz.lines(str(repo / "src/tdz/definition.ts")) == [3, 6]
    # Only the loops that read a `const` while a file loads are bugs; src/chart/ reads a hoisted `function`.
    assert {Path(f.path).relative_to(repo).as_posix(): f.stakes for f in found if f.stakes} == {
        "src/dexport/z-panel.ts": "bug",
        "src/flag/z-provider.ts": "bug",
        "src/helper/z-panel.ts": "bug",
        "src/iife/thing.ts": "bug",
        "src/tdz/widget.ts": "bug",
    }
    # A test file is left out, so it is not listed as checked either.
    assert not any(p.endswith(".test.ts") for p in tool_run.files)
    # A folder scan lists what the repo scan lists inside it.
    assert [Path(f.path).name for f in run(import_cycles.ImportCycleTool(repo / "src"))[1]] == [
        "a.ts",
        "app-shell.ts",
        "b-panel.ts",
        "board.ts",
        "view.ts",
        "z-panel.ts",
        "project.ts",
        "z-provider.ts",
        "Gauge.ts",
        "a-reader.ts",
        "z-panel.ts",
        "alpha.ts",
        "thing.ts",
        "rows.ts",
        "cells.ts",
        "a-panel.ts",
        "beta.ts",
        "widget.ts",
    ]


def test_verbatim_module_syntax_inline_type_import_closes_a_cycle(tmp_path: Path):
    """#793: under verbatimModuleSyntax `import { type A }` loads its module, so it can close a cycle."""
    repo = tmp_path.resolve() / "repo"
    repo.mkdir()
    (repo / "tsconfig.json").write_text('{ "compilerOptions": { "verbatimModuleSyntax": true } }', encoding="utf-8")
    (repo / "a.ts").write_text('import { b } from "./b";\nexport type A = number;\nexport const a = b;\n', encoding="utf-8")
    (repo / "b.ts").write_text('import { type A } from "./a";\nexport const b: A = 1;\n', encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    tool_run, found = run(import_cycles.ImportCycleTool(repo))
    assert tool_run.ok, tool_run.reason
    assert [(Path(f.path).name, f.line) for f in found] == [("b.ts", 1)]
    assert found[0].message.startswith("2 files import each other in a cycle: b.ts → a.ts → b.ts.")
