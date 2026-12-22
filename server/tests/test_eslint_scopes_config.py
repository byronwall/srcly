"""eslint's coverage (``typescript.eslint_scopes``) asks the project's own ESLint, file by file, then ``ToolRun.coverage``.

Expected states come from ESLint's flat config: a later block with ``files: ["scripts/**"]`` turning ``no-console``
off wins for those files; an ``ignores``-only block makes ESLint lint nothing there (``calculateConfigForFile`` gives
no config), so no rule ran on that file. Uses the ESLint srcly's engine installs (``engine/node_modules/eslint``).
"""

from pathlib import Path

import pytest

from app.services.dataflow.availability import ENGINE_DIR, locate_node
from app.services.findings import typescript
from app.services.findings.model import FindingsResult, ToolRun
from app.services.findings.projection import Projection

ESLINT = ENGINE_DIR / "node_modules" / "eslint"
CONFIG = """module.exports = [
  { ignores: ["gen/**"] },
  { rules: { "no-console": "error", "no-debugger": "warn", "no-alert": 0 } },
  { files: ["scripts/**"], rules: { "no-console": "off" } },
];
"""


def _fixture(root: Path) -> tuple[Path, list[str]]:
    if locate_node() is None or not ESLINT.is_dir():
        pytest.skip("needs Node and engine/node_modules/eslint")
    (root / "node_modules").mkdir(parents=True)
    (root / "node_modules" / "eslint").symlink_to(ESLINT.resolve())
    config = root / "eslint.config.cjs"
    config.write_text(CONFIG, encoding="utf-8")
    files = []
    for name in ("src/a.js", "src/b.js", "scripts/run.js", "gen/out.js"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("module.exports = 1;\n", encoding="utf-8")
        files.append(str(root / name))
    return config, files


def test_eslint_coverage_follows_each_files_config(tmp_path: Path):
    root = tmp_path.resolve()
    config, files = _fixture(root)
    scopes, reports = typescript.eslint_scopes(config, files, 60)
    assert scopes is not None and reports == ["no-console", "no-debugger"]
    run = ToolRun(id="eslint:eslint.config.cjs", tool="eslint", label="eslint (eslint.config.cjs)", source="project",
                  root=str(root), extensions=[".js"], files=files, scopes=scopes)

    def at(name: str, rule: str) -> str:
        return run.coverage(run.scope_index(str(root / name)), rule)[0]

    assert [at("src/a.js", r) for r in ("no-console", "no-debugger", "no-alert", "parse")] == ["measured", "measured", "off", "measured"]
    assert at("src/b.js", "no-console") == "measured"
    assert [at("scripts/run.js", r) for r in ("no-console", "no-debugger", "parse")] == ["off", "measured", "measured"]
    # An ignored file: ESLint lints nothing there.
    assert [at("gen/out.js", r) for r in ("no-console", "no-debugger", "parse")] == ["off", "off", "off"]

    # The projection reads it: a rule on reads 0, a rule the config turns off for the file reads N/A.
    run.rules = reports
    view = Projection(root, FindingsResult(root=str(root), status="ok", tools=[run]), None, frozenset(files))
    assert view.cell("no-debugger", at="src/a.js") == {"count": 0, "errors": 0, "state": "measured", "reason": ""}
    assert (view.cell("no-console", at="scripts")["count"], view.cell("no-console", at="scripts")["state"]) == (None, "off")


def test_eslint_coverage_with_no_file_or_no_node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.services.dataflow import availability

    root = tmp_path.resolve()
    config, files = _fixture(root)
    # Nothing linted: no rule of the config is on anywhere.
    assert typescript.eslint_scopes(config, [], 60)[1] == []
    # Without Node srcly cannot ask ESLint: coverage unknown, never a guess.
    monkeypatch.setattr(availability, "locate_node", lambda: None)
    assert typescript.eslint_scopes(config, files, 60) == (None, None)
