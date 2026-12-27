"""Findings: zero-config lint/type checks, labelled by tool, N/A on failure."""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import Node
from app.services import analysis, findings, inputs, quadrants
from app.services.dataflow.availability import ENGINE_DIR
from app.services.findings import builtin_ts, ruff, runner, typescript
from app.services.findings.model import Finding
from app.services.findings.runner import FindingsCache, collect, plan_tools, run_tools
from app.services.findings.tools import ProcessOutput, Tool, ToolFailed, run_process

PY_SOURCE = textwrap.dedent(
    """\
    import os


    def append(item, items=[]):
        items.append(item)
        return items


    def broken():
        return undefined_name
    """
)

TS_SOURCE = textwrap.dedent(
    """\
    // @ts-ignore
    const a: any = load();
    // @ts-expect-error -- the vendored type is wrong until v3
    const b = vendored();
    const c = user!.profile!.name;
    const d = user!.profile;
    export const e = (x: any) => x;
    """
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _executable(path: Path, script: str) -> Path:
    _write(path, script)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _tree(root: Path) -> dict:
    return json.loads(analysis.scan_codebase(root, verbose=False).model_dump_json(by_alias=True))


def _file(tree: dict, name: str) -> dict:
    stack = [tree]
    while stack:
        node = stack.pop()
        if node["type"] == "file" and node["name"] == name:
            return node
        stack.extend(node.get("children") or [])
    raise KeyError(name)


@pytest.fixture
def plain_repo(tmp_path: Path) -> Path:
    """No project tools: Python, TS and Markdown files, nothing configured."""
    root = (tmp_path / "plain").resolve()
    _write(root / "pkg" / "util.py", PY_SOURCE)
    _write(root / "pkg" / "clean.py", "def ok():\n    return 1\n")
    _write(root / "web" / "app.ts", TS_SOURCE)
    _write(root / "README.md", "# Plain\n")
    return root


FAKE_TSC = """#!/bin/sh
# Stands in for node_modules/.bin/tsc: one type error, then --listFiles output.
echo "src/main.ts(2,7): error TS2322: Type 'string' is not assignable to type 'number'."
echo "  The expected type comes from here."
echo "$PWD/node_modules/typescript/lib/lib.d.ts"
echo "$PWD/src/main.ts"
echo "$PWD/src/clean.ts"
exit 2
"""

FAKE_ESLINT = """#!/bin/sh
cat <<JSON
[{"filePath": "$PWD/src/main.ts", "messages": [
  {"ruleId": "no-unused-vars", "severity": 1, "message": "'x' is unused.", "line": 1, "column": 7},
  {"ruleId": "eqeqeq", "severity": 2, "message": "Expected '===' and instead saw '=='.", "line": 3, "column": 9}
 ]},
 {"filePath": "$PWD/src/clean.ts", "messages": []}]
JSON
exit 1
"""


@pytest.fixture
def tools_repo(tmp_path: Path) -> Path:
    """A TS project with its own tsc and eslint in node_modules/.bin, plus a loose script."""
    root = (tmp_path / "tools").resolve()
    _write(root / "web" / "tsconfig.json", '{\n  // comments and trailing commas are fine\n  "include": ["src"],\n}\n')
    _write(root / "web" / "eslint.config.js", "export default [];\n")
    _write(root / "web" / "src" / "main.ts", "const x = 1;\nconst y: number = 'a';\nif (x == 1) {}\n")
    _write(root / "web" / "src" / "clean.ts", "export const ok = 1;\n")
    _write(root / "web" / "scripts" / "loose.ts", "export const loose: any = 1;\n")
    _write(root / "tools" / "gen.ts", "export const gen: any = 2;\n")
    _executable(root / "web" / "node_modules" / ".bin" / "tsc", FAKE_TSC)
    _executable(root / "web" / "node_modules" / ".bin" / "eslint", FAKE_ESLINT)
    return root


# -- srcly's TS rules -----------------------------------------------------------


def test_builtin_ts_rules_flag_type_safety_escapes() -> None:
    found = builtin_ts.check_source("/x/app.ts", TS_SOURCE.encode(), "srcly-ts")
    rules = [(f.rule, f.line) for f in found]
    assert rules == [
        ("ts-ignore-without-reason", 1),
        ("explicit-any", 2),
        ("non-null-chain", 5),
        ("explicit-any", 7),
    ]
    assert all(f.severity == "warning" for f in found)
    assert "2 non-null assertions" in found[2].message


def test_builtin_ts_rules_check_mts_and_cts_files(tmp_path: Path) -> None:
    """#680: an .mts or .cts file is TypeScript too, so the built-in rules check it."""
    from app.services.findings.tools import run

    root = tmp_path.resolve()
    files = [root / name for name in ("a.ts", "b.mts", "c.cts")]
    for f in files:
        f.write_text("export type A = any;\n", encoding="utf-8")
    tool_run, found = run(builtin_ts.BuiltinTsTool(root, [str(f) for f in files]))
    assert tool_run.ok, tool_run.reason
    assert sorted((Path(f.path).name, f.rule) for f in found) == [("a.ts", "explicit-any"), ("b.mts", "explicit-any"), ("c.cts", "explicit-any")]


def test_builtin_ts_rules_flag_ts_nocheck() -> None:
    found = builtin_ts.check_source("/x/a.tsx", b"// @ts-nocheck\nexport const A = () => <div />;\n", "srcly-ts")
    assert [f.rule for f in found] == ["ts-nocheck"]


# -- without project tools ------------------------------------------------------


def test_plain_repo_runs_srcly_defaults(plain_repo: Path) -> None:
    tools = plan_tools(plain_repo)
    assert [(t.id, t.label, t.source) for t in tools] == [
        ("ruff", "ruff (srcly defaults)", "srcly defaults"),
        ("srcly-ts", "srcly TS rules", "srcly defaults"),
        ("srcly-reach", "srcly reachability", "srcly defaults"),
        ("srcly-solid", "srcly Solid rules", "srcly defaults"),
        ("srcly-async", "srcly await-in-loop", "srcly defaults"),
        ("srcly-effects", "srcly effect rules", "srcly defaults"),
        ("srcly-dup-types", "srcly duplicate types", "srcly defaults"),
        ("srcly-dup-helpers", "srcly duplicate helpers", "srcly defaults"),
        ("srcly-import-cycles", "srcly import cycles", "srcly defaults"),
        ("srcly-ui", "srcly UI rules", "srcly defaults"),
    ]
    result = run_tools(plain_repo, tools)
    assert result.status == "ok" and all(t.ok for t in result.tools)

    by_rule = {(Path(f.path).name, f.rule): f for f in result.findings}
    assert by_rule[("util.py", "F401")].severity == "warning"
    assert by_rule[("util.py", "B006")].tool == "ruff"
    assert by_rule[("util.py", "F821")].severity == "error"
    assert ("app.ts", "explicit-any") in by_rule

    tree = findings.apply_to_tree(_tree(plain_repo), result)
    util, clean, readme = _file(tree, "util.py"), _file(tree, "clean.py"), _file(tree, "README.md")
    assert util["metrics"]["finding_count"] == 3 and util["metrics"]["error_count"] == 1
    # Checked and clean is a measured zero.
    assert clean["metrics"]["finding_count"] == 0 and clean["metrics"]["error_count"] == 0
    # Nothing checks Markdown: N/A with the reason, never 0.
    assert readme["metrics"]["finding_count"] is None
    assert readme["metrics"]["na_reasons"]["finding_count"] == "No checker for .md files"
    # Folders sum their checked files; the root says which tools ran.
    assert tree["metrics"]["finding_count"] == 3 + 4
    assert tree["metrics"]["error_count"] == 1
    assert [t["label"] for t in tree["findings"]["tools"]] == ["ruff (srcly defaults)", "srcly TS rules", "srcly reachability", "srcly Solid rules", "srcly await-in-loop", "srcly effect rules", "srcly duplicate types", "srcly duplicate helpers", "srcly import cycles", "srcly UI rules"]
    assert tree["findings"]["status"] == "ok"
    Node.model_validate(tree)


def test_ruff_on_python_uses_srcly_defaults(plain_repo: Path) -> None:
    tool = ruff.plan(plain_repo)[0]
    assert "--isolated" in tool.command() and ",".join(ruff.SRCLY_DEFAULT_RULES) in tool.command()
    run, found = findings.tools.run(tool)
    assert run.ok and run.files and sorted(Path(f).name for f in run.files) == ["clean.py", "util.py"]
    assert {f.rule for f in found} == {"F401", "B006", "F821"}
    # srcly never leaves a ruff cache in the user's repo.
    assert not (plain_repo / ".ruff_cache").exists()


def test_ruff_uses_the_project_config(plain_repo: Path) -> None:
    _write(plain_repo / "pyproject.toml", '[project]\nname = "x"\n\n[tool.ruff.lint]\nselect = ["F821"]\n')
    tool = ruff.plan(plain_repo)[0]
    assert (tool.label, tool.source) == (f"ruff {ruff.ruff_version(ruff.ruff_bin())} (project config, srcly's ruff)", "project")
    assert "--isolated" not in tool.command()
    _run, found = findings.tools.run(tool)
    assert [f.rule for f in found] == ["F821"]


@pytest.mark.skipif(sys.platform == "win32", reason="a shell-script stand-in for ruff")
def test_ruff_under_a_project_config_is_the_projects_own(plain_repo: Path) -> None:
    # #757: ruff's default rules differ by version, so the project's config runs with the project's ruff.
    _write(plain_repo / "pkg" / "pyproject.toml", '[project]\nname = "x"\n\n[tool.ruff.lint]\nextend-select = ["B"]\n')
    own = plain_repo / "pkg" / ".venv" / "bin" / "ruff"
    _write(own, '#!/bin/sh\n[ "$1" = --version ] && echo "ruff 0.15.2" && exit 0\necho "[]"\n')
    own.chmod(0o755)
    tool = ruff.plan(plain_repo)[0]
    assert tool.label == "ruff 0.15.2 (project config)" and tool.command()[0] == str(own)
    # Without a config, srcly's own rules run with srcly's ruff, whatever the project has.
    (plain_repo / "pkg" / "pyproject.toml").unlink()
    assert ruff.plan(plain_repo)[0].command()[0] == str(ruff.ruff_bin())


# -- with project tools ---------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="shell-script stand-ins for node tools")
def test_project_tsc_and_eslint_run_and_srcly_rules_cover_the_rest(tools_repo: Path) -> None:
    tools = plan_tools(tools_repo)
    assert [(t.id, t.source) for t in tools] == [
        ("tsc:web/tsconfig.json", "project"),
        ("eslint:web/eslint.config.js", "project"),
        ("ruff", "srcly defaults"),
        ("srcly-ts", "srcly defaults"),
        ("srcly-reach", "srcly defaults"),
        ("srcly-solid", "srcly defaults"),
        ("srcly-async", "srcly defaults"),
        ("srcly-effects", "srcly defaults"),
        ("srcly-dup-types", "srcly defaults"),
        ("srcly-dup-helpers", "srcly defaults"),
        ("srcly-import-cycles", "srcly defaults"),
        ("srcly-ui", "srcly defaults"),
        # No node_modules/typescript for the type-checked rules: planned as skipped, so web's files read as not checked by them.
        ("srcly-casts:web/tsconfig.json", "project"),
    ]
    # Reachability, await-in-loop, effects, duplicate types and the type-checked rules have their own tests.
    result = run_tools(tools_repo, [t for t in tools if t.id not in ("srcly-reach", "srcly-async", "srcly-effects", "srcly-dup-types", "srcly-dup-helpers", "srcly-import-cycles", "srcly-casts:web/tsconfig.json")])
    assert all(t.ok for t in result.tools), [t.reason for t in result.tools]

    tsc = next(f for f in result.findings if f.tool.startswith("tsc:"))
    assert (tsc.rule, tsc.line, tsc.column, tsc.severity) == ("TS2322", 2, 7, "error")
    assert tsc.message.endswith("The expected type comes from here.")
    assert tsc.path == str(tools_repo / "web" / "src" / "main.ts")

    tree = findings.apply_to_tree(_tree(tools_repo), result)
    main = _file(tree, "main.ts")["metrics"]
    # tsc: 1 error; eslint: 1 warning + 1 error.
    assert (main["finding_count"], main["error_count"]) == (3, 2)
    assert _file(tree, "clean.ts")["metrics"]["finding_count"] == 0
    # A project tsc or eslint never switches srcly's TS rules off: tsc reports no `any`,
    # and this eslint's config has no rule for it. Inside the project and outside it.
    assert _file(tree, "loose.ts")["metrics"]["finding_count"] == 1
    assert _file(tree, "gen.ts")["metrics"]["finding_count"] == 1
    srcly_ts = next(t for t in result.tools if t.id == "srcly-ts")
    assert len(srcly_ts.files) == 4


@pytest.mark.skipif(sys.platform == "win32", reason="shell-script stand-ins for node tools")
def test_srcly_ts_findings_stay_beside_eslint(tools_repo: Path) -> None:
    """A project eslint never hides a srcly TS finding: both report, each under its own rule name."""
    _write(tools_repo / "web" / "src" / "main.ts", "const x: any = 1;\nconst y: any = 2;\nexport const n = x!.b!.c + y;\n")
    _executable(
        tools_repo / "web" / "node_modules" / ".bin" / "eslint",
        """#!/bin/sh
cat <<JSON
[{"filePath": "$PWD/src/main.ts", "messages": [
  {"ruleId": "@typescript-eslint/no-explicit-any", "severity": 1, "message": "Unexpected any.", "line": 1, "column": 10}
 ]}]
JSON
exit 1
""",
    )
    tools = [t for t in plan_tools(tools_repo) if t.tool in ("eslint", "srcly-ts")]
    found = sorted((Path(f.path).name, f.line, f.rule, f.tool.split(":")[0]) for f in run_tools(tools_repo, tools).findings)
    assert found == [
        ("gen.ts", 1, "explicit-any", "srcly-ts"),
        ("loose.ts", 1, "explicit-any", "srcly-ts"),
        ("main.ts", 1, "@typescript-eslint/no-explicit-any", "eslint"),
        ("main.ts", 1, "explicit-any", "srcly-ts"),
        ("main.ts", 2, "explicit-any", "srcly-ts"),
        ("main.ts", 3, "non-null-chain", "srcly-ts"),
    ]


def test_portable_mode_skips_project_tools(tools_repo: Path) -> None:
    """Compare snapshots have no node_modules: both sides use only portable checkers."""
    assert [t.id for t in plan_tools(tools_repo, portable=True)] == ["ruff", "srcly-ts", "srcly-reach", "srcly-solid", "srcly-async", "srcly-effects", "srcly-dup-types", "srcly-dup-helpers", "srcly-import-cycles", "srcly-ui"]


def test_a_git_ignored_app_gets_no_tsc(tmp_path: Path) -> None:
    """#815: a tsconfig.json in a folder Git ignores is not a project of the repo, so tsc does not run there."""
    import subprocess

    root = tmp_path.resolve()
    _write(root / ".gitignore", "scratch/\n")
    _write(root / "tsconfig.json", '{ "include": ["src"] }')
    _write(root / "scratch" / "app" / "tsconfig.json", '{ "include": ["src"] }')
    _write(root / "web" / "tsconfig.json", '{ "include": ["src"] }')
    assert [p.relative_to(root).as_posix() for p in typescript.tsconfigs(root, root)] == ["scratch/app/tsconfig.json", "tsconfig.json", "web/tsconfig.json"]
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    assert [p.relative_to(root).as_posix() for p in typescript.tsconfigs(root, root)] == ["tsconfig.json", "web/tsconfig.json"]


def test_solution_tsconfig_expands_to_its_references(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    _write(root / "tsconfig.json", '{ "files": [], "references": [{ "path": "./tsconfig.app.json" }, { "path": "./tsconfig.node.json" }] }')
    _write(root / "tsconfig.app.json", '{ "include": ["src"] }')
    _write(root / "tsconfig.node.json", '{ "include": ["vite.config.ts"] }')
    assert [p.name for p in typescript.tsconfigs(root, root)] == ["tsconfig.app.json", "tsconfig.node.json"]


def test_a_tsconfig_a_script_gives_to_tsc_is_checked_too(tmp_path: Path) -> None:
    """#1042: `tsc -p tsconfig.site.json` checks files that tsconfig.json leaves out."""
    root = tmp_path.resolve()
    _write(root / "package.json", json.dumps({"scripts": {
        "typecheck": "tsc -p tsconfig.json && node_modules/.bin/tsc --project=tsconfig.site.json --noEmit",
        "build": "tsc -p tsconfig.build.json", "gone": "tsc -p tsconfig.gone.json", "other": "mytsc -p tsconfig.unused.json", "w": "tsc -b web",
        **{n: f"tsc -p tsconfig.{n}.json" for n in ("strict", "out", "same", "tests", "types", "two", "more", "apart")}}}))
    _write(root / "tsconfig.json", '{ "extends": "./tsconfig.base.json", "include": ["src"], "exclude": ["src/x.ts"] }')
    _write(root / "tsconfig.base.json", '{ "compilerOptions": { "target": "es2022" } }')
    _write(root / "tsconfig.site.json", '{ "files": ["site/a.ts"] }')
    _write(root / "tsconfig.build.json", '{ "extends": "./tsconfig.json", "exclude": ["src/x.ts"] }')  # adds no file
    _write(root / "tsconfig.unused.json", "{}")
    # #1231: a config that extends tsconfig.json is run when it checks a file differently or stops leaving one out.
    _write(root / "tsconfig.strict.json", '{ "extends": "./tsconfig.json", "compilerOptions": { "strict": true, "noEmit": true } }')
    _write(root / "tsconfig.out.json", '{ "extends": "./tsconfig", "compilerOptions": { "outDir": "dist", "sourceMap": true } }')  # output only
    _write(root / "tsconfig.same.json", '{ "extends": "./tsconfig.json", "compilerOptions": { "target": "es2022" } }')  # the base's own value
    _write(root / "tsconfig.tests.json", '{ "extends": "./tsconfig.json", "exclude": ["src/y.ts"] }')
    _write(root / "tsconfig.types.json", '{ "extends": "./tsconfig.json", "compilerOptions": { "declaration": true } }')  # reports TS4023
    _write(root / "tsconfig.two.json", '{ "extends": ["./tsconfig.json", "./strict.json"] }')
    _write(root / "tsconfig.more.json", '{ "extends": "./tsconfig.json", "include": ["src", "test"] }')
    _write(root / "tsconfig.apart.json", '{ "extends": "./tsconfig.base.json" }')  # its base is not a config that is run
    _write(root / "web" / "tsconfig.json", "{}")
    assert [p.relative_to(root).as_posix() for p in typescript.tsconfigs(root, root)] == [
        "tsconfig.json", "web/tsconfig.json", "tsconfig.site.json", "tsconfig.strict.json", "tsconfig.tests.json", "tsconfig.types.json", "tsconfig.two.json",
        "tsconfig.more.json", "tsconfig.apart.json"]


def test_a_tsconfig_a_script_file_gives_to_tsc_is_named_as_not_run(tmp_path: Path) -> None:
    """Srcly does not read how the file calls tsc, so an error that only this config reports is not a clean 0."""
    root = tmp_path.resolve()
    _write(root / "package.json", json.dumps({"scripts": {
        "build": "rm -rf dist && node --enable-source-maps ./scripts/build.mjs", "lint": "node scripts/lint.mjs", "check": "tsc -p tsconfig.ci.json"}}))
    names = ("types", "out", "ci", "gone")
    _write(root / "scripts" / "build.mjs", "".join(f'run("tsc", [\n  "-p", "tsconfig.{n}.json"]);\n' for n in names))
    _write(root / "scripts" / "lint.mjs", 'lint({ project: "tsconfig.lint.json" });\n')  # no tsc here
    _write(root / "scripts" / "unused.mjs", 'run("tsc", ["-p", "tsconfig.unused.json"]);\n')  # no script runs it
    _write(root / "tsconfig.json", "{}")
    for name in ("types", "ci", "lint", "unused"):
        _write(root / f"tsconfig.{name}.json", '{ "extends": "./tsconfig.json", "compilerOptions": { "declaration": true }, "include": ["lib/*.ts", "lib/a"] }')
    (root / "site").mkdir()
    _write(root / "tsconfig.out.json", '{ "extends": "./tsconfig.json", "compilerOptions": { "outDir": "dist" } }')  # output only
    def skipped(at: Path):
        return [t for t in typescript.plan(at, root) if t.tool == "tsc" and "scripts/" in getattr(t, "reason", "")]
    [tool] = skipped(root)
    assert tool.id == "tsc:tsconfig.types.json" and tool.reason.startswith("scripts/build.mjs names it")
    run = tool.new_run()
    assert run.covers(str(root / "lib" / "a.ts")) and not run.covers(str(root / "site" / "a.ts"))  # what it includes
    assert not skipped(root / "site")


def test_a_skipped_tsc_that_checks_javascript_covers_it(tmp_path: Path) -> None:
    """#1106: with checkJs, a .js file that tsc did not check is not complete because ESLint read it."""
    root = tmp_path.resolve()
    _write(root / "base.json", '{ "compilerOptions": { "allowJs": true, "checkJs": true } }')
    _write(root / "a" / "tsconfig.json", '{ "extends": "../base.json" }')
    _write(root / "b" / "tsconfig.json", '{ "extends": "../base", "compilerOptions": { "checkJs": false } }')
    tools = {t.id: t for t in typescript.plan(root, root)}
    assert tools["tsc:a/tsconfig.json"].new_run().covers(str(root / "a" / "x.js"))
    assert not tools["tsc:b/tsconfig.json"].new_run().covers(str(root / "b" / "x.js"))


def test_tsc_global_config_error_is_a_failure() -> None:
    _findings, files, errors = typescript.parse_tsc("error TS5058: The specified path does not exist: 'nope'.\n", Path("/x"), "tsc")
    assert files == [] and errors == ["TS5058: The specified path does not exist: 'nope'."]


# -- failures: never zero -------------------------------------------------------


@pytest.mark.parametrize("stream", ["stderr", "stdout"])
def test_eslint_ignored_files_explain_unassessed_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stream: str,
) -> None:
    config = tmp_path / "eslint.config.js"
    tool = typescript.EslintTool(tmp_path, config, tmp_path / "eslint", tmp_path)
    output = textwrap.dedent("""\
        Oops! Something went wrong! :(

        ESLint: 9.39.5

        You are linting "/private/project/src", but all of the files matching
        the glob pattern "/private/project/src" are ignored.
    """)
    process = ProcessOutput(2, output if stream == "stdout" else "", output if stream == "stderr" else "")
    monkeypatch.setattr(typescript, "run_process", lambda *_: process)
    run, checked = findings.tools.run(tool)
    assert run.status == "na" and not run.ok and run.files is None and checked == []
    assert run.reason == (
        "eslint (eslint.config.js) failed: all selected files are ignored; "
        "check ignore and file patterns in the ESLint config"
    )


def test_a_nested_flat_eslint_config_lints_its_own_folder(tmp_path: Path) -> None:
    """#491: ESLint uses the flat config nearest to each file, so a nested flat config is its own run, and
    the outer run neither lints nor credits that folder."""
    root = tmp_path.resolve()
    _write(root / "eslint.config.js", "export default [];\n")
    _write(root / "pkg" / "eslint.config.js", "export default [];\n")
    _write(root / "a.ts", "debugger;\n")
    _write(root / "pkg" / "b.ts", "debugger;\n")
    # Lints every .ts file under its cwd that no --ignore-pattern names; one no-debugger finding per file.
    fake = textwrap.dedent(f"""\
        #!{sys.executable}
        import json, os, sys
        args = sys.argv[1:]
        skip = [args[i + 1].rstrip("*") for i, a in enumerate(args) if a == "--ignore-pattern"]
        out = []
        for folder, _, names in os.walk("."):
            for name in names:
                rel = os.path.relpath(os.path.join(folder, name)).replace(os.sep, "/")
                if name.endswith(".ts") and not any(rel.startswith(s) for s in skip):
                    msg = {{"ruleId": "no-debugger", "severity": 2, "message": "x", "line": 1, "column": 1}}
                    out.append({{"filePath": os.path.abspath(rel), "messages": [msg]}})
        print(json.dumps(out))
    """)
    _executable(root / "node_modules" / ".bin" / "eslint", fake)
    tools = [t for t in typescript.plan(root, root) if t.tool == "eslint"]
    assert sorted(t.label for t in tools) == ["eslint (eslint.config.js)", "eslint (pkg/eslint.config.js)"]
    files = {}
    for tool in tools:
        run, found = findings.tools.run(tool)
        assert run.status == "ok", run.reason
        files[tool.label] = sorted(Path(f).relative_to(root).as_posix() for f in run.files or [])
        assert sorted(Path(f.path).relative_to(root).as_posix() for f in found) == files[tool.label]
    assert files == {"eslint (eslint.config.js)": ["a.ts"], "eslint (pkg/eslint.config.js)": ["pkg/b.ts"]}

    # X11: ESLint installed in pkg only. The outer config is planned as skipped over the same folder its run would
    # lint, so pkg's files are left to pkg's own run, not read as unchecked by the outer one.
    (root / "node_modules" / ".bin" / "eslint").rename(root / "eslint-moved")
    _executable(root / "pkg" / "node_modules" / ".bin" / "eslint", fake)
    tools = [t for t in typescript.plan(root, root) if t.tool == "eslint"]
    runs = {t.label: findings.tools.run(t)[0] for t in tools}
    outer = runs["eslint (eslint.config.js)"]
    assert outer.outcome == "skipped" and "no node_modules/.bin/eslint" in outer.reason
    assert (outer.covers(str(root / "a.ts")), outer.covers(str(root / "pkg" / "b.ts"))) == (True, False)
    assert runs["eslint (pkg/eslint.config.js)"].covers(str(root / "pkg" / "b.ts"))


def test_eslint_unknown_failure_reports_exit_without_raw_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "eslint.config.js"
    tool = typescript.EslintTool(tmp_path, config, tmp_path / "eslint", tmp_path)
    process = ProcessOutput(2, "", "Error loading /private/project/unknown-plugin.js")
    monkeypatch.setattr(typescript, "run_process", lambda *_: process)
    run, checked = findings.tools.run(tool)
    assert run.status == "na" and not run.ok and run.files is None and checked == []
    assert run.reason == "eslint (eslint.config.js) failed: exit code 2; run ESLint directly for details"


class _SlowTool(Tool):
    def __init__(self, root: Path, timeout: float) -> None:
        super().__init__(id="slow", tool="slow", label="slow-lint", source="project", root=root, extensions=(".py",), timeout=timeout)

    def check(self):
        run_process([sys.executable, "-c", "import time; time.sleep(30)"], self.root, self.timeout)
        return [], None


class _CrashTool(Tool):
    def __init__(self, root: Path) -> None:
        super().__init__(id="crash", tool="crash", label="crash-lint", source="project", root=root, extensions=(".py",))

    def check(self):
        raise RuntimeError("segfault in plugin")


class _ExitTool(Tool):
    def __init__(self, root: Path) -> None:
        super().__init__(id="exit", tool="exit", label="exit-lint", source="project", root=root, extensions=(".py",))

    def check(self):
        out = run_process([sys.executable, "-c", "import sys; sys.stderr.write('config is broken\\n'); sys.exit(3)"], self.root, 10)
        if out.returncode:
            raise ToolFailed(out.stderr.strip())
        return [], None


def test_a_timed_out_tool_is_na_not_zero(plain_repo: Path) -> None:
    started = time.monotonic()
    result = run_tools(plain_repo, [_SlowTool(plain_repo, timeout=0.5)])
    assert time.monotonic() - started < 10, "the tool's process must be killed at the timeout"
    run = result.tools[0]
    assert (run.status, run.reason) == ("na", "slow-lint timed out after 0.5s")
    tree = findings.apply_to_tree(_tree(plain_repo), result)
    util = _file(tree, "util.py")["metrics"]
    assert util["finding_count"] is None and util["error_count"] is None
    assert util["na_reasons"]["finding_count"] == "slow-lint timed out after 0.5s"
    assert tree["metrics"]["finding_count"] is None


class _CountedTool(Tool):
    def check(self):
        if "SRCLY_SET_AFTER_START" not in os.environ:
            raise ToolFailed("the worker has the environment of the fork server, not of its caller")
        with open(self.root / "spans.txt", "a") as fh:
            fh.write(f"{time.time()} 1\n")
            fh.flush()
            time.sleep(0.05)
            fh.write(f"{time.time()} -1\n")
        return [], None


class _StuckTool(Tool):
    """Past its own timeout with a process running and a helper beside it, as ESLint's coverage query is."""

    def check(self):
        (self.root / f"{self.id}.pid").write_text(str(os.getpid()))
        subprocess.Popen(["sh", "-c", f"echo $$ > '{self.root / self.id}.helper'; sleep 60"])
        run_process(["sh", "-c", f"echo $$ > '{self.root / self.id}.child'; sleep 60"], self.root, 60)
        return [], None


class _DyingTool(Tool):
    def check(self):
        os._exit(3)


def _plain(cls, root: Path, name: str, timeout: float = 60.0) -> Tool:
    return cls(id=name, tool=name, label=name, source="project", root=root, extensions=(".py",), timeout=timeout)


def _gone(pid_file: Path) -> bool:
    try:
        os.kill(int(pid_file.read_text()), 0)
    except ProcessLookupError:
        return True
    return False


def test_tools_queue_behind_a_limit_and_a_stuck_one_is_killed_with_its_process(plain_repo: Path, monkeypatch) -> None:
    """The server waited for as long as a stuck checker did (#1257)."""
    monkeypatch.setattr(runner, "MAX_RUNNING_TOOLS", 2)
    monkeypatch.setattr(runner, "GRACE_SECONDS", 5.0)
    monkeypatch.setenv("SRCLY_SET_AFTER_START", "1")
    planned = [*(_plain(_StuckTool, plain_repo, f"stuck{i}", 0.1) for i in range(2)), _plain(_DyingTool, plain_repo, "dies"),
               *(_plain(_CountedTool, plain_repo, f"t{i}") for i in range(8))]
    started = time.monotonic()
    result = run_tools(plain_repo, planned)
    assert time.monotonic() - started < 30, "two stuck tools must not hold both places"
    assert [t.id for t in result.tools] == ["stuck0", "stuck1", "dies", *(f"t{i}" for i in range(8))]
    assert [t.outcome for t in result.tools] == ["timed-out"] * 2 + ["failed"] + ["ran"] * 8
    assert result.tools[2].reason.startswith("dies crashed: worker exited")
    assert all(_gone(plain_repo / f"stuck{i}.{which}") for i in range(2) for which in ("pid", "child", "helper"))
    now = peak = 0
    for line in sorted((plain_repo / "spans.txt").read_text().splitlines()):
        peak = max(peak, now := now + int(line.split()[1]))
    assert peak <= 2


class _NotingTool(Tool):
    def check(self):
        inputs.note(self.root / "outside.json")
        (self.root / "outside.json").write_text(f"{self.id}{time.time()}")
        return [], None


def test_a_result_keeps_the_reads_of_every_worker(plain_repo: Path, monkeypatch) -> None:
    """A file that two tools read in two states has no stamp that holds, so the older answer is never served."""
    monkeypatch.setattr(runner, "MAX_RUNNING_TOOLS", 1)
    outside = plain_repo / "outside.json"
    with inputs.recording() as reads:
        run_tools(plain_repo, [_plain(_NotingTool, plain_repo, "one")])
    assert reads == {outside: None}
    outside.unlink()
    with inputs.recording() as reads:
        run_tools(plain_repo, [_plain(_NotingTool, plain_repo, "one"), _plain(_NotingTool, plain_repo, "two")])
    assert list(reads) == [outside] and not inputs.unchanged(reads)


def test_two_workers_that_read_two_states_of_a_file_leave_no_stamp_that_holds(tmp_path: Path) -> None:
    """The later read can come back first, and its stamp matches the file as it is: the other worker's answer is still old."""
    path = tmp_path / "eslint.config.js"
    path.write_text("old")
    old = inputs.stamp(path)
    path.write_text("newer")
    with inputs.recording() as reads:
        inputs.carry({path: inputs.stamp(path)})
        assert inputs.unchanged(reads)
        inputs.carry({path: old})
    assert not inputs.unchanged(reads)


@pytest.mark.skipif(sys.platform == "win32", reason="needs SIGINT")
def test_ctrl_c_stops_a_scan_and_its_checkers_at_once(plain_repo: Path, tmp_path: Path) -> None:
    """`srcly scan` waited about 20 s after Ctrl+C for the checkers and the data-flow engine, each on a thread of its own (PR1222-F1)."""
    script = tmp_path / "scan.py"
    script.write_text(textwrap.dedent(f"""
        import sys
        import time
        from pathlib import Path
        sys.path.insert(0, {str(Path(__file__).parent)!r})
        from app import run
        from app.services.dataflow import facts
        from app.services.findings import runner
        from test_findings import _StuckTool, _plain
        if __name__ == "__main__":
            runner.plan_tools = lambda root, **kw: [_plain(_StuckTool, root, "stuck")]
            facts.collect = lambda *a, **kw: time.sleep(60)
            run.main(["scan", {str(plain_repo)!r}, "--out", "-"])
    """))
    proc = subprocess.Popen([sys.executable, str(script)], cwd=Path(__file__).parents[1], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            text=True, start_new_session=True, env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1])})
    try:
        deadline = time.monotonic() + 60
        while not (plain_repo / "stuck.child").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        os.killpg(proc.pid, signal.SIGINT)
        started = time.monotonic()
        _, err = proc.communicate(timeout=50)
        assert time.monotonic() - started < 10
        assert proc.returncode == 130 and err.rstrip().endswith("Stopped."), err
        assert _gone(plain_repo / "stuck.pid") and _gone(plain_repo / "stuck.child")
    finally:
        proc.kill()
        proc.wait()


