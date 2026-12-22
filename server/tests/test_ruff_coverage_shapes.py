"""ruff's coverage on more ``per-file-ignores`` shapes, held to ruff itself (as ``test_ruff_coverage``), and the CLI's status.

Where ruff reports a rule, its coverage must say measured; where ruff stays silent, off. Shapes: ``**`` inside a
path, ``?``, a class ``[0-9]``, a negated class ``[!ab]``, and a nested config that ruff applies to its own folder.
A pattern srcly cannot translate (nested alternatives, a class that opens with ``]``) leaves its rules unknown
under that config, never measured.
"""

import json

import pytest

from app.services.findings import ruff
from app.services.findings.tools import run

ROOT = """
[tool.ruff.lint]
select = ["F"]

[tool.ruff.lint.per-file-ignores]
"lib/**/gen_*.py" = ["F401"]
"mod?.py" = ["F401"]
"num[0-9].py" = ["F401"]
"[!ab]*/keep.py" = ["F841"]
"""
SUB = """
[tool.ruff.lint]
select = ["F"]

[tool.ruff.lint.per-file-ignores]
"inner/*.py" = ["F841"]
"""
FILES = ["lib/gen_a.py", "lib/deep/gen_b.py", "lib/other.py", "mod1.py", "mod.py", "mod12.py", "num3.py", "num[.py", "numx.py",
         "a1/keep.py", "c1/keep.py", "cx/deep/keep.py", "sub/x.py", "sub/inner/y.py"]
UNREAD = """
[tool.ruff.lint]
select = ["F"]

[tool.ruff.lint.per-file-ignores]
"{a,{b,c}}/x.py" = ["F401"]
"[]abc].py" = ["F841"]
"""
CODE = "import os\n\n\ndef f():\n    unused = 1\n"


def _repo(root, configs: dict[str, str], files: list[str]):
    binary = ruff.ruff_bin()
    if binary is None:
        pytest.skip("needs ruff")
    for name, text in {**configs, **{f: CODE for f in files}}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    tool = ruff.RuffTool(root, binary, ruff.project_configs(root, root))
    result, findings = run(tool)
    assert result.ok and result.scopes is not None, result.reason
    return result, {(f.path, f.rule) for f in findings}


def test_ruff_coverage_matches_ruff_on_more_shapes_and_a_nested_config(tmp_path, capsys):
    root = tmp_path.resolve()
    result, reported = _repo(root, {"pyproject.toml": ROOT, "sub/pyproject.toml": SUB}, FILES)
    seen = {}
    for name in FILES:
        path = str(root / name)
        for rule in ("F401", "F841"):
            seen[(name, rule)] = (result.coverage(result.scope_index(path), rule)[0], (path, rule) in reported)
    wrong = {k: v for k, v in seen.items() if (v[0] == "measured") != v[1]}
    assert wrong == {}, f"(coverage state, ruff reported it) that disagree: {wrong}"
    assert {v for v in seen.values()} == {("measured", True), ("off", False)}

    # The CLI's JSON status for a rule the config turns off in a folder: not-applicable, never a clean 0 (X1).
    from app.run import main

    main(["findings", str(root / "c1"), "--rule", "F841", "--format", "json"])
    (entry,) = json.loads(capsys.readouterr().out)["rules"]
    assert (entry["count"], entry["status"]) == (None, "not-applicable") and "per-file-ignores" in entry["reason"]


def test_a_pattern_srcly_cannot_read_leaves_its_rules_unknown(tmp_path):
    root = tmp_path.resolve()
    result, _ = _repo(root, {"pyproject.toml": UNREAD}, ["a/x.py", "b/x.py", "d/x.py", "abc.py"])
    for name in ("a/x.py", "b/x.py", "d/x.py", "abc.py"):
        at = result.scope_index(str(root / name))
        assert [result.coverage(at, rule)[0] for rule in ("F401", "F841", "F811")] == ["unknown", "unknown", "measured"], name
        assert "per-file-ignores" in result.coverage(at, "F401")[1]


def test_ruff_coverage_follows_lint_exclude_and_an_escaped_pattern(tmp_path):
    # #1150: `lint.exclude` counts from the config that sets it, and matches a file, never a folder above it.
    root = tmp_path.resolve()
    top = """
[tool.ruff.lint]
select = ["F"]
exclude = ["gen/*.py", "old", "sub/keep.py"]

[tool.ruff.lint.per-file-ignores]
'back\\*.py' = ["F401"]
"""
    files = ["gen/a.py", "gen/deep/b.py", "old/c.py", "sub/keep.py", "sub/gen/d.py", "back*.py", "backx.py"]
    result, reported = _repo(root, {"pyproject.toml": top, "sub/ruff.toml": 'extend = "../pyproject.toml"\n'}, files)
    seen = {(n, r): (result.coverage(result.scope_index(str(root / n)), r)[0], (str(root / n), r) in reported) for n in files for r in ("F401", "F841")}
    assert {k: v for k, v in seen.items() if (v[0] == "measured") != v[1]} == {}
    assert [seen[(n, "F401")][1] for n in files] == [False, False, True, False, True, False, True]


def test_a_python_file_ruff_cannot_parse_is_unread(tmp_path):
    root = tmp_path.resolve()
    binary = ruff.ruff_bin()
    if binary is None:
        pytest.skip("needs ruff")
    (root / "ruff.toml").write_text('target-version = "py39"\n[lint]\nselect = ["F"]\n')
    (root / "broken.py").write_text("import os\ndef f(:\n    x = 1\n")
    (root / "newer.py").write_text("match 1:\n    case 1:\n        pass\n")  # too new for py39, but it parses
    result, _ = run(ruff.RuffTool(root, binary, ruff.project_configs(root, root)))
    assert result.unread == {str(root / "broken.py"): "parse error at line 2"}
