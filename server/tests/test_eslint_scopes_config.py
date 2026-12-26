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


def test_a_rule_a_files_own_comment_turns_off_is_not_measured(tmp_path: Path):
    """#1148: ESLint reports nothing for it there, so 0 would hide what it skipped."""
    root = tmp_path.resolve()
    config, _ = _fixture(root)
    config.write_text(CONFIG.replace("];", '  { files: ["locked.js"], linterOptions: { noInlineConfig: true } },\n];'), encoding="utf-8")
    texts = {
        "off.js": '"use strict";\n// first\n/* eslint-disable no-console -- it prints, no-debugger */\n',
        "all.js": "#!/usr/bin/env node\n/* eslint-disable */\n",
        "part.js": "/* eslint-disable */\nfoo();\n/* eslint-enable no-console */\n",
        "set.js": 'foo();\n/* eslint no-console: "off", no-debugger: 2 */\n',
        "late.js": "foo();\n/* eslint-disable no-console */\n",
        "line.js": "/* eslint-disable-next-line no-console */\nfoo();\n",
        "locked.js": "/* eslint-disable no-console */\n",
        # #1230: these comments hide a real finding, so the 0 it leaves is a lower bound.
        "hides.js": "// eslint-disable-next-line no-console\nconsole.log(1);\nconsole.log(2); // eslint-disable-line\n",
        "after.js": "foo();\n/* eslint-disable */\nconsole.log(1);\n",
        "whole.js": "/* eslint-disable no-console */\nconsole.log(1);\n",
    }
    for name, text in texts.items():
        (root / name).write_text(text, encoding="utf-8")
    files = [str(root / n) for n in texts]
    tool = typescript.EslintTool(root, config, ESLINT / "bin" / "eslint.js", root)
    findings, checked = tool.check()
    assert set(files) <= set(checked) and not [f for f in findings if f.rule == "no-console"]
    scopes, reports = tool.scopes, tool.reports
    run = ToolRun(id="eslint", tool="eslint", label="eslint", source="project", root=str(root), extensions=[".js"], files=files, scopes=scopes, rules=reports)
    got = {n: tuple(run.coverage(run.scope_index(str(root / n)), r)[0] for r in ("no-console", "no-debugger", "parse")) for n in texts}
    assert got == {
        "off.js": ("off", "measured", "measured"), "all.js": ("off", "off", "measured"), "part.js": ("partial", "off", "measured"),
        "set.js": ("off", "measured", "measured"), "late.js": ("measured",) * 3, "line.js": ("measured",) * 3, "locked.js": ("measured",) * 3,
        "hides.js": ("partial", "measured", "measured"), "after.js": ("partial", "measured", "measured"), "whole.js": ("off", "measured", "measured"),
    }
    assert "hides 2 of its no-console findings" in run.coverage(run.scope_index(str(root / "hides.js")), "no-console")[1]


def test_eslint_coverage_with_no_file_or_no_node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.services.dataflow import availability

    root = tmp_path.resolve()
    config, files = _fixture(root)
    # Nothing linted: no rule of the config is on anywhere.
    assert typescript.eslint_scopes(config, [], 60)[1] == []
    # Without Node srcly cannot ask ESLint: coverage unknown, never a guess.
    monkeypatch.setattr(availability, "locate_node", lambda: None)
    assert typescript.eslint_scopes(config, files, 60) == (None, None)