def test_a_crashing_tool_is_na_and_others_still_count(plain_repo: Path) -> None:
    result = run_tools(plain_repo, [_CrashTool(plain_repo), _ExitTool(plain_repo), *ruff.plan(plain_repo)])
    crash, exited, ruff_run = result.tools
    assert crash.reason == "crash-lint crashed: RuntimeError: segfault in plugin"
    assert exited.reason == "exit-lint failed: config is broken"
    assert ruff_run.ok and ruff_run.finding_count == 3
    tree = findings.apply_to_tree(_tree(plain_repo), result)
    # One failed checker on a file leaves what the others found counted (a lower bound, never hidden or 0); the
    # Findings view names the failed checker under "not checked".
    assert _file(tree, "util.py")["metrics"]["finding_count"] == 3
    assert tree["findings"]["tools"][0]["status"] == "na"


def test_missing_ruff_is_na(plain_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ruff, "ruff_bin", lambda: None)
    result = run_tools(plain_repo, ruff.plan(plain_repo))
    assert result.tools[0].reason == "ruff failed: ruff is not installed"
    tree = findings.apply_to_tree(_tree(plain_repo), result)
    assert _file(tree, "util.py")["metrics"]["finding_count"] is None


def test_running_checks_leave_files_na() -> None:
    tree = {"type": "folder", "path": "/r", "metrics": {}, "children": [{"type": "file", "path": "/r/a.py", "metrics": {}}]}
    findings.apply_to_tree(tree, findings.FindingsResult(root="/r", status="running"))
    assert tree["children"][0]["metrics"]["na_reasons"]["finding_count"] == "Checks are still running"
    assert tree["findings"]["status"] == "running"


