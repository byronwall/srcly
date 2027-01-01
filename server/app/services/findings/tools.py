"""The tool contract and the guarded process runner every external tool uses."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar, Optional, Sequence

from app.services.findings.model import Finding, Source, ToolRun, _under


class ToolFailed(Exception):
    """The tool ran but gave no usable result (crash, config error, bad output).

    ``findings`` holds what it found before it failed (from the files it could
    read); the run is still N/A, so no file reads as clean.
    """

    def __init__(self, message: str = "", findings: Sequence[Finding] = ()) -> None:
        super().__init__(message)
        self.findings = list(findings)


class ToolTimeout(ToolFailed):
    pass


class ToolSkipped(ToolFailed):
    """The tool was planned but cannot run here for a known reason (its package is not installed)."""


def _env_timeout(name: str, default: float) -> float:
    raw = os.environ.get(name)
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


# Generous: these run in the background, never in front of the treemap.
# ``SRCLY_FINDINGS_TIMEOUT`` overrides every tool's limit.
DEFAULT_TIMEOUTS = {"tsc": 120.0, "eslint": 120.0, "ruff": 60.0, "srcly-ts": 60.0, "srcly-reach": 60.0, "srcly-solid": 60.0, "srcly-async": 60.0, "srcly-effects": 60.0, "srcly-dup-types": 60.0, "srcly-dup-helpers": 60.0, "srcly-import-cycles": 120.0, "srcly-boundaries": 120.0, "srcly-ui": 60.0, "srcly-casts": 120.0, "ast-grep": 60.0, "srcly-props": 900.0}


def timeout_for(tool: str) -> float:
    return _env_timeout("SRCLY_FINDINGS_TIMEOUT", DEFAULT_TIMEOUTS.get(tool, 60.0))


@dataclass
class Tool:
    """A planned tool run. Subclasses implement ``check``."""

    id: str
    tool: str
    label: str
    source: Source
    root: Path
    extensions: tuple[str, ...]
    timeout: float = 60.0
    signature_paths: tuple[Path, ...] = field(default_factory=tuple)
    """Binary and config files whose change should invalidate cached findings."""
    exclude_dirs: tuple[Path, ...] = field(default_factory=tuple)
    """Folders left to other tools."""
    home: Optional[Path] = None
    """The folder this run is meant to check (``None``: ``root``), less ``home_exclude``: what a run that fails or is
    skipped leaves unchecked, and what a project tool keeps of its output. The plan sets both once, so the run, its
    failure and its skip agree (a tsc or eslint config's folder, less the nested flat ESLint configs' folders)."""
    home_exclude: tuple[Path, ...] = field(default_factory=tuple)
    rules: ClassVar[tuple[str, ...]] = ()
    """Every rule this tool can report, when known ahead (srcly's own tools and
    the ast-grep pack). Empty for tsc, eslint and ruff."""
    unchecked: dict[str, str] = field(default_factory=dict)
    """Rules the last ``check`` could not check, with the reason (set by ``check``)."""
    notes: dict[str, str] = field(default_factory=dict)
    """Rules the last ``check`` checked in full, with what the user should still know (set by ``check``)."""
    unread: dict[str, str] = field(default_factory=dict)
    """Files the last ``check`` meant to check but could not, with why (set by ``check``)."""
    idle: list[str] = field(default_factory=list)
    """Rules the last ``check`` had no file for (an ast-grep rule whose language has no file here; set by ``check``)."""
    reports: Optional[list[str]] = None
    """The rules the last ``check`` could report, when the project's config says (eslint, ruff; set by ``check``)."""
    scopes: Optional[list[dict]] = field(default_factory=lambda: [{"files": None, "on": None}])
    """Which rules the last ``check`` ran on which files (``ToolRun.scopes``). The default, every rule on every file
    it read, holds for srcly's own tools; a project tool sets its own, or ``None`` when it cannot tell."""

    def check(self) -> tuple[list[Finding], Optional[list[str]]]:
        """Run and return (findings, files checked or None). Raise ``ToolFailed``."""
        raise NotImplementedError

    def meant(self, path: str) -> bool:
        """Whether ``path`` is in the folder this run is meant to check (``home`` less ``home_exclude``)."""
        return _under(path, str(self.home or self.root)) and not any(_under(path, str(d)) for d in self.home_exclude)

    def signature(self) -> str:
        parts = [self.id, self.label, str(self.home or ""), *map(str, self.home_exclude), f"off={self.off()}"]
        for path in self.signature_paths:
            try:
                parts.append(f"{path}:{path.stat().st_mtime_ns}")
            except OSError:
                parts.append(f"{path}:-")
        return "|".join(parts)

    def off(self) -> tuple[str, ...]:
        """The rules ``srcly.toml`` turned off: ``run`` drops their findings."""
        from app.services import srcly_config

        return srcly_config.load(self.root).off

    def new_run(self) -> ToolRun:
        off = self.off()
        return ToolRun(
            id=self.id,
            tool=self.tool,
            label=self.label,
            source=self.source,
            root=str(self.root),
            extensions=list(self.extensions),
            exclude_dirs=[str(d) for d in self.exclude_dirs],
            home=str(self.home) if self.home else None,
            home_exclude=[str(d) for d in self.home_exclude],
            rules=[r for r in self.rules if r not in off] if self.rules else None,
        )


