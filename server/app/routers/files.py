from fastapi import APIRouter, HTTPException, Query, Response
from pathlib import Path
from fastapi.responses import PlainTextResponse
import mimetypes
import re

from app.services.analysis import get_ipynb_analyzer

router = APIRouter(prefix="/api/files", tags=["files"])

# Plain `def` endpoints: they do blocking file I/O (and notebook parsing), so
# FastAPI runs them in a worker thread instead of on the event loop.

@router.get("/content", response_class=PlainTextResponse)
def get_file_content(
    path: str = Query(..., description="Absolute path to the file"),
    ref: str | None = Query(None, description="Git commit to read the file from instead of the disk"),
    pinned_root: str | None = Query(None, alias="repoRoot", description="Worktree root for an exact historical object"),
):
    """
    Get the raw content of a file, from disk or (with ``ref``) from a git commit.
    """
    file_path = Path(path)
    if ref:
        return _content_at_ref(file_path, ref, pinned_root)
    
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    
    if not file_path.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")
        
    # Security check: In a real app, we'd want to restrict this to the project root.
    # For this local tool, we'll allow reading any file as requested, but maybe warn?
    
    try:
        # Log every file read request before processing so hangs/crashes are attributable.
        print(f"📄 Reading file content: {file_path}", flush=True)

        if file_path.suffix == ".ipynb":
            return get_ipynb_analyzer().get_virtual_content(str(file_path))
        
        # Check mime type to see if we should serve as binary
        mime_type, _ = mimetypes.guess_type(file_path)
        
        # Text types that we can comfortably read as string
        # We'll treat None as text for code files usually, or catch UnicodeDecodeError
        is_text = False
        if mime_type and (mime_type.startswith("text/") or mime_type == "application/json"):
            is_text = True
        elif mime_type is None:
            # Assume code/text if unknown (e.g. .ts, .py often return None or text/plain)
            # We'll try to read as text.
            is_text = True
            
        if is_text:
            return file_path.read_text(encoding="utf-8")
        else:
            # Binary file (image, etc.)
            return Response(content=file_path.read_bytes(), media_type=mime_type or "application/octet-stream")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read file: {str(e)}")

def _content_at_ref(file_path: Path, ref: str, pinned_root: str | None = None) -> str:
    """``git show <ref>:<path>``; the file may no longer exist on disk."""
    from app.services.compare.git_refs import GitError, repo_root, run_git

    if pinned_root is not None:
        if not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", ref):
            raise HTTPException(status_code=400, detail="Pinned historical source needs a full Git object SHA")
        root = Path(pinned_root)
        if not root.is_absolute() or not file_path.is_absolute() or ".." in (*root.parts, *file_path.parts):
            raise HTTPException(status_code=400, detail="Historical path must be inside the pinned repository root")
        try:
            relative = file_path.relative_to(root)
            if not relative.parts:
                raise ValueError("The repository root is not a historical file")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Historical path must be inside the pinned repository root") from exc
        try:
            repo = repo_root(root)
            if root.resolve(strict=True) != repo:
                raise ValueError("Historical source needs the pinned Git worktree root, not a subdirectory")
            # Keep the path lexical: this checkout can now hold a symlink at
            # this path, but it is the historical Git tree that owns the blob.
            return run_git(repo, "show", f"{ref}:{relative.as_posix()}")
        except (GitError, OSError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=f"File not found at {ref}: {exc}") from exc

    existing = file_path
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    try:
        repo = repo_root(existing)
        rel = file_path.resolve().relative_to(repo).as_posix()
        return run_git(repo, "show", f"{ref}:{rel}")
    except (GitError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=f"File not found at {ref}: {exc}") from exc


@router.get("/markers")
def get_file_markers(
    path: str = Query(..., description="Absolute path to the file"),
    ref: str | None = Query(None, description="Git commit to read the file from instead of the disk"),
    pinned_root: str | None = Query(None, alias="repoRoot", description="Worktree root for an exact historical object"),
    scan_root: str | None = Query(None, alias="root", description="The scan root the viewer was opened from"),
    scan: str | None = Query(None, description="The id of the scan on screen: the findings marks come from its own checks"),
    state_snapshot: str | None = Query(None, alias="stateSnapshot", description="The saved implicit-state run behind the scan's tree (its `state_snapshot`)"),
    facts_snapshot: str | None = Query(None, alias="factsSnapshot", description="The saved data-flow facts run behind the scan's tree (its `facts_snapshot`)"),
):
    """
    Where each metric fires in a file: ``{metric_id: [{line, end_line, note}]}``.
    The code viewer overlays these lines when a metric is picked.
    """
    from app.services.markers import collect_markers, collect_markers_for_text

    file_path = Path(path)
    try:
        if ref:
            markers = collect_markers_for_text(_content_at_ref(file_path, ref, pinned_root), file_path.suffix)
        elif not file_path.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        else:
            markers = collect_markers(str(file_path))
            markers.update(_findings_markers(file_path, scan_root, scan))
            markers.update(_facts_markers(file_path, scan_root, facts_snapshot))
            markers.update(_state_markers(file_path, scan_root, state_snapshot))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to locate metrics: {e}") from e
    return {"markers": markers}