# -- caching --------------------------------------------------------------------


class _CountingTool(Tool):
    calls = 0

    def __init__(self, root: Path, fail: bool = False) -> None:
        super().__init__(id="count", tool="count", label="count-lint", source="project", root=root, extensions=(".py",))
        self.fail = fail

    def check(self):
        type(self).calls += 1
        if self.fail:
            raise ToolFailed("flaky")
        return [Finding(str(self.root / "pkg" / "util.py"), 1, 1, 1, "X1", "x", "warning", self.id)], None


class _FailingTool(_CountingTool):
    calls = 0
    fail_all = True

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.id, self.fail = "fails", self.fail_all


def test_results_are_cached_by_fingerprint_and_a_failed_tool_is_not_run_again(plain_repo: Path, tmp_path: Path, in_process) -> None:
    store = FindingsCache(tmp_path / "cache")
    _CountingTool.calls = 0
    first = collect(plain_repo, fingerprint="fp1", tools=[_CountingTool(plain_repo)], cache=store)
    again = collect(plain_repo, fingerprint="fp1", tools=[_CountingTool(plain_repo)], cache=store)
    assert _CountingTool.calls == 1 and again.findings == first.findings
    store.clear_memory()
    from_disk = collect(plain_repo, fingerprint="fp1", tools=[_CountingTool(plain_repo)], cache=store)
    assert _CountingTool.calls == 1 and from_disk.as_dict() == first.as_dict()
    collect(plain_repo, fingerprint="fp2", tools=[_CountingTool(plain_repo)], cache=store)
    assert _CountingTool.calls == 2

    # One tool that always fails (#758): the second call runs nothing, and still says what failed.
    def both():
        return [_CountingTool(plain_repo), _FailingTool(plain_repo)]

    _CountingTool.calls = _FailingTool.calls = 0
    failed = collect(plain_repo, fingerprint="fp3", tools=both(), cache=store)
    for _ in range(2):  # the second hit is from disk
        kept = collect(plain_repo, fingerprint="fp3", tools=both(), cache=store)
        assert (_CountingTool.calls, _FailingTool.calls) == (1, 1)
        assert kept.findings == failed.findings
        ok, bad = kept.tools
        assert ok.ok and ok.reason == "" and bad.status == "na"
        assert bad.reason == "count-lint failed: flaky" + runner.KEPT
        store.clear_memory()
    # The files changed: nothing from the old run is served.
    collect(plain_repo, fingerprint="fp4", tools=both(), cache=store)
    assert (_CountingTool.calls, _FailingTool.calls) == (2, 2)
    # --refresh runs every tool again, and the next plain call serves that run.
    _FailingTool.fail_all = False
    fresh = collect(plain_repo, fingerprint="fp3", tools=both(), cache=store, use_cache=False)
    assert (_CountingTool.calls, _FailingTool.calls) == (3, 3) and all(t.ok for t in fresh.tools)
    after = collect(plain_repo, fingerprint="fp3", tools=both(), cache=store)
    assert (_CountingTool.calls, _FailingTool.calls) == (3, 3) and all(t.ok for t in after.tools)


