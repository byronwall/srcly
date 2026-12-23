"""The UI rules on ``rule_fixtures/ui``: a line that must be found names its rule after ``want:``; every other line is quiet."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services.findings import ui
from app.services.findings.tools import run

FIXTURE = Path(__file__).parent / "rule_fixtures" / "ui"


@pytest.mark.parametrize("name", ["look.tsx", "look.css", "nested.scss"])
def test_each_rule_finds_the_marked_lines_only(name: str):
    source = (FIXTURE / name).read_text(encoding="utf-8")
    want = {(i, r) for i, line in enumerate(source.splitlines(), 1) for r in re.findall(r"want: ([\w-]+)", line)}
    assert {r for _, r in want} <= set(ui.RULES)
    assert {(f.line, f.rule) for f in ui.check_source(name, source.encode(), "srcly-ui")} == want


def test_a_file_no_rule_reads_is_named(tmp_path: Path):
    (tmp_path / "a.css").write_text(".x { border-left: 3px solid red }\n", encoding="utf-8")
    (tmp_path / "b.vue").write_text("<template><p class='uppercase'>a</p></template>\n", encoding="utf-8")
    assert run(ui.UiTool(tmp_path))[0].notes["left-accent"].startswith("1 Vue, Svelte or Astro file not read")
