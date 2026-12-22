"""#1052: a scanned folder that Git ignores is not an empty folder."""

import subprocess
from pathlib import Path

import pytest

from app.services import reporting


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_a_scan_of_an_ignored_folder_names_the_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    repo = (tmp_path / "repo").resolve()
    _write(repo / ".gitignore", "# scratch\ntmp/\nbare/*\nfull/*\n")
    code = "export function f() { return 1 }\n"
    for folder in ("tmp/demo", "src", "tmp/own", "full"):
        _write(repo / folder / "a.ts", code)
    (repo / "empty").mkdir()
    (repo / "bare").mkdir()
    for folder in (repo, repo / "tmp/own"):
        subprocess.run(["git", "init", "-q", str(folder)], check=True)

    def scan(folder: str):
        tree = reporting.scan_tree(repo / folder, facts=False)
        return tree.metrics.file_count, tree.ignored, capsys.readouterr().err

    count, ignored, err = scan("tmp/demo")
    assert count == 0 and ignored.model_dump() == {"folder": str(repo / "tmp"), "pattern": "tmp/", "source": ".gitignore:2"}
    assert "Git ignores" in err and ".gitignore:2" in err
    for folder, files in (("empty", 0), ("bare", 0), ("src", 1), ("tmp/own", 1)):  # truly empty, included, and a repo of its own
        count, ignored, err = scan(folder)
        assert (count, ignored) == (files, None) and "Git ignores" not in err
    count, ignored, _ = scan("full")  # `full/*` hides what it holds
    assert count == 0 and ignored.pattern == "full/*"