# -- serving --------------------------------------------------------------------


def test_scan_job_serves_findings_and_the_viewer_gets_them(plain_repo: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app.services import scan_jobs
    from app.services.findings import runner

    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "srcly-cache"))
    monkeypatch.setattr(runner, "findings_cache", FindingsCache(tmp_path / "findings-cache"))
    findings.manager.clear()
    job = scan_jobs.manager.start(plain_repo, force=True)
    assert job.wait(60) and job.phase == "complete"
    assert job.findings_job is not None and job.findings_job.wait(60)

    tree = json.loads(job.result_json_overlaid())
    assert tree["findings"]["status"] == "ok"
    assert _file(tree, "util.py")["metrics"]["finding_count"] == 3

    client = TestClient(app)
    assert client.get(f"/api/scans/{job.id}/findings").json()["status"] == "ok"
    util = str(plain_repo / "pkg" / "util.py")
    data = client.get("/api/files/findings", params={"path": util}).json()
    assert data["status"] == "ok"
    assert [t["label"] for t in data["tools"]] == ["ruff (srcly defaults)", "srcly import cycles"]
    assert [(f["rule"], f["line"]) for f in data["findings"]] == [("F401", 1), ("B006", 4), ("F821", 10)]
    markers = client.get("/api/files/markers", params={"path": util}).json()["markers"]
    assert [m["line"] for m in markers["finding_count"]] == [1, 4, 10]
    assert markers["error_count"] == [{"line": 10, "end_line": 10, "note": "ruff F821: Undefined name `undefined_name`"}]
    readme = client.get("/api/files/findings", params={"path": str(plain_repo / "README.md")}).json()
    assert (readme["status"], readme["reason"]) == ("na", "No checker for .md files")