class RepoTool(Tool):
    """A tool whose answer reads the whole Git repo (an import graph, copies across folders).

    A scan of a folder lists what the repo scan lists inside it: ``check`` reads ``repo`` and keeps
    what ``inside`` accepts, and the cache key adds the repo's fingerprint, since an edit outside the
    folder can change the answer.
    """

    @property
    def repo(self) -> Path:
        from app.services.analysis import find_repo_root

        return find_repo_root(self.root)

    def signature(self) -> str:
        if self.repo == self.root.resolve():
            return super().signature()
        from app.services import cache

        return f"{super().signature()}|repo={cache.fingerprint(self.repo)}"

    def inside(self, path: Path | str) -> bool:
        root, path = self.root.resolve(), Path(path)
        return path == root or root in path.parents

    def keep(self, findings: list) -> list:
        """The repo's findings a folder scan lists: those it names a file inside the folder for.

        A finding anchored outside the folder (a duplicate helper whose first copy is in a sibling) is
        placed on its first site inside, so a copy in the folder never reads clean.
        """
        out = []
        for f in findings:
            if self.inside(f.path):
                out.append(f)
            elif here := next((h for s in f.sites if self.inside(s["path"]) and (h := f.on(s["path"])) is not None), None):
                out.append(here)
        return out


class SkippedTool(Tool):
    """
    A check the plan keeps but does not run, so every output names it: its
    files read N/A, ``srcly findings`` counts it as not run, and the report's
    checks line lists it. ``rules``: what it would have reported.
    """

    def __init__(
        self, id: str, tool: str, label: str, root: Path, extensions: Sequence[str], reason: str, rules: tuple[str, ...] = (),
        home: Optional[Path] = None, home_exclude: tuple[Path, ...] = (),
    ) -> None:
        super().__init__(id=id, tool=tool, label=label, source="project", root=root, extensions=tuple(extensions), home=home, home_exclude=home_exclude)
        self.reason = reason
        self.rules = rules

    def signature(self) -> str:
        return f"{super().signature()}|skipped={self.reason}"

    def check(self):
        raise ToolSkipped(self.reason)


class MissingTool(Tool):
    """A tool that should run but can't: its files show N/A with ``reason``."""

    def __init__(self, id: str, tool: str, label: str, root: Path, extensions: Sequence[str], reason: str) -> None:
        super().__init__(id=id, tool=tool, label=label, source="srcly defaults", root=root, extensions=tuple(extensions))
        self.reason = reason

    def check(self):
        raise ToolFailed(self.reason)


def run(tool: Tool) -> tuple[ToolRun, list[Finding]]:
    """Run one tool; any failure becomes an N/A ``ToolRun`` with the reason, never zero findings."""
    result = tool.new_run()
    off = tool.off()
    started = time.monotonic()
    try:
        findings, files = tool.check()
    except ToolTimeout:
        timed_out(result, tool)
        findings = []
    except ToolSkipped as exc:
        result.status, result.outcome, result.reason = "na", "skipped", f"{tool.label} not run: {exc}"
        findings = []
    except ToolFailed as exc:
        result.status, result.outcome, result.reason = "na", "failed", f"{tool.label} failed: {exc}"
        findings = [f for f in exc.findings if f.rule not in off]
    except Exception as exc:  # noqa: BLE001 - a broken tool must not break the scan
        result.status, result.outcome, result.reason = "na", "failed", f"{tool.label} crashed: {type(exc).__name__}: {exc}"
        findings = []
    else:
        result.files = files
        findings = [f for f in findings if f.rule not in off]
        result.unchecked = {r: why for r, why in tool.unchecked.items() if r not in off}
        result.unread = dict(tool.unread)
        result.idle = list(tool.idle)
        result.notes = {r: note for r, note in tool.notes.items() if r not in off}
        result.scopes = tool.scopes
        if tool.reports is not None:
            result.rules = tool.reports
        result.finding_count = len(findings)
        result.error_count = sum(1 for f in findings if f.severity == "error")
    result.seconds = time.monotonic() - started
    return result, findings


