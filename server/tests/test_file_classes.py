import pytest

from app.services.file_classes import classify


@pytest.mark.parametrize(
    "path, expected",
    [
        ("server/app/run.py", "code"),
        ("client/src/App.tsx", "code"),
        ("server/tests/test_run.py", "test"),
        ("client/src/viz/layout.test.ts", "test"),
        ("docs/CODE_MAP.md", "docs"),
        ("public/styles.css", "style"),
        ("client/src/theme.scss", "style"),
        ("engine/test/integration/__snapshots__/golden.test.ts.snap", "fixture"),
        ("engine/examples/bad-ish-solid/src/App.tsx", "fixture"),
        ("client/src/dataflow/contract.generated.ts", "generated"),
        ("pnpm-lock.yaml", "generated"),
        ("public/vendor/chart.js", "vendored"),
        ("public/lib.min.js", "vendored"),
        (".github/workflows/ci.yml", "config"),
        ("docs/research/cases.tsv", "data"),
        ("app/prisma/schema.prisma", "data"),
        ("app/src/routes/admin/archive/snapshots/[id].tsx", "code"),
        ("app/tests/snapshots/home.png", "fixture"),
        ("src/snapshots/app.cpp", "code"),
        ("src/snapshots/case.expected", "fixture"),
        ("LICENSE", "docs"),
        ("packages/ui/COPYING", "docs"),
        ("LICENSE-MIT", "docs"),
        ("docs/flows/pipeline.dot", "docs"),
        ("docs/intent/diagram-a.draft", "docs"),
        ("Makefile", "config"),
        ("CODEOWNERS", "config"),
        (".githooks/pre-push", "code"),
        ("client/vite.config.ts", "config"),
        ("client/.storybook/main.ts", "config"),
        ("client/.eslintrc.cjs", "config"),
        ("client/src/Button.stories.tsx", "fixture"),
        ("client/e2e/playwright.config.ts", "test"),
        ("client/src/licenseCheck.ts", "code"),
    ],
)
def test_classify_by_path(path: str, expected: str) -> None:
    assert classify(path)[0] == expected


def test_srcly_toml_classes_override_by_glob(tmp_path) -> None:
    from app.services import size_budget

    (tmp_path / ".git").mkdir()
    (tmp_path / "srcly.toml").write_text('[classes]\nconfig = ["tools/**", "infra/*.ts"]\nfixture = "demo/**"\ncode = "CODEOWNERS"\n')
    # Without a root only the built-in rules apply; with one, the glob wins and the reason names it.
    assert classify("tools/gen/run.ts")[0] == "code"
    assert classify("tools/gen/run.ts", tmp_path) == ("config", 'srcly.toml [classes] config = "tools/**"')
    assert classify("infra/deep/x.ts", tmp_path)[0] == "code"  # `*` stays in one folder
    assert classify("demo/App.tsx::App", tmp_path)[0] == "fixture"
    assert classify("CODEOWNERS", tmp_path)[0] == "code"
    # A scan of a subfolder matches the same Git-root globs.
    (tmp_path / "tools").mkdir()
    assert classify("gen/run.ts", tmp_path / "tools")[0] == "config"
    # The size budget counts code only, so an overridden big file leaves it.
    big = tmp_path / "tools" / "big.ts"
    big.write_text("x" * (4 * size_budget.BUDGET_TOKENS + 400))
    (tmp_path / "big.ts").write_text(big.read_text())
    assert list(size_budget.measure(tmp_path)) == ["big.ts"]


def test_srcly_toml_problems_are_reported_and_subfolder_scans_agree(tmp_path) -> None:
    from app.services import srcly_config

    (tmp_path / ".git").mkdir()
    (tmp_path / "srcly.toml").write_text('classes = ["tools/**"]\n[layers]\nui = 3\n')
    config = srcly_config.load(tmp_path)
    assert config.classes == () and config.layers == ()
    assert any("classes must be a table" in e for e in config.errors)
    (tmp_path / "srcly.toml").write_bytes("[classes]\nconfig = ['x/**']\n".encode("utf-16"))
    assert classify("x/a.ts", tmp_path)[0] == "code" and srcly_config.load(tmp_path).errors == ("srcly.toml must be UTF-8",)
    # The built-in rules read the Git-root path: a file under tests/ is a test from any scan root.
    (tmp_path / "server" / "tests").mkdir(parents=True)
    assert classify("fake_engine.py", tmp_path / "server" / "tests")[0] == "test"
    assert classify("server/tests/fake_engine.py", tmp_path)[0] == "test"