def test_findings_preset_says_when_checks_are_missing() -> None:
    root = Node.model_validate(
        {"name": "r", "type": "folder", "path": "/r", "metrics": {}, "findings": {"status": "na", "reason": "ruff is not installed"}}
    )
    result = quadrants.build_quadrants(root, "findings")
    assert result["unavailable"] == "No checks: ruff is not installed"
    assert [q["name"] for q in result["quadrants"]] == ["Flagged tangle", "Clean but complex", "Quick cleanup", "Clean"]


def test_report_lists_the_checks_that_ran(plain_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import reporting
    from app.services.findings import runner

    monkeypatch.setattr(runner, "findings_cache", FindingsCache(tmp_path / "findings-cache"))
    payload = reporting.build_report_payload(plain_repo, metric="finding_count", verbose=False)
    ranked = payload["hotspots"]["rankings"]
    assert [(Path(r["path"]).name, r["value"]) for r in ranked[:3]] == [("app.ts", 4), ("util.py", 3), ("clean.py", 0)]
    assert payload["manifest"]["checks"]["status"] == "ok"
    line = reporting._checks_line(payload["manifest"]["checks"])
    # By stakes, as the ranked lists count them: "at error severity" read as bugs for style findings (TASK-0139).
    assert line.startswith("- Lint/type checks: ruff (srcly defaults): 3 findings (2 bug, 1 dead); srcly TS rules: 4 findings (4 style)")

    # The report lists the rule findings by line, as `srcly findings` ranks them, not only their count.
    rows = payload["findings"]["rule_findings"]
    assert sorted(Path(r["path"]).name for r in rows) == ["app.ts"] * 4 + ["util.py"] * 3
    first = payload["findings_top"]["rule_findings"][0]
    assert f"| {first['rule']} | `{first['path']}:{first['line']}` |" in payload["report_markdown"]
    assert f"`{first['path']}:{first['line']}` {first['rule']}" in payload["action_plan_markdown"]
    # The report ranks as `srcly findings` does: the same first rows, in the same order.
    from app.services.findings import listing

    listed = json.loads(listing.run(plain_repo, fmt="json", top=20))["findings"]
    assert [(r["path"], r["line"], r["rule"]) for r in listed] == [
        (r["path"], r["line"], r["rule"]) for r in payload["findings_top"]["rule_findings"]
    ]
    # With no rows, the action plan still names what was not checked.
    plan = reporting.render_action_plan(findings=[], profile="general", rule_rows=[], not_checked=["tsc: not run", listing.NOT_IN_REPORT])
    assert "None from the checkers that ran. report.md names 1 gap" in plan

    # `srcly explain --at <file>` names the file's findings.
    from app.services import scopes

    tree = reporting.scan_tree(plain_repo)
    explained = scopes.explain(tree, plain_repo, "web/app.ts", {})
    assert explained["rule_findings"]["count"] == explained["metrics"]["values"]["finding_count"] == 4
    text = scopes.render_markdown(explained)
    assert "## Rule findings, 4" in text and f"- web/app.ts:{explained['rule_findings']['findings'][0]['line']} " in text
    # A file no checker covers has N/A findings, not 0 (TASK-0139 X3).
    readme = scopes.explain(tree, plain_repo, "README.md", {})["rule_findings"]
    assert readme["count"] is None and readme["reason"] == "No checker for .md files"


def test_findings_metrics_are_in_the_catalog() -> None:
    from app.services import metric_catalog

    for metric_id in ("finding_count", "error_count"):
        spec = metric_catalog.get(metric_id)
        assert (spec.group, spec.direction, spec.scope, spec.aggregation) == ("Findings", "higher-worse", "file", "sum")
        assert spec.compare == "direction"
        assert spec.languages == ["ts", "tsx", "js", "jsx", "python"]


@pytest.mark.skipif(os.name == "nt", reason="process groups")
def test_run_process_kills_the_whole_group(tmp_path: Path) -> None:
    marker = tmp_path / "child-alive"
    child = _write(tmp_path / "child.py", f"import time\ntime.sleep(2)\nopen({str(marker)!r}, 'w').close()\n")
    parent = _write(
        tmp_path / "parent.py",
        f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, {str(child)!r}])\ntime.sleep(30)\n",
    )
    started = time.monotonic()
    with pytest.raises(findings.tools.ToolTimeout):
        run_process([sys.executable, str(parent)], tmp_path, 0.5)
    assert time.monotonic() - started < 5
    time.sleep(2.5)
    assert not marker.exists(), "the tool's child process outlived the timeout"


