import json
from pathlib import Path

from app.run import main
from app.services import packages
from app.services import reporting
from app.services.deps.typescript_deps import TsModuleResolver
from app.services.findings import listing, typescript
from app.services.findings.runner import collect, plan_tools
from app.services.findings.tools import run


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def monorepo(root: Path) -> Path:
    """An npm workspace with a library built by tsup into dist/, and an example app that was never installed."""
    (root / ".git").mkdir()
    write(root, "package.json", json.dumps({"name": "repo", "private": True, "workspaces": ["packages/*"]}))
    write(root, "node_modules/typescript/package.json", '{"name": "typescript", "version": "5.4.5"}')
    write(root, "node_modules/vitest/package.json", '{"name": "vitest", "version": "3.0.0"}')
    lib = {
        "name": "lib",
        "exports": {
            ".": {"types": "./dist/index.d.ts", "import": "./dist/index.js", "require": "./dist/index.cjs"},
            "./extra": "./dist/extra.js",
            "./parts/*": {"import": "./dist/parts/*.js"},
            "./style.css": "./dist/style.css",
        },
        "bin": {"lib-cli": "./dist/cli/main.js"},
        "types": "./dist/index.d.ts",
        "scripts": {"build": "tsup --dts", "check-types": "tsgo --noEmit", "test": "vitest run"},
        "devDependencies": {"typescript": "~5.4.5", "vitest": "^3.0.0"},
    }
    write(root, "packages/lib/package.json", json.dumps(lib))
    write(root, "packages/lib/entries.json", json.dumps({"entries": {"index": "src/index.ts", "extra": "src/extra.ts", "parts/a": "src/parts/a.ts"}}))
    write(
        root,
        "packages/lib/tsup.config.ts",
        'import { defineConfig } from "tsup";\nimport { entries } from "./entries.json";\n'
        "export default defineConfig([\n"
        '  { entry: { ...entries, worker: "src/worker.ts" }, outDir: "dist", dts: false },\n'
        '  // the command\n  { entry: { main: "src/cli.ts" }, outDir: "dist/cli" },\n]);\n',
    )
    write(root, "packages/lib/vitest.config.ts", "export default {};\n")
    for name in ("index", "extra", "parts/a", "worker", "cli"):
        write(root, f"packages/lib/src/{name}.ts", "export const x = 1;\n")
    app = {"name": "app", "private": True, "main": "./dist/main.js", "dependencies": {"react": "^19.0.0"}, "scripts": {"build": "vite build"}}
    write(root, "examples/app/package.json", json.dumps(app))
    write(root, "examples/app/dist/main.js", "export {};\n")
    write(root, "examples/app/tsconfig.json", '{ "include": ["src"] }\n')
    write(root, "examples/app/src/main.ts", 'import React from "react";\n')
    return root



def test_a_command_line_tsup_build_and_a_root_declaration_dir_map_entries(tmp_path: Path):
    """#720: tsup configured only by its command, and declarations a workspace-root tsconfig writes into a package (Draftably)."""
    root = tmp_path.resolve()
    (root / ".git").mkdir()
    write(root, "package.json", json.dumps({"name": "repo", "private": True, "workspaces": ["packages/*"]}))
    cli = {
        "name": "cli",
        "bin": {"cli": "./dist/main.js"},
        "exports": {".": {"types": "./dist/index.d.ts", "import": "./dist/index.js"}, "./node": "./out/node.mjs", "./raw": "./dist/raw.js"},
        "scripts": {"build": "tsup src/index.ts src/main.ts --format esm --dts && pnpm tsup --entry.node src/node/entry.ts -d out --format esm"},
    }
    write(root, "packages/cli/package.json", json.dumps(cli))
    for name in ("index", "main", "node/entry", "raw"):
        write(root, f"packages/cli/src/{name}.ts", "export const x = 1;\n")
    editor = {"name": "@draftably/editor", "exports": {".": {"types": "./dist/types/src/editor/mount.d.ts", "import": "./dist/index.js"}, "./types-js": "./dist/types/src/editor/mount.js"}}
    write(root, "packages/editor/package.json", json.dumps(editor))
    write(root, "tsconfig.json", '{ "compilerOptions": { "strict": true, "noEmit": true } }\n')
    write(
        root,
        "tsconfig.editor.json",
        '{ "extends": "./tsconfig.json", "compilerOptions": { "noEmit": false, "declaration": true, "emitDeclarationOnly": true,'
        ' "declarationDir": "packages/editor/dist/types", "rootDir": "." }, "include": ["src/editor/mount.tsx"] }\n',
    )
    write(root, "src/editor/mount.tsx", "export const mount = 1;\n")

    found = {p.path: p for p in packages.find_packages(root)}
    assert [(e.key, e.source, e.via) for e in found["packages/cli"].entries] == [
        (".", "packages/cli/src/index.ts", "package.json scripts tsup"),
        ("./node", "packages/cli/src/node/entry.ts", "package.json scripts tsup"),
        # The command names no `raw` entry: nothing builds it.
        ("./raw", None, ""),
        ("bin:cli", "packages/cli/src/main.ts", "package.json scripts tsup"),
    ]
    assert [(e.key, e.source, e.via) for e in found["packages/editor"].entries] == [
        (".", "src/editor/mount.tsx", "tsconfig.editor.json declarationDir"),
        # declarationDir holds declarations only.
        ("./types-js", None, ""),
    ]

