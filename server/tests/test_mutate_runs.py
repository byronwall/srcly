"""srcly mutate's run half: which verdicts count, on small pytest projects."""

import json
import subprocess
import sys

import pytest

from app.services.mutate import command, runners

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]

SHOP = '''\
def discount(total):
    if total >= 100:
        return total * 0.9
    return total
'''

TEST_SHOP = '''\
import pytest
from shop import discount


def test_bulk_discount():
    assert discount(200) == 180
'''


@pytest.fixture(autouse=True)
def _mutant_records(tmp_path, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Writes the files of a Git repo, makes it the current folder and returns its root."""
    root = tmp_path / "shop"
    root.mkdir()
    monkeypatch.chdir(root)

    def make(**files: str):
        for name, text in files.items():
            (root / f"{name}.py").write_text(text)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        return root

    return make


@pytest.fixture
def mutate(capsys):
    def run(at: str, **kw) -> dict:
        command.run(at, PYTEST, fmt="json", **kw)
        return json.loads(capsys.readouterr().out)

    return run


# --- expected failures -----------------------------------------------------------------------------


@pytest.mark.parametrize("mark, body, summary", [
    ("strict=False", "assert discount(5) == 0", "1 xfailed"),
    ("strict=False", "assert discount(5) == 5", "1 xpassed"),
    ("strict=True", "assert discount(5) == 0", "1 xfailed"),
    ("run=False", "assert discount(5) == 0", "1 xfailed"),  # the setup reports it: the body never runs
], ids=["xfail", "xpass", "strict-xfail", "xfail-not-run"])
def test_expected_failures_keep_the_session_warm(project, mutate, mark, body, summary):
    project(shop=SHOP, test_shop=f"{TEST_SHOP}\n\n@pytest.mark.xfail({mark})\ndef test_small_order():\n    {body}\n")
    args = {"tests": ["test_shop.py"], "jobs": 1, "limit": 1}
    cold, warm = mutate("shop.py:discount", cold=True, **args), mutate("shop.py:discount", **args)
    assert f"1 passed, {summary}" in cold["baseline"]
    assert warm["runner"] == "warm pytest" and warm["baseline"] == "2 passed", warm["notes"]
    assert cold["counts"] == warm["counts"]


def test_an_expected_failure_in_a_fixture_keeps_the_session_warm(project, mutate):
    project(shop=SHOP, test_shop=TEST_SHOP + '''

@pytest.fixture
def coupon():
    raise LookupError("no coupons yet")


@pytest.mark.xfail
def test_coupon(coupon):
    assert discount(5) == 0
''')
    assert mutate("shop.py:discount", tests=["test_shop.py"], jobs=1, limit=1)["runner"] == "warm pytest"


def test_a_strict_unexpected_pass_fails_the_baseline_warm_and_cold(project, mutate):
    project(shop=SHOP, test_shop=f"{TEST_SHOP}\n\n@pytest.mark.xfail(strict=True)\ndef test_small_order():\n"
                                 "    assert discount(5) == 5\n")
    for cold in (True, False):
        res = mutate("shop.py:discount", tests=["test_shop.py"], jobs=1, cold=cold)
        assert "[XPASS(strict)]" in res["na"]


@pytest.mark.parametrize("out, passed", [
    ("3 passed in 0.01s\n", 3),
    ("===== 1 failed, 2 passed, 1 xfailed, 3 xpassed, 1 warning in 0.05s =====\n", 6),
    ("\x1b[32m\x1b[1m2 passed\x1b[0m, \x1b[33m1 xfailed\x1b[0m\x1b[32m in 0.02s\x1b[0m\n", 3),
    ("2 passed, 1 skipped in 61.20s (0:01:01)\nreport written to out.html\n", 2),  # a plugin prints after the summary
    ("shipped 9 passed along\n2 passed in 0.01s\n", 2),
    ("1 passed, 4 subtests passed in 0.01s\n", 1),
    ("Results (0.05s):\n       3 passed\n", 3),  # pytest-sugar
    ("", 0),
])
def test_the_cold_count_reads_pytests_summary(out, passed):
    assert runners.pytest_outcome(0, out)[2] == passed