@pytest.mark.skipif(shutil.which("node") is None or not (ENGINE_DIR / "node_modules" / "typescript").is_dir(), reason="needs Node and engine/node_modules")
def test_a_tsgo_package_keeps_a_misspelled_compiler_option(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, in_process) -> None:
    """#721: an option the package's TypeScript does not know is hidden only when a newer TypeScript knows it."""
    root = tmp_path.resolve()
    ts = ENGINE_DIR / "node_modules" / "typescript"
    (root / "node_modules" / ".bin").mkdir(parents=True)
    (root / "node_modules" / "typescript").symlink_to(ts.resolve())
    (root / "node_modules" / ".bin" / "tsc").symlink_to((ts / "bin" / "tsc").resolve())
    (root / "package.json").write_text('{"name": "app", "scripts": {"check-types": "tsgo --noEmit"}, "devDependencies": {"typescript": "5.9.3"}}', encoding="utf-8")
    (root / "tsconfig.json").write_text(
        '{\n  "compilerOptions": {\n    "strictt": true,\n    "futureFlag": true,\n    "module": "node30",\n    "lib": ["es2022", "es2099"]\n  },\n  "files": ["a.ts"]\n}\n',
        encoding="utf-8",
    )
    (root / "a.ts").write_text("export const a = 1;\n", encoding="utf-8")

    def options(newer: dict) -> dict[int, str]:
        monkeypatch.setattr(typescript, "srcly_options", lambda: ("9.9.9", newer), raising=False)
        tools = [t for t in typescript.plan(root, root) if t.id.startswith("tsc:")]
        assert [t.newer_options for t in tools] == [True]
        return {f.line: f.message for f in run_tools(root, tools).findings if f.path.endswith("tsconfig.json")}

    # A newer TypeScript that knows `futureFlag`, `module: node30` and `lib: es2099`: only the typo is left.
    newer = {"strict": None, "futureflag": None, "module": ["commonjs", "node30"], "lib": ["es2022", "es2099"]}
    got = options(newer)
    assert list(got) == [3]
    assert got[3].startswith("Unknown compiler option 'strictt'.") and "check the spelling" in got[3]
    # One that knows none of them keeps every finding, each with the note.
    got = options({"strict": None, "module": ["commonjs"], "lib": ["es2022"]})
    assert list(got) == [3, 4, 5, 6] and all("9.9.9" in m for m in got.values())


