"""The UI rules on ``rule_fixtures/ui``: a line that must be found names its rule after ``want:``; every other line is quiet."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from app.run import main
from app.services.findings import listing, ui
from app.services.findings.model import FindingsResult
from app.services.findings.tools import run

FIXTURE = Path(__file__).parent / "rule_fixtures" / "ui"


@pytest.mark.parametrize("name", ["look.tsx", "look.css", "nested.scss"])
def test_each_rule_finds_the_marked_lines_only(name: str):
    source = (FIXTURE / name).read_text(encoding="utf-8")
    want = {(i, r) for i, line in enumerate(source.splitlines(), 1) for r in re.findall(r"want: ([\w-]+)", line)}
    assert {r for _, r in want} <= set(ui.RULES)
    assert {(f.line, f.rule) for f in ui.check_source(name, source.encode(), "srcly-ui")} == want


def _repo(tmp_path: Path, toml: str) -> Path:
    root = tmp_path.resolve() / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "a.css").write_text(".x { text-transform: uppercase; border-left: 3px solid red; }\n", encoding="utf-8")
    (root / "srcly.toml").write_text(toml, encoding="utf-8")
    return root


def test_only_the_rules_the_project_names_run(tmp_path: Path, capsys):
    root = _repo(tmp_path, '[ui]\nrules = ["left-accent"]\n')
    main(["findings", str(root), "--summary", "--rule", "left-accent", "--rule", "all-caps-label"])
    out = capsys.readouterr().out
    assert out.startswith("left-accent: 1\nall-caps-label: N/A (srcly.toml [ui] rules does not name all-caps-label")
    (root / "srcly.toml").write_text("[classes]\n", encoding="utf-8")
    assert ui.plan(root) == []


def test_a_file_no_rule_reads_is_named(tmp_path: Path):
    root = _repo(tmp_path, '[ui]\nrules = ["left-accent"]\n')
    (root / "b.vue").write_text("<template><p class='uppercase'>a</p></template>\n", encoding="utf-8")
    [tool] = ui.plan(root)
    assert run(tool)[0].notes["left-accent"].startswith("1 Vue, Svelte or Astro file not read")


def test_a_misspelled_rule_is_not_checked_not_clean(tmp_path: Path):
    [tool] = ui.plan(_repo(tmp_path, '[ui]\nrules = ["left-accent", "all-caps"]\n'))
    tool_run, found = run(tool)
    assert [f.rule for f in found] == ["left-accent"]
    assert set(tool_run.unchecked) == {"weight-on-select", "all-caps-label"}
    result = FindingsResult(root=str(tool.root), status="ok", tools=[tool_run], findings=found)
    [row] = listing.build(tool.root, result, [tool], ["all-caps-label"])["rules"]
    assert row["count"] is None and "all-caps is not a UI rule" in row["reason"]
