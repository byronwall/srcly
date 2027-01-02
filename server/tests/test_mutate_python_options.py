"""Python's own options before ``-m pytest``."""

import json

import pytest
from test_mutate_sound import EDGE, PYTEST, TESTS, _rows
from test_mutate_sound import mutate as mutate
from test_mutate_sound import shop as shop

from app.services.mutate import command, runners


@pytest.mark.parametrize("opts", [
    ["-W", "ignore::ImportWarning"], ["-Werror::DeprecationWarning"], ["-W", "-I"], ["-W", "-m"],
    ["-X", "dev", "-Xutf8", "-B", "-b", "-bb", "-u", "-q", "-s"],
])
def test_pytest_python_options(opts, tmp_path):
    interp = ["env", "SHOP=bulk", "uv", "run", "--python", "3", "python3", *opts]
    cmd = [*interp, "-m", "pytest", "-q"]
    assert runners.runner_of(cmd) == ("pytest", len(interp) + 1)
    assert runners.pytest_parts(cmd, tmp_path) == (interp, ["-q"])
    assert runners.picks_tests(cmd) == []
    assert runners.picks_tests(cmd + ["test_shop.py"]) == ["test_shop.py"]
    assert runners.ran_plugin(cmd) == ["-p", "srcly_ran"]


@pytest.mark.parametrize("opts, label", [
    *[([opt], opt) for opt in ("-O", "-OO", "-I", "-E", "-P", "-S", "-i", "-x", "-Im", "-Bu", "--help")],
    (["-X", "pycache_prefix=cache"], "-X pycache_prefix"), (["-Xpycache_prefix=cache"], "-X pycache_prefix"),
])
def test_pytest_names_refused_python_options(opts, label, tmp_path):
    cmd = ["python", "-W", "ignore", *opts, "-m", "pytest"]
    assert runners.runner_of(cmd) is None
    with pytest.raises(SystemExit, match=f"cannot run pytest with Python's {label}"):
        command._prepare_command(cmd, tmp_path, tmp_path, [tmp_path / "shop.py"], {}, [])


def test_other_python_commands_have_no_pytest_option_message(tmp_path):
    cmd = ["python", "-O", "shop.py", "-m", "pytest"]
    with pytest.raises(SystemExit, match="it cannot read") as exc:
        command._prepare_command(cmd, tmp_path, tmp_path, [tmp_path / "shop.py"], {}, [])
    assert "cannot run pytest with Python's" not in str(exc.value)


@pytest.mark.parametrize("cold", [False, True])
def test_pytest_warning_option_keeps_verdicts(shop, mutate, cold):
    shop(TESTS)
    replaces = [*EDGE, "shop.py:return 7::return 8"]
    plain = mutate(cold=cold, replaces=replaces, jobs=1)
    warned = mutate(cmd=[PYTEST[0], "-W", "ignore", *PYTEST[1:]], cold=cold, replaces=replaces, jobs=1)
    assert plain["runner"] == warned["runner"] == ("cold" if cold else "warm pytest")
    assert [r["outcome"] for r in _rows(plain)] == [r["outcome"] for r in _rows(warned)] == ["survived", "killed"]


@pytest.mark.parametrize("cold", [False, True])
def test_a_warning_option_holds_in_every_run(shop, mutate, cold):
    """``-W error`` decides this verdict: the mutant only makes ``fee`` warn. The control, the warm, cold and evidence runs must all see it."""
    root = shop(TESTS)
    (root / "shop.py").write_text("import warnings\n\n\ndef fee(n):\n    if n > 90:\n        warnings.warn('a large order')\n" +
                                  (root / "shop.py").read_text().split("def fee(n):\n", 1)[1])
    warns = ["shop.py:n > 90::n > 0"]
    strict = [PYTEST[0], "-W", "error", *PYTEST[1:]]
    assert _rows(mutate(cold=cold, replaces=warns))[0]["outcome"] == "survived"
    res = mutate(cmd=strict, cold=cold, replaces=warns)
    row = _rows(res)[0]
    assert res["runner"] == ("cold" if cold else "warm pytest") and row["outcome"] == "killed", (res["notes"], row)
    assert "UserWarning" in json.dumps(row["evidence"]), row
    # Each way it ran agrees: in memory, in a process of its own, and the failing test alone.
    assert {row.get("warm", "killed"), (row.get("cold") or {"outcome": "killed"})["outcome"]} == {"killed"} and row.get("alone", "fails") == "fails", row
    # The baseline sees it too: a test that warns with nothing changed is no judge of a mutant.
    (root / "shop.py").write_text((root / "shop.py").read_text().replace("n > 90", "n > 0"))
    na = mutate("shop.py:fee", cmd=strict, cold=cold)["na"]
    assert "with nothing changed, test_shop.py::test_bulk fails (UserWarning: a large order)" in na
