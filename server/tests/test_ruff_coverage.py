"""ruff's coverage (``RuffTool.coverage``) is held to ruff itself: srcly matches ``per-file-ignores`` globs, ruff decides.

Every file of the fixture breaks F401 and F841. Where ruff reports a rule, its coverage must say measured; where
ruff stays silent, off. The patterns cover the shapes srcly translates: ``**``, a basename, ``**/`` inside,
alternatives, a negated pattern, and ``*`` crossing ``/``.
"""

import pytest

from app.services.findings import ruff
from app.services.findings.tools import run

PYPROJECT = """
[tool.ruff.lint]
select = ["F"]

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["F401"]
"__init__.py" = ["F401"]
"**/gen_*.py" = ["F401"]
"{alpha,beta}/x.py" = ["F401"]
"!src/**" = ["F841"]
"scripts/*.py" = ["F401"]
"""
FILES = ["src/app.py", "src/__init__.py", "src/pkg/__init__.py", "src/pkg/gen_models.py", "src/pkg/core.py", "tests/test_a.py",
         "tests/deep/test_b.py", "alpha/x.py", "beta/x.py", "gamma/x.py", "scripts/run.py", "scripts/sub/deep.py"]


def test_ruff_coverage_matches_what_ruff_reports(tmp_path):
    binary = ruff.ruff_bin()
    if binary is None:
        pytest.skip("needs ruff")
    (tmp_path / "pyproject.toml").write_text(PYPROJECT)
    for name in FILES:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("import os\n\n\ndef f():\n    unused = 1\n")
    tool = ruff.RuffTool(tmp_path.resolve(), binary, [tmp_path.resolve() / "pyproject.toml"])
    result, findings = run(tool)
    assert result.ok and result.scopes is not None, result.reason
    reported = {(f.path, f.rule) for f in findings}
    seen = {}
    for name in FILES:
        path = str(tmp_path.resolve() / name)
        for rule in ("F401", "F841"):
            state, _ = result.coverage(result.scope_index(path), rule)
            seen[(name, rule)] = (state, (path, rule) in reported)
    wrong = {k: v for k, v in seen.items() if (v[0] == "measured") != v[1]}
    assert wrong == {}, f"(coverage state, ruff reported it) that disagree: {wrong}"
    # The fixture reaches both answers for both rules.
    assert {v for v in seen.values()} == {("measured", True), ("off", False)}