def test_a_cached_result_misses_when_an_input_outside_the_scan_changes(plain_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, in_process) -> None:
    """The input record: a file a tool read beyond the scan (#492), a lost read permission (#597), srcly's own code (#825)."""
    from app.services import cache, inputs

    store = FindingsCache(tmp_path / "cache")
    extra = tmp_path / "shared-rules.js"
    extra.write_text("module.exports = 1;\n")

    class _Reader(_CountingTool):
        calls = 0

        def check(self):
            inputs.note(extra)
            return super().check()

    def again() -> int:
        collect(plain_repo, fingerprint=cache.fingerprint(plain_repo), tools=[_Reader(plain_repo)], cache=store)
        return _Reader.calls

    assert again() == 1 and again() == 1
    extra.write_text("module.exports = 22;\n")
    assert again() == 2 and again() == 2
    store.clear_memory()
    assert again() == 2  # the disk entry keeps the stamps too
    extra.write_text("module.exports = 22;\n")  # same size, so only its mtime moved: still a miss
    os.utime(extra, ns=(0, 10**9))
    assert again() == 3

    util = plain_repo / "pkg" / "util.py"
    util.chmod(0o200)
    try:
        assert again() == 4
    finally:
        util.chmod(0o644)

    monkeypatch.setattr(cache, "code_stamp", lambda: "an edited checkout")
    assert again() == 5 and again() == 5


def test_a_finished_job_is_reused_only_while_the_files_its_tools_read_hold(plain_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, in_process) -> None:
    """The app's job asks what the saved result asks, whether its own tools ran or the saved result answered it."""
    from app.services import cache
    from app.services.findings import jobs

    extra = tmp_path / "shared-rules.js"
    extra.write_text("module.exports = 1;\n")

    class _Reader(_CountingTool):
        calls = 0

        def check(self):
            inputs.note(extra)
            return super().check()

    monkeypatch.setattr(runner, "findings_cache", FindingsCache(tmp_path / "cache"))
    monkeypatch.setattr(runner, "plan_tools", lambda root, **_: [_Reader(root)])
    fingerprint = cache.fingerprint(plain_repo)

    def scan(manager: jobs.FindingsJobManager) -> jobs.FindingsJob:
        job = manager.start(plain_repo, fingerprint)
        assert job.wait(30) and job.result.status == "ok"
        return job

    first = jobs.FindingsJobManager()
    ran = scan(first)
    assert scan(first) is ran and _Reader.calls == 1
    restarted = jobs.FindingsJobManager()
    served = scan(restarted)
    assert scan(restarted) is served and _Reader.calls == 1
    extra.write_text("module.exports = 22;\n")
    assert scan(first) is not ran and _Reader.calls == 2
    assert scan(restarted) is not served and _Reader.calls == 2


