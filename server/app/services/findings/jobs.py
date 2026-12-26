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

from app.services import cache, inputs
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
        self._joined = False
        """A later scan took this job while it ran."""
        self._lock = threading.Lock()
        """Held to join the job and to end it: a scan never joins between the last check of the reads and the end."""

    @property
    def result(self) -> FindingsResult:
        """The finished result, or a ``running`` placeholder."""
        return self._result or FindingsResult(root=str(self.root), status="running")

    @property
    def finished(self) -> bool:
        return self._done.is_set()

    def wait(self, timeout: Optional[float] = None) -> bool:
        return self._done.wait(timeout)

    def join(self) -> bool:
        """Whether a new scan can take this job: it still runs, or no file its tools read has changed since."""
        with self._lock:
            if self.finished:
                return inputs.unchanged(self.reads)
            self._joined = True
            return True

    def run(self) -> None:
        result = self._collect()
        with self._lock:
            if not self._joined or inputs.unchanged(self.reads):
                self._end(result)
                return
        # A file changed after the tools read it, maybe before the later scan asked. Once only: a file that changes
        # during each run would repeat the checks without end. Not when the scanned files changed too: the new result
        # would be saved under their old fingerprint, and the next scan has a new one.
        if cache.fingerprint(self.root) == self.fingerprint:
            result = self._collect()
        self._end(result)

    def _collect(self) -> FindingsResult:
        try:
            with inputs.recording() as self.reads:
                return runner.collect(self.root, fingerprint=self.fingerprint)
        except Exception as exc:  # noqa: BLE001 - planning itself failed; say so
            return FindingsResult(
                root=str(self.root), status="na", reason=f"Checks failed to start: {type(exc).__name__}: {exc}"
            )

    def _end(self, result: FindingsResult) -> None:
        self._result = result
        self._done.set()


class FindingsJobManager:
    def __init__(self) -> None:
        self._jobs: list[FindingsJob] = []
        self._lock = threading.Lock()

    def start(self, root: Path, fingerprint: Optional[str]) -> FindingsJob:
        """The job for ``root`` at ``fingerprint`` and the same tool signatures that it can ``join``, else a new one."""
        root = root.resolve()
        signature = runner.tools_signature(root) if fingerprint is not None else ""
        with self._lock:
            for job in reversed(self._jobs):
                if job.root == root and job.fingerprint == fingerprint and fingerprint is not None and job.signature == signature and job.join():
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
