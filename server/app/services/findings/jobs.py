"""Background findings jobs, one per scanned folder and file fingerprint.

A scan starts its findings job when it starts (or when a cached result is
served), so the checks run beside the analyzers instead of after them, and
the treemap never waits for ``tsc``. Until the job ends the served tree says
the checks are still running; the client polls and refetches.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

from app.services import inputs
from app.services.findings import runner
from app.services.findings.model import FindingsResult

MAX_JOBS = 8


class FindingsJob:
    def __init__(self, root: Path, fingerprint: Optional[str], signature: str = "") -> None:
        self.root = root
        self.fingerprint = fingerprint
        self.signature = signature
        """The planned tools' signatures: a checker can read files outside ``root``."""
        self.reads: dict = {}
        """The stamps of the files the tools read beyond the scan, as the saved result keeps them."""
        self._result: Optional[FindingsResult] = None
        self._done = threading.Event()

    @property
    def result(self) -> FindingsResult:
        """The finished result, or a ``running`` placeholder."""
        return self._result or FindingsResult(root=str(self.root), status="running")

    @property
    def finished(self) -> bool:
        return self._done.is_set()

    def wait(self, timeout: Optional[float] = None) -> bool:
        return self._done.wait(timeout)

    def holds(self) -> bool:
        """Whether a new scan can take this job: it still runs, or no file its tools read has changed since."""
        return not self.finished or inputs.unchanged(self.reads)

    def run(self) -> None:
        try:
            with inputs.recording() as self.reads:
                self._result = runner.collect(self.root, fingerprint=self.fingerprint)
        except Exception as exc:  # noqa: BLE001 - planning itself failed; say so
            self._result = FindingsResult(
                root=str(self.root), status="na", reason=f"Checks failed to start: {type(exc).__name__}: {exc}"
            )
        finally:
            self._done.set()


class FindingsJobManager:
    def __init__(self) -> None:
        self._jobs: list[FindingsJob] = []
        self._lock = threading.Lock()

    def start(self, root: Path, fingerprint: Optional[str]) -> FindingsJob:
        """The job for ``root`` at ``fingerprint`` and the same tool signatures while it ``holds``, else a new one."""
        root = root.resolve()
        signature = runner.tools_signature(root) if fingerprint is not None else ""
        with self._lock:
            for job in reversed(self._jobs):
                if job.root == root and job.fingerprint == fingerprint and fingerprint is not None and job.signature == signature and job.holds():
                    # The folder just scanned: `for_file` without a root reads it before an outer folder's.
                    self._jobs.remove(job)
                    self._jobs.append(job)
                    return job
            job = FindingsJob(root, fingerprint, signature)
            self._jobs.append(job)
            del self._jobs[:-MAX_JOBS]
        threading.Thread(target=job.run, name="srcly-findings-job", daemon=True).start()
        return job

    def latest(self, root: Path) -> Optional[FindingsJob]:
        root = root.resolve()
        with self._lock:
            return next((j for j in reversed(self._jobs) if j.root == root), None)

    def for_file(self, path: Path, root: Optional[str] = None) -> Optional[FindingsJob]:
        """The job of ``root``, the scan on screen, when it holds ``path``: two tabs can show two scans of one file.
        Else the last started or reused job whose folder contains ``path`` (finished ones first)."""
        path = path.resolve()
        if root and (Path(root).resolve() in (path, *path.parents)) and (job := self.latest(Path(root))) is not None:
            return job
        with self._lock:
            jobs = [j for j in reversed(self._jobs) if j.root == path or j.root in path.parents]
        return next((j for j in jobs if j.finished), jobs[0] if jobs else None)

    def clear(self) -> None:
        with self._lock:
            self._jobs.clear()


manager = FindingsJobManager()
