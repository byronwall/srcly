import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.fixtures.change_lens_repo import _git


def _client() -> TestClient:
    return TestClient(app)


def test_get_file_content_text(tmp_path: Path) -> None:
    txt = tmp_path / "note.txt"
    txt.write_text("hello world\n", encoding="utf-8")

    client = _client()
    resp = client.get(f"/api/files/content?path={txt}")

    assert resp.status_code == 200
    # FastAPI should treat this as plain text.
    assert resp.text == "hello world\n"
    assert resp.headers["content-type"].startswith("text/plain")


def test_get_file_content_binary_image(tmp_path: Path) -> None:
    png = tmp_path / "test.png"
    # Minimal PNG-like header bytes; content does not need to be a valid image
    # for the purposes of this test, only that it is served as binary.
    data = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    png.write_bytes(data)

    client = _client()
    resp = client.get(f"/api/files/content?path={png}")

    assert resp.status_code == 200
    assert resp.content == data
    assert resp.headers["content-type"].startswith("image/png")


def test_get_file_content_not_found(tmp_path: Path) -> None:
    missing = tmp_path / "missing.txt"

    client = _client()
    resp = client.get(f"/api/files/content?path={missing}")

    assert resp.status_code == 404
    assert resp.json()["detail"] == "File not found"


@pytest.mark.skipif(os.name == "nt", reason="requires worktree symlinks")
def test_pinned_historical_source_does_not_follow_live_symlink(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    pinned = repo / "chosen.py"
    other = repo / "other.py"
    original = "def exact_historical(value):\n    if value:\n        return 1\n    return 0\n"
    pinned.write_text(original, encoding="utf-8")
    other.write_text("a = 'different historical blob'\n", encoding="utf-8")
    _git(repo, "add", "--", "chosen.py", "other.py")
    _git(repo, "commit", "-qm", "two historical files")
    commit = _git(repo, "rev-parse", "HEAD")
    tree = _git(repo, "rev-parse", "HEAD^{tree}")
    client = _client()
    query = {"repoRoot": str(repo), "path": str(pinned), "ref": commit}
    marks_at_commit = client.get("/api/files/markers", params=query)
    assert marks_at_commit.status_code == 200
    assert marks_at_commit.json()["markers"]

    pinned.unlink()
    pinned.symlink_to("other.py")
    for ref in (commit, tree):
        res = client.get("/api/files/content", params={**query, "ref": ref})
        assert res.status_code == 200 and res.text == original
        markers = client.get("/api/files/markers", params={**query, "ref": ref})
        assert markers.status_code == 200 and markers.json() == marks_at_commit.json()

    outside = tmp_path / "outside.py"
    outside.write_text("don't read me", encoding="utf-8")
    for path in (str(outside), f"{repo}/../outside.py"):
        denied = client.get("/api/files/content", params={**query, "path": path})
        assert denied.status_code == 400 and "inside" in denied.json()["detail"]
    assert client.get("/api/files/content", params={**query, "ref": "main"}).status_code == 400







def test_findings_and_marks_come_from_the_scan_on_screen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # #1233: two tabs hold an older and a newer scan of one folder. Each file view shows its own scan's checks.
    from app.services import findings, scan_jobs
    from app.services.findings import runner
    from app.services.findings.runner import FindingsCache

    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "srcly-cache"))
    monkeypatch.setattr(runner, "findings_cache", FindingsCache(tmp_path / "findings-cache"))
    findings.manager.clear()
    root = tmp_path / "repo"
    root.mkdir()
    file = root / "a.py"
    file.write_text("import os\nmissing_name\n")

    def scan(rule: str) -> scan_jobs.ScanJob:
        (root / "ruff.toml").write_text(f'lint.select = ["{rule}"]\n')
        job = scan_jobs.manager.start(root, force=True)
        assert job.wait(60) and job.findings_job is not None and job.findings_job.wait(60)
        return job

    def view(**scan_id: str) -> tuple[str, list[str], list[int]]:
        query = {"path": str(file), "root": str(root), **scan_id}
        data = _client().get("/api/files/findings", params=query).json()
        marks = _client().get("/api/files/markers", params=query).json()["markers"].get("finding_count", [])
        return data["status"], [f["rule"] for f in data["findings"]], [m["line"] for m in marks]

    older, newer = scan("F821"), scan("F401")
    assert view(scan=older.id) == ("ok", ["F821"], [2])
    assert view(scan=newer.id) == ("ok", ["F401"], [1])
    assert view() == ("ok", ["F401"], [1])  # no scan named: the folder's last checks
    # A scan the server dropped has no checks to show; the newer scan's are not its own.
    gone = _client().get("/api/files/findings", params={"path": str(file), "root": str(root), "scan": "gone"}).json()
    assert (gone["status"], gone["reason"]) == ("na", "This scan is no longer kept: scan again")
    assert view(scan="gone") == ("na", [], [])
    # An edit moves the lines: the older scan still lists what it found, and marks no line with it.
    # An older copy put over the file is an edit too, whatever its modification time says.
    file.write_text("# a comment\nimport os\nmissing_name\n")
    os.utime(file, (older.created_at - 60, older.created_at - 60))
    assert view(scan=older.id) == ("na", ["F821"], [])
    moved = _client().get("/api/files/findings", params={"path": str(file), "scan": older.id}).json()
    assert moved["reason"].startswith("The file changed after this scan")
