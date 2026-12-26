"""#1052: a scanned folder that Git ignores is not an empty folder."""

import gzip
import json
import subprocess
from pathlib import Path

import pytest

from app.services import reporting, scan_jobs


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_a_scan_of_an_ignored_folder_names_the_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    repo = (tmp_path / "repo").resolve()
    _write(repo / ".gitignore", "# scratch\ntmp/\nbare/*\nsome/*\n!some/keep\n")
    code = "export function f() { return 1 }\n"
    for folder in ("tmp/demo", "src", "tmp/own"):
        _write(repo / folder / "a.ts", code)
    (repo / "empty").mkdir()
    (repo / "bare").mkdir()
    _write(repo / "some/keep/note.txt", "kept\n")
    for folder in (repo, repo / "tmp/own"):
        subprocess.run(["git", "init", "-q", str(folder)], check=True)

    def page_ignored(folder: str):
        job = scan_jobs.manager.start(repo / folder)
        job.wait()
        ignored = json.loads(gzip.decompress(job.result_gzip_overlaid())).get("ignored")
        capsys.readouterr()
        return ignored

    def scan(folder: str):
        tree = reporting.scan_tree(repo / folder, facts=False)
        return tree.metrics.file_count, tree.ignored, capsys.readouterr().err

    count, ignored, err = scan("tmp/demo")
    assert count == 0 and ignored.model_dump() == {"folder": str(repo / "tmp"), "pattern": "tmp/", "source": ".gitignore:2"}
    assert "Git ignores" in err and ".gitignore:2" in err
    for folder, files in (("empty", 0), ("bare", 0), ("some", 0), ("some/keep", 0), ("src", 1), ("tmp/own", 1)):  # truly empty, included, and a repo of its own
        count, ignored, err = scan(folder)
        assert (count, ignored) == (files, None) and "Git ignores" not in err
    count, ignored, _ = scan("tmp")
    assert count == 0 and ignored.pattern == "tmp/"
    # #1236: the browser's page says what the CLI says.
    for folder in ("tmp/demo", "empty", "src"):
        _, ignored, _ = scan(folder)
        assert page_ignored(folder) == (ignored and ignored.model_dump())