def _findings_job_result(file_path: Path, scan_root: str | None, scan: str | None) -> tuple:
    """
    The checks of the ``scan`` on screen, as its tree counts them: a newer scan of the same folder has its own
    (#1233). Without a scan that holds the file, the checks last run on its folder. With them, whether the file
    changed after that scan started: its findings then name lines that may have moved.
    """
    from app.services import findings, scan_jobs

    if scan:
        real = file_path.resolve()
        owner = scan_jobs.manager.get(scan)
        root = owner.root_path if owner else Path(scan_root).resolve() if scan_root else real.parent
        if root in (real, *real.parents):
            if owner is None:
                return findings.FindingsResult(root=str(root), status="na", reason="This scan is no longer kept: scan again"), False
            # ctime, not mtime: an older copy moved over the file keeps its old mtime.
            return owner.findings_result(), real.is_file() and real.stat().st_ctime > owner.created_at
    job = findings.manager.for_file(file_path, scan_root)
    return (job.result if job is not None else None), False


def _findings_markers(file_path: Path, scan_root: str | None, scan: str | None) -> dict:
    """Lines behind ``finding_count`` / ``error_count``, from the same checks as the file's findings list."""
    from app.services import findings

    result, moved = _findings_job_result(file_path, scan_root, scan)
    return {} if moved else findings.markers_for(str(file_path), result)


def _facts_markers(file_path: Path, scan_root: str | None, snapshot: str | None) -> dict:
    """Lines behind the data-flow facts counts: the saved ``fileFacts`` run the scan's tree was drawn from, while the file is unchanged."""
    from app.services.dataflow import facts, saved

    report = saved.for_marks(facts.FactsReport, file_path, scan_root, snapshot)
    return facts.markers_for(str(file_path.resolve()), report) if report else {}


def _state_markers(file_path: Path, scan_root: str | None, snapshot: str | None) -> dict:
    """
    Lines behind the implicit-state count: the saved ``stateSignals`` run the
    scan's tree was drawn from, while the file is unchanged (``saved.for_marks``).
    A newer run for the root marks nothing until the tree reloads, so the count
    and its marks never come from different runs.
    """
    from app.services.dataflow import saved, state

    report = saved.for_marks(state.StateReport, file_path, scan_root, snapshot)
    return state.markers_for(str(file_path.resolve()), report) if report else {}


@router.get("/findings")
def get_file_findings(
    path: str = Query(..., description="Absolute path to the file"),
    scan_root: str | None = Query(None, alias="root", description="The scan root the viewer was opened from"),
    scan: str | None = Query(None, description="The id of the scan on screen"),
):
    """
    Lint and type-check findings for one file from the checks of ``scan``, else of the latest scan at ``root`` or of the file:
    ``{"status": "ok"|"partial"|"running"|"na", "reason", "tools": [...], "findings":
    [{line, column, rule, message, severity, tool}]}``. ``tools`` are the
    checkers that covered the file, so the viewer can say which one ran.
    """
    from app.services import findings

    result, moved = _findings_job_result(Path(path), scan_root, scan)
    data = findings.file_findings(str(Path(path)), result)
    if moved and data["status"] in ("ok", "partial"):
        return {**data, "status": "na", "reason": "The file changed after this scan, so its lines may have moved: scan again"}
    return data


@router.get("/commits")
def get_file_commits(
    path: str = Query(..., description="Absolute path to the file"),
    limit: int = Query(5, ge=1, le=50),
):
    """
    The last commits touching a file (following renames): the evidence behind
    its activity metrics. ``{"status", "reason", "commits": [{sha, short, date, author, subject}]}``.
    """
    from app.services.activity import recent_commits

    return recent_commits(Path(path), limit=limit)


@router.get("/suggest")
def suggest_files(path: str = Query(..., description="Path to list contents of")):
    """
    List files and directories in the given path for auto-suggestion.
    """
    try:
        # Handle empty path or root
        if not path or path == ".":
            p = Path.cwd()
        else:
            p = Path(path)
            
        if not p.exists():
            # If path doesn't exist, try parent
            p = p.parent
            
        if not p.exists() or not p.is_dir():
            return {"items": [], "current": str(p)}

        items = []
        for item in p.iterdir():
            try:
                # Skip hidden files/dirs
                if item.name.startswith('.'):
                    continue
                    
                items.append({
                    "name": item.name,
                    "path": str(item.absolute()),
                    "type": "folder" if item.is_dir() else "file"
                })
            except PermissionError:
                continue
                
        # Sort: folders first, then files
        items.sort(key=lambda x: (x["type"] != "folder", x["name"].lower()))
        
        return {
            "items": items,
            "current": str(p.absolute())
        }
        
    except Exception as e:
        print(f"Error in suggest: {e}")
        return {"items": [], "error": str(e)}
