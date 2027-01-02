"""What a failed checker's reason says (``tools.first_line``): plain text, with the causes the tool printed under it."""

import pytest

from app.services.findings import ruff
from app.services.findings.tools import first_line, run

COLOURED = (
    "\x1b[1;31mruff failed\x1b[0m\n"
    "  \x1b[1mCause:\x1b[0m Failed to parse shop/pyproject.toml\n"
    "  \x1b[1mCause:\x1b[0m TOML parse error at line 2, column 15\n"
    "  |\n"
    '2 | line-length = "wide"\n'
)


def test_colour_codes_are_dropped_and_the_causes_are_kept():
    assert first_line(COLOURED) == "ruff failed; Cause: Failed to parse shop/pyproject.toml; Cause: TOML parse error at line 2, column 15"


def test_output_with_no_cause_gives_its_first_line():
    assert first_line("\n\x1b[31merror:\x1b[0m no such file\nsee the docs\n") == "error: no such file"
    assert first_line("") == ""


def test_a_long_cause_does_not_push_the_next_one_out():
    reason = first_line(f"ruff failed\n  Cause: {'x' * 900}\n  Cause: unclosed character class\n")
    assert reason.endswith("; Cause: unclosed character class") and len(reason) < 400


@pytest.mark.parametrize("config, cause", [
    ('[tool.ruff.lint]\nselect = ["NOPE"]\n', "Unknown rule selector `NOPE`"),
    ('[tool.ruff]\nline-length = "wide"\n', "TOML parse error at line 2"),
])
def test_ruff_on_a_bad_config_says_why_in_plain_text(tmp_path, config, cause):
    binary = ruff.ruff_bin()
    if binary is None:
        pytest.skip("needs ruff")
    root = tmp_path.resolve()
    (root / "pyproject.toml").write_text(config)
    (root / "cart.py").write_text("total = 0\n")
    result, _ = run(ruff.RuffTool(root, binary, ruff.project_configs(root, root)))
    assert not result.ok
    assert "Cause:" in result.reason and cause in result.reason
    assert "\x1b" not in result.reason