def test_the_package_model_maps_entries_to_source_and_names_what_is_not_installed(tmp_path: Path, capsys):
    root = monorepo(tmp_path.resolve())
    found = {p.path: p for p in packages.find_packages(root)}
    assert sorted(found) == [".", "examples/app", "packages/lib"]

    lib = found["packages/lib"]
    assert (lib.name, lib.workspace, lib.installed) == ("lib", ".", "yes")
    assert [(e.key, e.source) for e in lib.entries] == [
        (".", "packages/lib/src/index.ts"),
        ("./extra", "packages/lib/src/extra.ts"),
        ("./parts/a", "packages/lib/src/parts/a.ts"),
        ("./style.css", None),
        # The config says `dts: false`, but the build script's `--dts` writes declarations.
        ("types", "packages/lib/src/index.ts"),
        ("bin:lib-cli", "packages/lib/src/cli.ts"),
    ]
    assert lib.entries[0].via == "tsup.config.ts + entries.json"
    assert "not a script file" in lib.entries[3].reason
    # A file tsup builds but no entry names is not public.
    assert "packages/lib/src/worker.ts" not in lib.entry_files
    assert (lib.test_runner, lib.test_config) == ("vitest", "packages/lib/vitest.config.ts")
    assert list(lib.checks) == ["check-types", "build"]
    assert (lib.typescript, lib.type_checker, lib.knows_newer_options()) == ("5.4.5", "tsgo", True)

    app = found["examples/app"]
    assert (app.workspace, app.installed, app.missing, app.typescript) == (None, "no", ("react",), "5.4.5")
    assert packages.owner(list(found.values()), root / "examples/app/src/main.ts", root) is app

    # A built file that no build config maps is not taken as source.
    assert app.entries[0].source is None and "no tsup config or tsconfig outDir" in app.entries[0].reason

    # tsc plans the app as a check that does not run, so every output names it; it is not a clean 0.
    skipped = next(t for t in typescript.plan(root, root) if t.label == "tsc (examples/app/tsconfig.json)")
    tool_run, _ = run(skipped)
    assert (tool_run.status, tool_run.reason) == ("na", "tsc (examples/app/tsconfig.json) not run: skipped: not installed (examples/app has no node_modules; 1 dependencies missing: react)")
    # findings and the report read one plan, so both name the skip.
    tools = plan_tools(root, stop=root)
    result = collect(root, tools=tools, use_cache=False)
    summary = listing.build(root, result, tools)
    assert summary["partial"] and "tsc (examples/app/tsconfig.json) not run: skipped: not installed" in summary["reason"]
    assert "tsc (examples/app/tsconfig.json) N/A (tsc (examples/app/tsconfig.json) not run: skipped" in reporting._checks_line(result.info())

    main(["explain", str(root), "--packages"])
    table = capsys.readouterr().out
    assert "| packages/lib " in table and "5 of 6 mapped" in table and "5.4.5; checks with tsgo" in table
    assert "no (missing 1: react)" in table
    main(["explain", str(root), "--packages", "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    assert [p["path"] for p in data["packages"]] == [".", "examples/app", "packages/lib"]


def test_formatter_evidence_is_scoped_to_each_package_and_absence_is_only_advice(tmp_path: Path):
    # #875: vary one signal at a time and read the scope and evidence from the model.
    (tmp_path / ".git").mkdir()
    write(tmp_path, "package.json", json.dumps({"name": "repo", "private": True, "workspaces": ["apps/*"]}))
    write(tmp_path, "apps/plain/package.json", json.dumps({"name": "plain", "scripts": {"lint": "eslint ."}, "devDependencies": {"prettier": "3"}}))
    write(tmp_path, "solo/package.json", json.dumps({"name": "solo", "scripts": {"format": "prettier --check src"}}))
    write(tmp_path, "ci/package.json", json.dumps({"name": "ci"}))
    write(tmp_path, "md/package.json", json.dumps({"name": "md", "scripts": {"fmt:docs": "prettier --check '**/*.md' docs/"}}))
    write(tmp_path, ".github/workflows/ci.yml", "jobs:\n  fmt:\n    runs-on: x\n    steps:\n      - run: npx prettier --check src\n        working-directory: ci\n")

    def status() -> dict:
        packages._cache.clear()
        return {p.path: p.formatter for p in packages.find_packages(tmp_path, tmp_path)}

    got = status()
    # A lint script or a prettier dependency is no evidence; a Markdown-only check is none either.
    assert got["apps/plain"] == {"status": "none", "evidence": []} and got["md"]["status"] == "none"
    assert got["solo"]["evidence"] == [{"kind": "script", "path": "solo/package.json", "detail": "format: prettier --check src", "scope": "package"}]
    assert got["ci"]["evidence"] == [{"kind": "ci", "path": ".github/workflows/ci.yml", "detail": "npx prettier --check src", "scope": "package"}]
    assert [a.split(":")[0] for a in packages.formatter_advisories(packages.find_packages(tmp_path, tmp_path))] == [".", "apps/plain", "md"]

    # A workspace member inherits the root config.
    write(tmp_path, ".prettierrc.json", "{}")
    got = status()
    assert got["apps/plain"]["evidence"] == [{"kind": "config", "path": ".prettierrc.json", "detail": ".prettierrc.json", "scope": "workspace root ."}]
    # A config that does not parse, or a reusable workflow, makes the check incomplete, never "none".
    write(tmp_path, ".prettierrc.json", "{not json")
    assert status()["apps/plain"]["status"] == "incomplete"
    (tmp_path / ".prettierrc.json").unlink()
    write(tmp_path, ".github/workflows/lint.yml", "jobs:\n  shared:\n    uses: org/repo/.github/workflows/fmt.yml@main\n")
    got = status()
    assert got["md"]["status"] == "incomplete" and got["solo"]["status"] == "found"
    assert "org/repo/.github/workflows/fmt.yml@main" in got["md"]["unread"][0]


def test_tshy_output_maps_to_src_and_a_tsconfig_exclude_is_not_published(tmp_path: Path):
    """PR #1194 findings: tshy writes dist/esm from src with no tsconfig to say so; `exclude` keeps tests out of `*`."""
    root = tmp_path.resolve()
    (root / ".git").mkdir()
    write(root, "package.json", json.dumps({"name": "repo", "private": True, "workspaces": ["packages/*"]}))
    tshy = {
        "name": "tshy-lib",
        "tshy": {"esmDialects": ["browser"], "commonjsDialects": ["webpack"]},
        "exports": {"./esm": "./dist/esm/index.js", "./cjs": "./dist/commonjs/index.js", "./browser": "./dist/browser/index.js", "./webpack": "./dist/webpack/index.js"},
    }
    write(root, "packages/tshy/package.json", json.dumps(tshy))
    write(root, "packages/tshy/src/index.ts", "export const x = 1;\n")
    write(root, "packages/star/package.json", json.dumps({"name": "star", "exports": {"./*": "./dist/*.js"}}))
    write(root, "packages/star/tsconfig.json", '{ "compilerOptions": { "outDir": "dist", "rootDir": "src" }, "exclude": ["**/*.test.ts", "src/tests"] }\n')
    # `exclude` in a base config counts, from the base's own folder.
    write(root, "tsconfig.base.json", '{ "exclude": ["**/*.test.ts", "**/tests"] }\n')
    write(root, "packages/based/package.json", json.dumps({"name": "based", "exports": {"./*": "./dist/*.js"}}))
    write(root, "packages/based/tsconfig.json", '{ "extends": "../../tsconfig.base.json", "compilerOptions": { "outDir": "dist", "rootDir": "src" } }\n')
    for package in ("star", "based"):
        for name in ("a", "a.test", "tests/b", "mytests/c"):
            write(root, f"packages/{package}/src/{name}.ts", "export const x = 1;\n")

    # #1255: a package that names its entries only in `tshy.exports` was never built.
    write(root, "packages/unbuilt/package.json", json.dumps({"name": "unbuilt", "tshy": {"exports": {".": "./src/index.ts"}}}))
    write(root, "packages/unbuilt/src/index.ts", "export const x = 1;\n")

    found = {p.path: p for p in packages.find_packages(root)}
    assert [(e.key, e.source) for e in found["packages/unbuilt"].entries] == [(".", "packages/unbuilt/src/index.ts")]
    # `findings` reads the same folders, so both commands name the same source.
    for package, value in (("tshy", "./dist/browser/index.js"), ("tshy", "./dist/webpack/index.js"), ("unbuilt", "./src/index.ts")):
        folder = root / "packages" / package
        source = folder / "src/index.ts"
        assert TsModuleResolver(root, {source}).package_entries(folder) >= {source}, package
        assert TsModuleResolver(root, {source}).output_source(folder, value) == [source], value
    assert [(e.key, e.source, e.via) for e in found["packages/tshy"].entries] == [
        (key, "packages/tshy/src/index.ts", "package.json tshy") for key in ("./esm", "./cjs", "./browser", "./webpack")
    ]
    for package in ("star", "based"):
        assert [e.key for e in found[f"packages/{package}"].entries] == ["./a", "./mytests/c"]
