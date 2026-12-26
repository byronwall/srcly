import subprocess
from pathlib import Path

import pytest

from app.run import _find_repo_root, main
from app.services.analysis import find_repo_root


def test_find_repo_root_cli_starts_in_repo_root(tmp_path: Path) -> None:
    """CLI helper should return the current dir if it is a repo root."""
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    (repo_root / ".git").mkdir()

    result = _find_repo_root(str(repo_root))
    assert Path(result) == repo_root


def test_find_repo_root_cli_from_subdirectory(tmp_path: Path) -> None:
    """CLI helper should walk upwards to the enclosing repo root."""
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    (repo_root / ".git").mkdir()
    subdir = repo_root / "subdir" / "nested"
    subdir.mkdir(parents=True)

    result = _find_repo_root(str(subdir))
    assert Path(result) == repo_root


def test_find_repo_root_cli_no_git_falls_back_to_start(tmp_path: Path) -> None:
    """CLI helper should fall back to the original start path when no .git is found."""
    start = tmp_path / "no_repo"
    start.mkdir()

    result = _find_repo_root(str(start))
    assert Path(result) == start.resolve()


def test_find_repo_root_analysis_starts_in_repo_root(tmp_path: Path) -> None:
    """Analysis helper should return the current dir if it is a repo root."""
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    (repo_root / ".git").mkdir()

    result = find_repo_root(repo_root)
    assert result == repo_root.resolve()


def test_find_repo_root_analysis_from_subdirectory(tmp_path: Path) -> None:
    """Analysis helper should walk upwards to the enclosing repo root."""
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    (repo_root / ".git").mkdir()
    subdir = repo_root / "subdir" / "nested"
    subdir.mkdir(parents=True)

    result = find_repo_root(subdir)
    assert result == repo_root.resolve()


def test_find_repo_root_analysis_no_git_falls_back_to_start(tmp_path: Path) -> None:
    """Analysis helper should fall back to the original start path when no .git is found."""
    start = tmp_path / "no_repo"
    start.mkdir()

    result = find_repo_root(start)
    assert result == start.resolve()


@pytest.mark.parametrize("before, after", [(["scan"], ["--out", "-"]), (["findings"], []), (["refs", "gone"], []), (["explain"], []), ([], ["--no-open"])])
def test_a_file_is_refused_as_the_analyzed_folder(tmp_path: Path, before: list[str], after: list[str]) -> None:
    """`srcly refs gone a.py` said that no symbol has the name, and a scan of a file wrote an empty tree."""
    file = tmp_path / "a.py"
    file.write_text("def gone():\n    return 1\n")
    with pytest.raises(SystemExit, match="is a file") as stopped:
        main([*before, str(file), *after])
    assert str(tmp_path) in str(stopped.value)


def test_commands_that_find_the_folder_from_a_file_still_take_one(tmp_path: Path, capsys) -> None:
    file = tmp_path / "a.py"
    file.write_text("")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "start"], check=True)
    main(["changes", str(file)])
    main(["explain", "--packages", str(file)])
    main(["rules", "list", "--path", str(file)])
    out = capsys.readouterr().out
    assert "# Change Lens" in out and "unused-export" in out