def test_a_scan_that_joins_a_running_job_gets_the_files_as_they_are_when_it_asks(plain_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, in_process) -> None:
    """A file changed after the running tools read it: the job runs once more for the later scan, and only once, and
    never on other sources than its fingerprint names."""
    from app.services import cache
    from app.services.findings import jobs

    extra = tmp_path / "shared-rules.js"
    extra.write_text("module.exports = 1;\n")
    temp = plain_repo / "pkg" / "temp.py"
    manager = jobs.FindingsJobManager()
    fingerprint = cache.fingerprint(plain_repo)

    class _Reader(_CountingTool):
        calls = joins = changes = adds = 0

        def check(self):
            inputs.note(extra)
            now = type(self).calls
            if now < _Reader.changes:
                extra.write_text(f"module.exports = {'2' * (now + 2)};\n")
            if now < _Reader.joins:
                assert not manager.start(plain_repo, fingerprint).finished
            if now < _Reader.adds:
                temp.write_text("x = 1\n")
            return super().check()

    monkeypatch.setattr(runner, "findings_cache", FindingsCache(tmp_path / "cache"))
    monkeypatch.setattr(runner, "plan_tools", lambda root, **_: [_Reader(root)])

    def runs(joins: int, changes: int, adds: int = 0) -> int:
        _Reader.calls, _Reader.joins, _Reader.changes, _Reader.adds = 0, joins, changes, adds
        extra.write_text(f"module.exports = {joins}{changes};\n")
        os.utime(extra, ns=(0, (10 * joins + changes + 1) * 10**9))
        assert manager.start(plain_repo, fingerprint).wait(30)
        return _Reader.calls

    assert runs(joins=1, changes=0) == 1
    assert runs(joins=0, changes=1) == 1
    assert runs(joins=1, changes=1) == 2
    assert runs(joins=9, changes=9) == 2
    assert runs(joins=1, changes=1, adds=1) == 1
    temp.unlink()
    assert manager.start(plain_repo, fingerprint).wait(30) and _Reader.calls == 2


def test_an_edit_to_a_file_the_eslint_config_imports_reruns_eslint(tmp_path: Path) -> None:
    """#492: the config and the files it names sit above the scanned folder, so the scan fingerprint never sees them."""
    from app.services import cache

    web = (tmp_path / "web").resolve()
    root = web / "src"
    _write(root / "main.ts", "export const x = 1;\n")
    _write(web / "eslint.config.js", 'import shared from "../shared/rules";\nexport default [shared];\n')
    _write(tmp_path / "shared" / "rules.js", 'import base from "./base.json" with { type: "json" };\nexport default base;\n')
    _write(tmp_path / "shared" / "base.json", '{"rules": {}}\n')
    log = tmp_path / "runs.log"
    binary = _executable(tmp_path / "eslint", f'#!/bin/sh\necho run >> "{log}"\necho "[]"\n')
    store = FindingsCache(tmp_path / "cache")

    def runs() -> int:
        tool = typescript.EslintTool(root, web / "eslint.config.js", binary, web)
        collect(root, fingerprint=cache.fingerprint(root), tools=[tool], cache=store)
        return len(log.read_text().splitlines())

    assert runs() == 1 and runs() == 1
    _write(tmp_path / "shared" / "rules.js", 'import base from "./base.json" with { type: "json" };\nexport default {...base};\n')
    assert runs() == 2
    _write(tmp_path / "shared" / "base.json", '{"rules": {"eqeqeq": "error"}}\n')
    assert runs() == 3 and runs() == 3


@pytest.mark.parametrize("tool", ["eslint", "tsc", "casts"])
def test_an_install_at_the_workspace_root_reruns_a_package_check(tmp_path: Path, tool: str, in_process) -> None:
    """A workspace package has its own ``node_modules``, and the package manager's marker is only in the root's."""
    from app.services import cache
    from app.services.findings.copied_type_casts import CopiedTypeCastTool

    app = (tmp_path / "packages" / "app").resolve()
    _write(app / "main.ts", "export const x = 1;\n")
    _write(app / "tsconfig.json", "{}\n")
    _write(app / "eslint.config.js", "export default [];\n")
    (app / "node_modules" / ".bin").mkdir(parents=True)
    log = tmp_path / "runs.log"
    answer = {"eslint": "[]", "tsc": f"{app}/main.ts", "casts": '{"files": []}'}[tool]
    binary = _executable(tmp_path / tool, f"#!/bin/sh\necho run >> '{log}'\necho '{answer}'\n")
    store = FindingsCache(tmp_path / "cache")

    def runs() -> int:
        planned = {
            "eslint": lambda: typescript.EslintTool(app, app / "eslint.config.js", binary, app),
            "tsc": lambda: typescript.TscTool(app, app / "tsconfig.json", binary, app),
            "casts": lambda: CopiedTypeCastTool(app, app / "tsconfig.json", str(binary), app),
        }[tool]()
        collect(app, fingerprint=cache.fingerprint(app), tools=[planned], cache=store)
        return len(log.read_text().splitlines())

    assert runs() == 1 and runs() == 1
    _write(tmp_path / "node_modules" / ".modules.yaml", "layoutVersion: 5\n")
    assert runs() == 2 and runs() == 2
    _write(tmp_path / "node_modules" / ".modules.yaml", "layoutVersion: 5\nhoisted: {}\n")
    assert runs() == 3 and runs() == 3


def test_a_stage_during_a_run_never_caches_its_tier_under_the_old_index(tmp_path: Path, in_process) -> None:
    """#821: the key reads the index before the run, the tier reads it again inside. A stage between the two,
    then an unstage, must not serve the tier computed from the staged index."""
    import subprocess

    from app.services.findings import confidence

    repo = (tmp_path / "repo").resolve()
    _write(repo / "a.py", "x = 1\n")
    _write(repo / "b.py", "y = 2\n")
    git = lambda *a: subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True)  # noqa: E731
    git("init", "-q")
    git("add", "a.py")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")

    class _Tiering(_CountingTool):
        calls = 0
        stage = True

        def signature(self) -> str:
            return f"{super().signature()}|confidence={confidence.signature(self.root)}"

        def check(self):
            if type(self).stage:
                git("add", "b.py")  # the user stages while the run is going
            confidence._index(self.root)  # the tier's own read of the index
            return super().check()

    store = FindingsCache(tmp_path / "cache")
    collect(repo, fingerprint="fp", tools=[_Tiering(repo)], cache=store)
    git("reset", "-q", "b.py")  # unstaged again: the index the key was built from
    _Tiering.stage = False
    collect(repo, fingerprint="fp", tools=[_Tiering(repo)], cache=store)
    assert _Tiering.calls == 2  # main served the first run, whose tier saw b.py staged
