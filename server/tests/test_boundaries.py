"""The ``boundary`` rule on ``rule_fixtures/boundaries``: each file's comment says what the rule must do."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from app.services.findings import boundaries, listing, overlay
from app.services.findings.model import FindingsResult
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
        # A lazy import of the barrel and an import through it are one fix: move src/core/index.ts.
        ("src/app.ts", 2, '"nothing loads the core barrel": 2 files import src/core/index.ts, which matches src/core/index.ts: src/app.ts:2, src/lazy.ts:2'),
        # One import that matches two targets is one finding: one fix.
        ("src/app.ts", 2, '"the app goes through no core barrel": src/app.ts:2 imports "./core" → src/core/index.ts → src/core/compile.ts, which matches src/core/compile.ts, src/core/index.ts'),
        # Imports of one file are one finding (move the file), on the first importer, listing every importer.
        ("src/core/bad.ts", 2, '"core never imports UI": 2 files import src/ui/button.tsx, which matches src/ui/**: src/core/bad.ts:2, src/core/legacy.ts:2'),
        # A layer names the files [layers] puts in it; legacy.ts (from) and tokens.ts (target) are excepted.
        ("src/core/bad.ts", 2, '"the core layer never imports the ui layer": src/core/bad.ts:2 imports "../ui/button" → src/ui/button.tsx, which matches layer:ui'),
        # One import line is one finding, though it names a barrel that passes two files through.
        ("src/core/barrel-user.ts", 2, '"core never imports UI": src/core/barrel-user.ts:2 imports "../ui" → src/ui/index.ts → src/ui/button.tsx, which matches src/ui/**'),
        ("src/core/barrel-user.ts", 2, '"the core layer never imports the ui layer": src/core/barrel-user.ts:2 imports "../ui" → src/ui/index.ts → src/ui/button.tsx, which matches layer:ui'),
        ("src/core/registry.ts", 1, '"headless entries never load React": src/headless.ts reaches react: headless.ts → core/compile.ts → core/registry.ts:1 (react)'),
        # In a file whose functions say "use server", an import used outside them is followed; db.ts is not.
        ("src/core/theme.ts", 2, '"core never imports UI": src/core/theme.ts:2 imports "../ui/tokens" → src/ui/tokens.ts, which matches src/ui/**'),
        ("src/data/notes.queries.ts", 2, '"queries keep the database on the server": src/data/notes.queries.ts reaches react: notes.queries.ts:2 (react)'),
        # An import rule still sees the direct import, though only server code uses it.
        ("src/data/notes.queries.ts", 3, '"queries import no database module": src/data/notes.queries.ts:3 imports "../db" → src/db.ts, which matches src/db.ts'),
        # Each import of a package is its own fix.
        ("src/db.ts", 1, '"jobs reach no misspelled package": src/job.ts reaches pg: job.ts → db.ts:1 (pg)'),
        # Imports through an allowed entry fold by the internal file to move: compile.ts and registry.ts are two
        # fixes, and entry-d.ts, which imports both, is in each. An except on the entry allows them all
        # ("entries may use the core api").
        ("src/entry-a.ts", 2, '"entries use no core internals": 3 files import src/core/compile.ts, which matches src/core/compile.ts: src/entry-a.ts:2, src/entry-c.ts:1, src/entry-d.ts:2'),
        ("src/entry-b.ts", 2, '"entries use no core internals": 2 files import src/core/registry.ts, which matches src/core/registry.ts: src/entry-b.ts:2, src/entry-d.ts:2'),
        # pg sits behind a forbidden file: the same break, cut at the import that leaves for db.ts.
        # cron.ts's import of db.ts is the same fix too.
        (
            "src/job.ts",
            2,
            '"jobs never touch the database": src/job.ts reaches pg, src/db.ts: job.ts:2 ("./db" → src/db.ts); '
            "2 files import src/db.ts: src/job.ts:2, src/jobs/cron.ts:2 (also from 1 other from file)",
        ),
        # Two packages on one line are two cuts.
        ("src/tool.py", 1, '"scripts import no json or sys": src/tool.py:1 imports json, which matches json'),
        ("src/tool.py", 1, '"scripts import no json or sys": src/tool.py:1 imports sys, which matches sys'),
        # A worker URL kept in a variable is followed too.
        ("src/worker-host.ts", 4, '"the host starts no table worker": src/worker-host.ts reaches src/workers/table.worker.ts: worker-host.ts:4 ("./workers/table.worker.ts" → src/workers/table.worker.ts)'),
        ("src/workers/chart.worker.ts", 1, '"headless entries never load React": src/worker-host.ts reaches react: worker-host.ts → workers/chart.worker.ts:1 (react)'),
    ]
    # A rule's stakes rank its findings: style unless the rule says a break is a bug (React in a headless bundle).
    # A finding counts on every importer it names: explain, finding_count and the file rail place it there.
    for f in found:
        named = {(p, int(n)) for p, n in re.findall(r"([\w./-]+\.\w+):(\d+)", f.message)}
        at = {(Path(s["path"]).relative_to(root).as_posix(), s["line"]) for s in [{"path": f.path, "line": f.line}, *f.sites]}
        assert all(any(a.endswith(p) and n == line for a, line in at) for p, n in named), f.message
        assert all(f.on(s["path"]).line == s["line"] for s in f.sites if (s["path"], s["line"]) != (f.path, f.line))
    # The tree's finding_count and the file API count each finding on every file its message names.
    result = FindingsResult(root=str(root), status="ok", tools=[tool_run], findings=found)
    for rel in ("src/core/legacy.ts", "src/lazy.ts"):
        path = str(root / rel)
        named = [f for f in found if re.search(rf"(?<![\w/]){re.escape(rel)}:\d", f.message) or f.path == path]
        tree = overlay.apply_to_tree({"type": "folder", "children": [{"type": "file", "path": path}]}, result)
        assert tree["children"][0]["metrics"]["finding_count"] == len(named) > 0, rel
        assert sorted(x["message"] for x in overlay.file_findings(path, result)["findings"]) == sorted(f.message for f in named)
    assert {f.message.split('"')[1]: f.stakes for f in found}["headless entries never load React"] == "bug"
    assert {f.stakes for f in found if not f.message.startswith('"headless')} == {"style"}

    # "~/missing" could lead anywhere: the rule names the file it could not check, never calls it clean.
    assert set(tool_run.unchecked) == {"boundary"}
    assert '"unknown stays unknown"' in tool_run.unchecked["boundary"]
    assert 'src/unknown.ts:2 imports "~/missing"' in tool_run.unchecked["boundary"]
    assert "headless entries" not in tool_run.unchecked["boundary"]
    # A target nothing matches, imports or declares would read as clean: the rule names it. Its other
    # targets ran, so it is a note, not a gap in the count; a path is no package, so it says no package.json.
    assert "misspelled" not in tool_run.unchecked["boundary"]
    assert listing.not_checked(FindingsResult(root=str(root), status="ok", tools=[tool_run], findings=[]))[0].startswith('srcly boundaries: "')
    report = listing.report_section([], FindingsResult(root=str(root), status="ok", tools=[tool_run], findings=[]))
    assert 'Note on boundary: "jobs reach no misspelled package": src/nope/** matches no file' in report
    assert tool_run.notes == {
        "boundary": '"jobs reach no misspelled package": src/nope/** matches no file; '
        "pgg is imported by no file and declared in no package.json, so those targets check nothing"
    }

    # A scan of a subfolder lists what the repo's rules find in it.
    [sub] = boundaries.plan(root / "src" / "core")
    assert [Path(f.path).name for f in run(sub)[1]] == ["bad.ts", "bad.ts", "barrel-user.ts", "barrel-user.ts", "registry.ts", "theme.ts"]
    # A folded finding sits on an importer the scan shows.
    [jobs] = boundaries.plan(root / "src" / "jobs")
    assert [(Path(f.path).name, f.line) for f in run(jobs)[1]] == [("cron.ts", 2)]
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

    # Stakes other than bug or style drop the rule and name it.
    (root / "srcly.toml").write_text('[boundaries]\n"y" = { from = ["src/app.ts"], import = ["react"], stakes = "high" }\n', encoding="utf-8")
    [tool] = boundaries.plan(root)
    assert run(tool)[0].unchecked["boundary"] == 'srcly.toml [boundaries] "y" stakes must be "bug" or "style", not \'high\''

    # No [boundaries] table: no tool, so no finding and no change for the project.
    (root / "srcly.toml").write_text('[layers]\nui = ["src/ui/**"]\n', encoding="utf-8")
    assert boundaries.plan(root) == []


def test_one_written_import_is_one_finding_and_a_folded_reach_names_what_its_path_proves(tmp_path: Path):
    """#794: X12, a specifier match and a file match on one import line are one fix; X13, the shown path's targets."""
    root = tmp_path.resolve() / "repo"
    files = {
        "package.json": '{ "name": "root", "private": true }',
        "pnpm-workspace.yaml": "packages:\n  - packages/*\n  - apps/*\n",
        "packages/pkg/package.json": '{ "name": "pkg", "exports": { "./analysis": "./src/analysis/index.ts" } }',
        "packages/pkg/src/analysis/index.ts": 'export { run } from "./run";\nexport { plan } from "./plan";\n',
        "packages/pkg/src/analysis/run.ts": "export const run = 1;\n",
        "packages/pkg/src/analysis/plan.ts": "export const plan = 2;\n",
        "apps/app/package.json": '{ "name": "app", "dependencies": { "pkg": "workspace:*" } }',
        "apps/app/src/main.ts": 'import { run, plan } from "pkg/analysis";\nconsole.log(run, plan);\n',
        "apps/app/src/lib/index.ts": 'export { x } from "./x";\nexport { y } from "./y";\n',
        "apps/app/src/lib/x.ts": "export const x = 1;\n",
        "apps/app/src/lib/y.ts": "export const y = 2;\n",
        "apps/app/src/a.ts": 'import { y } from "./lib";\nconsole.log(y);\n',
        "apps/app/src/b.ts": 'import { x } from "./lib";\nconsole.log(x);\n',
        "srcly.toml": "[boundaries]\n"
        '"no analysis" = { from = ["apps/app/src/main.ts"], import = ["pkg/analysis", "packages/pkg/src/analysis/run.ts"] }\n'
        '"no lib" = { from = ["apps/app/src/a.ts", "apps/app/src/b.ts"], reach = ["apps/app/src/lib/index.ts", "apps/app/src/lib/x.ts"] }\n',
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    [tool] = boundaries.plan(root)
    tool_run, found = run(tool)
    assert tool_run.ok, tool_run.reason
    got = sorted((Path(f.path).relative_to(root).as_posix(), f.line, f.message) for f in found)
    assert got == [
        # a.ts's path ends at y.ts: it proves the barrel, not x.ts, which only b.ts reaches.
        (
            "apps/app/src/a.ts",
            1,
            '"no lib": apps/app/src/a.ts reaches apps/app/src/lib/index.ts: a.ts:1 ("./lib" → apps/app/src/lib/index.ts → apps/app/src/lib/y.ts); '
            "2 files import apps/app/src/lib/index.ts: apps/app/src/a.ts:1, apps/app/src/b.ts:1 (also from 1 other from file)",
        ),
        # One import line: one finding, though run.ts matches as a file and plan.ts only by the written "pkg/analysis".
        (
            "apps/app/src/main.ts",
            1,
            '"no analysis": apps/app/src/main.ts:1 imports "pkg/analysis" → packages/pkg/src/analysis/index.ts → packages/pkg/src/analysis/run.ts, '
            "which matches packages/pkg/src/analysis/run.ts, pkg/analysis",
        ),
    ]


def test_a_barrel_keeps_a_file_that_runs_code_at_load(tmp_path: Path):
    """#792: an import through a barrel loads each file the barrel imports that runs code at load, whatever
    names it takes, unless the package's `sideEffects` lets the bundler drop that file. A file of exports
    only (#775) is still dropped."""
    root = tmp_path.resolve() / "repo"
    files = {
        "package.json": '{ "name": "app", "dependencies": { "react": "^19.0.0" } }',
        "src/lib/index.ts": 'export { clean } from "./clean";\nexport { Widget } from "./widget";\nexport { View } from "./view";\n',
        "src/lib/clean.ts": "export const clean = 1;\n",
        "src/lib/widget.ts": 'import React from "react";\nexport class Widget {}\ncustomElements.define("x-widget", Widget as never);\nvoid React;\n',
        "src/lib/view.ts": 'import React from "react";\nexport const View = () => React;\n',
        "src/app.ts": 'import { clean } from "./lib";\nconsole.log(clean);\n',
        "quiet/package.json": '{ "name": "quiet", "sideEffects": false, "dependencies": { "react": "^19.0.0" } }',
        "quiet/lib/index.ts": 'export { clean } from "./clean";\nexport { Widget } from "./widget";\n',
        "quiet/lib/clean.ts": "export const clean = 1;\n",
        "quiet/lib/widget.ts": 'import React from "react";\nexport class Widget {}\ncustomElements.define("x-widget", Widget as never);\nvoid React;\n',
        "quiet/app.ts": 'import { clean } from "./lib";\nconsole.log(clean);\n',
        "srcly.toml": '[boundaries]\n"no React" = { from = ["src/app.ts", "quiet/app.ts"], reach = ["react"] }\n',
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    [tool] = boundaries.plan(root)
    tool_run, found = run(tool)
    assert tool_run.ok, tool_run.reason
    assert [(Path(f.path).relative_to(root).as_posix(), f.line, f.message) for f in found] == [
        (
            "src/lib/widget.ts",
            1,
            '"no React": src/app.ts reaches react: app.ts → lib/widget.ts:1 (react)',
        ),
    ]
