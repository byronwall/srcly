"""``srcly rules``: a rule turned off in ``srcly.toml`` is off for every reader, and the output says so and how to undo it."""

from __future__ import annotations

import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.run import main
from app.services import srcly_config
from app.services.dataflow import facts
from app.services.findings import rules, stakes
from app.services.findings.rules import edit
from app.services.findings.runner import plan_tools, run_tools, tools_signature


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path.resolve() / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "a.css").write_text(".x { text-transform: uppercase; border-left: 3px solid red; }\n", encoding="utf-8")
    return root


def _found(root: Path) -> set[str]:
    return {f.rule for f in run_tools(root, plan_tools(root, portable=True)).findings}


def test_off_and_on_from_the_cli(repo: Path, capsys: pytest.CaptureFixture):
    assert _found(repo) == {"all-caps-label", "left-accent"}
    before = tools_signature(repo)
    main(["rules", "off", "all-caps-label", "dropped-promise", "--path", str(repo)])
    assert _found(repo) == {"left-accent"}
    assert tools_signature(repo) != before  # no cached answer from before the switch
    assert "dropped-promise" not in facts.listed(repo)

    capsys.readouterr()
    main(["findings", str(repo)])
    out = capsys.readouterr().out
    undo = f"srcly rules on all-caps-label --path {repo}"
    assert "all-caps-label: 1" not in out and undo in out and "Off: boundary: no [boundaries] table" in out
    main(["findings", str(repo), "--rule", "all-caps-label"])
    assert capsys.readouterr().out.startswith("all-caps-label: N/A (srcly.toml [rules] turns it off")

    main(undo.split()[1:])
    assert _found(repo) == {"all-caps-label", "left-accent"}
    capsys.readouterr()
    main(["rules", "--path", str(repo), "--format", "json"])
    states = {r["rule"]: r["state"] for r in json.loads(capsys.readouterr().out)["rules"]}
    assert states.keys() == stakes.RULES.keys()
    assert {r: s for r, s in states.items() if s != "on"} == {"boundary": "needs setup", "dropped-promise": "off"}


def test_a_checker_with_every_rule_off_does_not_run(repo: Path):
    (repo / "srcly.toml").write_text('[rules]\noff = ["weight-on-select", "all-caps-label", "left-accent"]\n', encoding="utf-8")
    assert "srcly-ui" not in {t.id for t in plan_tools(repo)}


def test_a_name_that_is_no_srcly_rule_is_refused_and_named(repo: Path, capsys: pytest.CaptureFixture):
    with pytest.raises(SystemExit, match="Not a srcly rule: F401"):
        main(["rules", "off", "F401", "--path", str(repo)])
    with pytest.raises(SystemExit, match="Not a srcly rule: nope"):
        main(["rules", "on", "nope", "--path", str(repo)])
    assert not (repo / "srcly.toml").exists()
    (repo / "srcly.toml").write_text('[rules]\noff = ["all-caps"]\n', encoding="utf-8")
    assert srcly_config.load(repo).off == ()
    main(["findings", str(repo)])
    assert "[rules] off names all-caps, which is not a srcly rule" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("", '[rules]\noff = ["x"]\n'),
        ("# mine\n[classes]\ntest = []", '# mine\n[classes]\ntest = []\n\n[rules]\noff = ["x"]\n'),
        ("[rules]\n\n[classes]\n", '[rules]\noff = ["x"]\n\n[classes]\n'),
        ('[rules] # why\noff = [\n  "a",\n]\n[classes]\n', '[rules] # why\noff = ["a", "x"]\n[classes]\n'),
        ('[flows]\noff = [ # keep\n"k"]\n[rules]\noff = \'a\'\n', '[flows]\noff = [ # keep\n"k"]\n[rules]\noff = ["a", "x"]\n'),
    ],
)
def test_the_edit_changes_only_the_list(text: str, want: str):
    assert edit(text, "off", ["x"]) == want


@pytest.mark.parametrize(
    "text",
    ['rules = { off = ["a"] }\n', '[rules]\noff = [\n  "a", # too many\n]\n', '[rules]\noff = [\n  # "a",\n]\n', '[rules]\noff = ["a" # ]\n]\n', "[rules]\noff = 3\n", "[rules\n"],
)
def test_a_file_it_cannot_edit_safely_is_left_alone(text: str):
    with pytest.raises(ValueError):
        edit(text, "off", ["x"])


def test_a_refused_edit_exits_with_the_line_to_write(repo: Path):
    toml = '[rules]\noff = [\n  # "explicit-any", too noisy\n]\n'
    (repo / "srcly.toml").write_text(toml, encoding="utf-8")
    with pytest.raises(SystemExit, match=r'was not changed: set it by hand, under \[rules\]: off = \["left-accent"\]'):
        main(["rules", "off", "left-accent", "--path", str(repo)])
    assert (repo / "srcly.toml").read_text(encoding="utf-8") == toml


def test_a_listed_name_this_srcly_does_not_know_stays_until_it_is_taken_off(repo: Path):
    toml = repo / "srcly.toml"
    toml.write_text('[rules]\noff = ["future-rule"]\n', encoding="utf-8")
    main(["rules", "off", "left-accent", "--path", str(repo)])
    assert toml.read_text(encoding="utf-8") == '[rules]\noff = ["future-rule", "left-accent"]\n'
    main(["rules", "on", "future-rule", "--path", str(repo)])
    assert toml.read_text(encoding="utf-8") == '[rules]\noff = ["left-accent"]\n'


def test_a_folder_works_where_other_commands_take_one(repo: Path, capsys: pytest.CaptureFixture):
    main(["rules", "off", "left-accent", str(repo)])
    capsys.readouterr()
    main(["rules", str(repo), "--format", "json"])
    assert {r["rule"] for r in json.loads(capsys.readouterr().out)["rules"] if r["state"] == "off"} == {"left-accent"}
    with pytest.raises(SystemExit, match="Did you mean left-accent"):
        main(["rules", "off", "left-acent", str(repo)])


def test_two_writers_at_once_keep_both_choices(repo: Path, monkeypatch: pytest.MonkeyPatch):
    """Each call reads the list, then writes it: without the lock the slower one drops the other's rule."""
    slow = rules.edit

    def paused(*args):
        out = slow(*args)
        time.sleep(0.1)
        return out

    monkeypatch.setattr(rules, "edit", paused)
    names = ["left-accent", "explicit-any", "ts-nocheck"]
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda n: rules.switch(repo, "off", [n]), names))
    assert set(srcly_config.load(repo).off) == set(names)