def timed_out(result: ToolRun, tool: Tool) -> None:
    result.status, result.outcome, result.reason = "na", "timed-out", f"{tool.label} timed out after {tool.timeout:g}s"


@dataclass
class ProcessOutput:
    returncode: int
    stdout: str
    stderr: str


_running: Optional[subprocess.Popen] = None
_starting = False
_stopped = False
"""What ``_stop_worker`` needs: the process this worker runs now, and a stop that came while it was starting."""


def start_worker(env: dict[str, str]) -> None:
    """Set up a worker process: the caller's environment (the fork server keeps an old one), and a stop
    (``terminate``) that takes along the running tool's process group and the worker's own, which its helpers share."""
    os.environ.clear()
    os.environ.update(env)
    if hasattr(os, "setpgrp"):
        os.setpgrp()
    signal.signal(signal.SIGTERM, _stop_worker)


def _stop_worker(*_) -> None:
    global _stopped
    _stopped = True
    if _starting:
        return  # `run_process` ends the worker as soon as it knows the group to kill
    if _running is not None:
        _kill_group(_running)
    if hasattr(os, "killpg"):
        os.killpg(os.getpgrp(), signal.SIGKILL)
    os._exit(1)


def run_process(cmd: Sequence[str], cwd: Path, timeout: float) -> ProcessOutput:
    """
    Run ``cmd`` in its own process group and kill the whole group on timeout,
    so a tool's children (node workers) die with it.
    """
    global _running, _starting
    env = {**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0", "CI": "1"}
    _starting = True
    try:
        proc = _running = subprocess.Popen(
            list(cmd),
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            start_new_session=True,
        )
    except OSError as exc:
        raise ToolFailed(f"could not start {Path(cmd[0]).name}: {exc.strerror or exc}") from exc
    finally:
        _starting = False
        if _stopped:
            _stop_worker()
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _kill_group(proc)
        proc.communicate()
        raise ToolTimeout(str(exc)) from exc
    finally:
        _running = None
    return ProcessOutput(proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"))


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        proc.kill()


_TERMINAL_CODES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
"""Colours and links: some tools write them to a pipe even with ``NO_COLOR`` set."""


def first_line(text: str, limit: int = 200) -> str:
    """
    A failed tool's reason in plain text: its first line, then up to three of the ``Cause:`` lines under it (ruff and
    other Rust tools say what went wrong there), each cut at ``limit``.
    """
    lines = [line.strip() for line in _TERMINAL_CODES.sub("", text).splitlines() if line.strip()]
    causes = [line for line in lines[1:] if line.startswith("Cause:")][:3]
    return "; ".join(line[:limit] for line in [*lines[:1], *causes])


def find_up(start: Path, relative: str, stop: Optional[Path] = None) -> Optional[Path]:
    """The nearest ``<dir>/<relative>`` from ``start`` upwards (to ``stop`` inclusive, else the filesystem root)."""
    current = start.resolve()
    stop = stop.resolve() if stop else None
    while True:
        candidate = current / relative
        if candidate.exists():
            return candidate
        if current == stop or current.parent == current:
            return None
        current = current.parent


_PRUNED_DIRS = frozenset({
    "node_modules", ".git", ".hg", ".svn", ".venv", "venv", "env", "__pycache__", "dist", "build",
    "out", "coverage", ".next", ".nuxt", ".turbo", ".cache", ".mypy_cache", ".ruff_cache", ".pytest_cache",
    "site-packages", "vendor",
})


def find_within(root: Path, names: frozenset[str], max_depth: int = 4) -> list[Path]:
    """Files named one of ``names`` under ``root`` (shallow, skipping dependency and build dirs), sorted."""
    root = root.resolve()
    if root.is_file():
        return [root] if root.name in names else []
    found: list[Path] = []
    base_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        depth = len(Path(dirpath).parts) - base_depth
        dirnames[:] = [] if depth >= max_depth else sorted(
            d for d in dirnames if d not in _PRUNED_DIRS and not (d.startswith(".") and d not in {".config"})
        )
        found.extend(Path(dirpath) / name for name in sorted(filenames) if name in names)
    # A config Git ignores (a scratch app, a vendored copy) is not the project's: no tool runs there.
    ignored = _git_ignored(root, found)
    return sorted(f for f in found if f not in ignored)


def _git_ignored(root: Path, paths: list[Path]) -> set[Path]:
    """The ``paths`` that Git ignores and does not track; none when ``root`` is in no Git repository."""
    if not paths:
        return set()
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "-z", "--stdin"],
            input="\0".join(str(p) for p in paths).encode(),
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if proc.returncode not in (0, 1):  # 1: nothing ignored; 128: not a repository
        return set()
    return {Path(n).resolve() if os.path.isabs(n) else (root / n).resolve() for n in proc.stdout.decode().split("\0") if n}
