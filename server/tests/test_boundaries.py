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
    (root / "package.json").write_text('{ "name": "fixture", "dependencies": { "react": "^19.0.0", "pg": "^8.0.0" } }\n', encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def test_boundaries_find_value_paths_and_skip_types_and_server_files(tmp_path: Path):
    root = _repo(tmp_path)
    [tool] = boundaries.plan(root)
    tool_run, found = run(tool)
    assert tool_run.ok, tool_run.reason
    got = sorted((Path(f.path).relative_to(root).as_posix(), f.line, f.message) for f in found)
    assert got == [
        # One import that matches two targets is a finding for each.
        ("src/app.ts", 2, '"the app goes through no core barrel": src/app.ts:2 imports "./core" → src/core/index.ts → src/core/compile.ts, which matches src/core/compile.ts'),
        ("src/app.ts", 2, '"the app goes through no core barrel": src/app.ts:2 imports "./core" → src/core/index.ts → src/core/compile.ts, which matches src/core/index.ts'),
        ("src/core/bad.ts", 2, '"core never imports UI": src/core/bad.ts:2 imports "../ui/button" → src/ui/button.tsx, which matches src/ui/**'),
        # A layer names the files [layers] puts in it; legacy.ts (from) and tokens.ts (target) are excepted.
        ("src/core/bad.ts", 2, '"the core layer never imports the ui layer": src/core/bad.ts:2 imports "../ui/button" → src/ui/button.tsx, which matches layer:ui'),
        ("src/core/legacy.ts", 2, '"core never imports UI": src/core/legacy.ts:2 imports "../ui/button" → src/ui/button.tsx, which matches src/ui/**'),
        ("src/core/registry.ts", 1, '"headless entries never load React": src/headless.ts reaches react: headless.ts → core/compile.ts → core/registry.ts:1 (react)'),
        # pg sits behind a forbidden file, and is reported too.
        # In a file whose functions say "use server", an import used outside them is followed; db.ts is not.
        ("src/core/theme.ts", 2, '"core never imports UI": src/core/theme.ts:2 imports "../ui/tokens" → src/ui/tokens.ts, which matches src/ui/**'),
        ("src/data/notes.queries.ts", 2, '"queries keep the database on the server": src/data/notes.queries.ts reaches react: notes.queries.ts:2 (react)'),
        # An import rule still sees the direct import, though only server code uses it.
        ("src/data/notes.queries.ts", 3, '"queries import no database module": src/data/notes.queries.ts:3 imports "../db" → src/db.ts, which matches src/db.ts'),
        ("src/db.ts", 1, '"jobs never touch the database": src/job.ts reaches pg: job.ts → db.ts:1 (pg)'),
        ("src/db.ts", 1, '"jobs reach no misspelled package": src/job.ts reaches pg: job.ts → db.ts:1 (pg)'),
        ("src/job.ts", 2, '"jobs never touch the database": src/job.ts reaches src/db.ts: job.ts:2 ("./db" → src/db.ts)'),
        # A worker URL kept in a variable is followed too.
        ("src/worker-host.ts", 4, '"the host starts no table worker": src/worker-host.ts reaches src/workers/table.worker.ts: worker-host.ts:4 ("./workers/table.worker.ts" → src/workers/table.worker.ts)'),
        ("src/workers/chart.worker.ts", 1, '"headless entries never load React": src/worker-host.ts reaches react: worker-host.ts → workers/chart.worker.ts:1 (react)'),
    ]
    # "~/missing" could lead anywhere: the rule names the file it could not check, never calls it clean.
    assert set(tool_run.unchecked) == {"boundary"}
    assert '"unknown stays unknown"' in tool_run.unchecked["boundary"]
    assert 'src/unknown.ts:2 imports "~/missing"' in tool_run.unchecked["boundary"]
    assert "headless entries" not in tool_run.unchecked["boundary"]
    # A target nothing matches, imports or declares would read as clean: the rule names it.
    assert '"jobs reach no misspelled package": pgg matches no file' in tool_run.unchecked["boundary"]

    # A scan of a subfolder lists what the repo's rules find in it.
    [sub] = boundaries.plan(root / "src" / "core")
    assert [Path(f.path).name for f in run(sub)[1]] == ["bad.ts", "bad.ts", "legacy.ts", "registry.ts", "theme.ts"]
    # Its result reads the whole repo, so an edit outside the folder must change its cache key.
    before = sub.signature()
    (root / "src" / "job.ts").write_text("export const run = () => 1;\n", encoding="utf-8")
    assert sub.signature() != before

    # A layer [layers] does not have drops the rule and names it, never reads as clean.
    (root / "srcly.toml").write_text('[layers]\nui = ["src/ui/**"]\n[boundaries]\n"x" = { from = ["layer:core"], import = ["layer:ui"] }\n', encoding="utf-8")
    [tool] = boundaries.plan(root)
    tool_run, found = run(tool)
    assert found == []
    assert tool_run.unchecked["boundary"] == 'srcly.toml [boundaries] "x" names layer:core, but [layers] has no such layer'

    # No [boundaries] table: no tool, so no finding and no change for the project.
    (root / "srcly.toml").write_text('[layers]\nui = ["src/ui/**"]\n', encoding="utf-8")
    assert boundaries.plan(root) == []
