"""srcly mutate --judge: what a person decided about a survivor is remembered until its code changes."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app import run as cli
from app.services.mutate import command, judgments, resume

SHOP = '''\
LIMIT = 100


def price(total, member):
    if total > LIMIT and member:
        total = total - 10
    return total


def label(name):
    return name[:12]
'''

TESTS = '''\
from shop import label, price


def test_price():
    assert price(200, True) > 0


def test_label():
    assert label("tea") == "tea"
'''

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    root = tmp_path / "shop"
    root.mkdir()
    (root / "shop.py").write_text(SHOP)
    (root / "test_shop.py").write_text(TESTS)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    monkeypatch.chdir(root)
    return root


def _list(capsys, at="shop.py:price") -> list[dict]:
    capsys.readouterr()  # what --judge said
    command.run(at, PYTEST, fmt="json", list_only=True)
    return json.loads(capsys.readouterr().out)["planned"]


def _pick(rows, kind, line=5) -> dict:
    return next(r for r in rows if r["kind"] == kind and r["line"] == line)


def _judge(mid, verdict, why="a full basket never costs that", share=False):
    return judgments.record([[mid, verdict]], why, share, Path.cwd())


def _report(capsys, **kw) -> str:
    capsys.readouterr()  # what --judge said
    command.run("shop.py:price", PYTEST, jobs=1, **kw)
    return capsys.readouterr().out


def _held(shop, rows) -> list[str]:
    """The IDs of the listed mutants that a judgment applies to now."""
    known = judgments.load(shop)
    return [r["id"] for r in rows if ("shop.py", "price", r["kind"], r["old"], r["new"], r["code"]["text"], r["code"]["at"]) in known]


def test_a_later_report_shows_the_judgment_and_lists_harmless_ones_last(shop, capsys):
    rows = _list(capsys)
    _judge(_pick(rows, "off-by-one")["id"], "harmless")
    _judge(_pick(rows, "swap-constant", 6)["id"], "matters", "members complain")
    out = _report(capsys)
    main, last = out.split("1 survivor judged harmless or noise before:")
    assert "off-by-one" not in main and "a full basket never costs that" in last
    first = next(line for line in main.split("Survivors in")[1].splitlines() if line.startswith("  "))
    assert "members complain" in first


def test_a_judgment_moves_with_its_function_and_goes_when_the_function_changes(shop, capsys):
    hit = _pick(_list(capsys), "off-by-one")
    _judge(hit["id"], "harmless")
    (shop / "shop.py").write_text("import os\n\n" + SHOP)
    moved = _pick(_list(capsys), "off-by-one", 7)
    assert moved["id"] != hit["id"] and _held(shop, _list(capsys)) == [moved["id"]]
    (shop / "shop.py").write_text(SHOP.replace("- 10", "- 20"))
    assert _held(shop, _list(capsys)) == []
    out = _report(capsys)
    assert "1 judgment no longer holds, because the code changed since: shop.py:price." in out
    assert "a full basket" not in out


def test_two_equal_changes_on_one_line_are_judged_apart(shop, capsys):
    (shop / "shop.py").write_text("def price(a, b):\n    return a < 1 or b < 1\n")
    (shop / "test_shop.py").write_text("from shop import price\n\n\ndef test_price():\n    assert price(0, 5)\n")
    twins = [r for r in _list(capsys) if r["kind"] == "swap-constant"]
    assert len(twins) == 2 and twins[0]["old"] == twins[1]["old"]
    _judge(twins[1]["id"], "noise")
    assert _held(shop, _list(capsys)) == [twins[1]["id"]]


def test_a_constant_outside_the_function_is_judged_by_its_own_line(shop, capsys):
    hit = _pick(_list(capsys), "swap-constant", 1)
    _judge(hit["id"], "noise")
    (shop / "shop.py").write_text(SHOP.replace("- 10", "- 20"))
    assert _held(shop, _list(capsys)) == [hit["id"]]
    (shop / "shop.py").write_text(SHOP.replace("LIMIT = 100", "LIMIT = 100  # a full basket"))
    assert _held(shop, _list(capsys)) == []


def test_the_newest_judgment_counts_and_forget_takes_it_back(shop, capsys, monkeypatch):
    hit = _pick(_list(capsys), "off-by-one")
    stamps = iter(f"2027-01-0{n}T00:00:00Z" for n in range(1, 4))
    monkeypatch.setattr(judgments.time, "strftime", lambda *a: next(stamps))
    _judge(hit["id"], "harmless")
    _judge(hit["id"], "matters", "no")
    assert [j["verdict"] for j in judgments.load(shop).values()] == ["matters"]
    _judge(hit["id"], "forget", None)
    assert judgments.load(shop) == {}


def test_worktrees_share_the_cache_and_the_repository_holds_a_file_only_when_asked(shop, capsys):
    hit = _pick(_list(capsys), "off-by-one")
    _judge(hit["id"], "harmless")
    assert not (shop / ".srcly").exists()
    git = ["git", "-c", "user.name=a", "-c", "user.email=a@example.com"]
    subprocess.run([*git, "commit", "-qm", "x"], cwd=shop, check=True)
    subprocess.run([*git, "worktree", "add", "-q", "../other"], cwd=shop, check=True)
    assert len(judgments.load(shop.parent / "other")) == 1
    (shop / ".gitignore").write_text(".srcly/\n")
    capsys.readouterr()
    judgments.record([], None, True, shop)
    said = capsys.readouterr().out
    assert "with the 1 judgments of your cache" in said and "Git ignores" in said
    _judge(_pick(_list(capsys), "swap-constant", 6)["id"], "noise")
    assert len((shop / judgments.SHARED).read_text().splitlines()) == 2


def test_a_torn_or_conflicted_file_loses_only_its_bad_lines(shop, capsys):
    (shop / ".srcly").mkdir()
    (shop / judgments.SHARED).write_text('<<<<<<< ours\n{"id": "m1"}\n[1]\nnull')
    _judge(_pick(_list(capsys), "off-by-one")["id"], "harmless")
    assert len(judgments.load(shop)) == 1


def test_judging_while_a_run_is_on_or_before_a_resume_changes_nothing_for_it(shop, capsys):
    command.run("shop.py:price", PYTEST, fmt="json", jobs=1)
    first = json.loads(capsys.readouterr().out)
    guard = command.Integrity()
    guard.top = shop
    before = guard.read_status()
    _judge(_pick(first["rows"], "off-by-one")["id"], "harmless", share=True)
    assert guard.read_status() == before
    capsys.readouterr()
    command.run(None, [], fmt="json", jobs=1, carry_on=first["run"]["id"])
    res = json.loads(capsys.readouterr().out)
    assert res["resumed"]["again"] == 0 and res["judgments"]["shown"] == 1
    assert resume.line(res)


@pytest.mark.parametrize(("argv", "said"), [
    (["--judge", "m00000000000", "harmless", "--why", "x"], "no record of that mutant"),
    (["--judge", "m00000000000", "fine", "--why", "x"], "a judgment is matters, harmless, noise"),
    (["--judge", "m00000000000", "harmless"], "needs --why"),
    (["--why", "x"], "--why goes with --judge"),
])
def test_what_the_command_line_refuses(shop, capsys, monkeypatch, argv, said):
    monkeypatch.setattr(sys, "argv", ["srcly", "mutate", *argv])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert said in str(e.value)


def test_a_judged_mutant_without_a_verdict_says_it_is_not_confirmed(shop, capsys):
    hit = _pick(_list(capsys), "off-by-one")
    _judge(hit["id"], "harmless")
    out = _report(capsys, no_confirm=True)
    main, last = out.split("1 mutant judged harmless or noise before, 1 of them not confirmed:")
    assert hit["id"] in last and hit["id"] not in main
