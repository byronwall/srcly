"""srcly mutate's warm Vitest worker beside Tailwind's Vite plugin: warm while no test loads a stylesheet, else cold."""

import json
import subprocess
from pathlib import Path

import pytest

from app.services.mutate import command

MODULES = Path(__file__).resolve().parents[2] / "client" / "node_modules"
pytestmark = pytest.mark.skipif(not (MODULES / "vitest").exists() or not (MODULES / "@tailwindcss" / "vite").exists(),
                                reason="needs the client's Vitest and Tailwind (pnpm install in client/)")
SHELF = "export function label(count) {\n  if (count > 3) return 'text-red-500';\n  return 'text-green-500';\n}\n"
TEST = '''import { test, expect } from "vitest";
import { label } from "./shelf.js";
IMPORT
test("label", () => {
  expect(label(5)).toBe("text-red-500");
  expect(label(1)).toBe("text-green-500");
});
'''
REAL = 'import tailwindcss from "@tailwindcss/vite";\nexport default { plugins: [tailwindcss()], test: {} };\n'


@pytest.fixture
def mutate(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    shop = tmp_path / "shop"
    (shop / "node_modules" / ".bin").mkdir(parents=True)
    (shop / "node_modules" / "@tailwindcss").mkdir()
    for name in ("vitest", "tailwindcss", "@tailwindcss/vite"):
        (shop / "node_modules" / name).symlink_to((MODULES / name).resolve())
    (shop / "node_modules" / ".bin" / "vitest").symlink_to((MODULES / "vitest").resolve() / "vitest.mjs")
    (shop / "package.json").write_text('{"name": "shop", "private": true, "type": "module"}')
    (shop / ".gitignore").write_text("node_modules\n")
    (shop / "shelf.js").write_text(SHELF)
    (shop / "styles.css").write_text('@import "tailwindcss";\n')
    monkeypatch.chdir(shop)

    def run(config=REAL, css="", **kw) -> dict:
        (shop / "vitest.config.js").write_text(config)
        (shop / "shelf.test.js").write_text(TEST.replace("IMPORT", css))
        subprocess.run(["git", "init", "-q"], check=True)
        subprocess.run(["git", "add", "-A"], check=True)
        assert command.run("shelf.js:label", ["node_modules/.bin/vitest", "run"], tests=["shelf.test.js"], fmt="json", **kw) == 0
        return json.loads(capsys.readouterr().out)

    return run


def test_tests_that_load_no_stylesheet_run_warm_and_agree_with_cold(mutate):
    warm, cold = mutate(), mutate(cold=True)
    assert warm["runner"] == "warm vitest", warm["notes"]
    verdicts = [[(r["kind"], r["id"], r["outcome"]) for r in res["rows"]] for res in (warm, cold)]
    assert verdicts[0] == verdicts[1] and warm["counts"]["killed"] > 0


def test_a_test_that_loads_a_stylesheet_runs_cold(mutate):
    res = mutate(css='import "./styles.css";')
    assert res["runner"] == "cold" and any("loads styles.css, which Tailwind builds" in n for n in res["notes"]), res["notes"]


@pytest.mark.parametrize("name, hook", [
    ("scan", "configureServer(server) { server.shop = 1; }"),
    ("scan", "buildStart() {}"),
    ("scan", "configureServer(server) { const all = []; all.push(server); }"),
    # Tailwind 4.0.0 to 4.0.7: the list is kept by a plugin that also reads every module.
    ("scan", "configureServer(server) { all.push(server); }, transform(code) { all.push(code); }"),
    ("generate:serve", "hotUpdate({ file }) { all.push(file); }"),
])
def test_a_hook_that_was_not_read_runs_cold_under_tailwinds_name(mutate, name, hook):
    res = mutate(config=f'const all = [];\nexport default {{ plugins: [{{ name: "@tailwindcss/vite:{name}", {hook} }}], test: {{}} }};\n')
    assert res["runner"] == "cold" and any("a hook that runs once per server" in n for n in res["notes"]), res["notes"]
