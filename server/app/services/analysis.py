from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from app.config import (
    BINARY_EXTENSIONS,
    BINARY_SNIFF_BYTES,
    IGNORE_DIRS,
    IGNORE_EXTENSIONS,
    IGNORE_FILES,
    MAX_ANALYZED_FILE_BYTES,
    MINIFIED_CHECK_EXTENSIONS,
    MINIFIED_MIN_AVG_LINE_LENGTH,
    MINIFIED_SNIFF_BYTES,
)
from app.services import scan_workers
from app.services.analysis_types import COMPONENT_METRICS
from app.services.scan_progress import NULL_OBSERVER, ScanObserver
from app.services.scan_workers import CancelToken, FileFailure, run_file_analyses, track_scan

if TYPE_CHECKING:
    from pathspec import PathSpec

    from app.models import IgnoredRoot, Node

# The process that runs a scan lists files, hands them to workers and joins their answers. It never
# analyzes a file, so the analyzers, lizard, pathspec and the pydantic models are imported where they
# are used: together they cost more to import than the rest of a small scan. Workers get them from
# ``load_analyzers``.

# Report discovery progress every N directories walked.
DISCOVERY_REPORT_EVERY_DIRS = 50

# Maximum time allowed for analyzing a single file in a worker process.
PER_FILE_ANALYSIS_TIMEOUT_SECONDS: float = 10.0

# Max parallel workers for per-file analysis. Each file is analyzed in its own
# subprocess so we can enforce a *hard* timeout and terminate hung analysis.
def _default_max_workers() -> int:
    """
    Pick a reasonable default worker count close to available CPU cores.

    We keep 1 core of headroom so the main process / OS remains responsive.
    """
    cap = os.environ.get("SRCLY_MAX_ANALYSIS_WORKERS", "")
    if cap.isdigit() and int(cap) > 0:  # `srcly mutate` sets 1: each of its parallel test runs scans on its own
        return int(cap)
    cpu = os.cpu_count() or 4
    return max(1, cpu - 1)


MAX_ANALYSIS_WORKERS: int = _default_max_workers()

_analyzers: dict[str, object] = {}


def get_ts_analyzer():
    if "ts" not in _analyzers:
        from app.services.typescript.typescript_analysis import TreeSitterAnalyzer

        _analyzers["ts"] = TreeSitterAnalyzer()
    return _analyzers["ts"]


def get_md_analyzer():
    if "md" not in _analyzers:
        from app.services.markdown.markdown_analysis import MarkdownTreeSitterAnalyzer

        _analyzers["md"] = MarkdownTreeSitterAnalyzer()
    return _analyzers["md"]


def get_ipynb_analyzer():
    if "ipynb" not in _analyzers:
        from app.services.ipynb.ipynb_analysis import NotebookAnalyzer

        _analyzers["ipynb"] = NotebookAnalyzer()
    return _analyzers["ipynb"]


def get_css_analyzer():
    if "css" not in _analyzers:
        from app.services.css.css_analysis import CssTreeSitterAnalyzer

        _analyzers["css"] = CssTreeSitterAnalyzer()
    return _analyzers["css"]


def get_python_analyzer():
    if "python" not in _analyzers:
        from app.services.python.python_analysis import PythonTreeSitterAnalyzer

        _analyzers["python"] = PythonTreeSitterAnalyzer()
    return _analyzers["python"]


def _lizard():
    """lizard, imported on first use."""
    if "lizard" not in _analyzers:
        # Importing lizard puts the directory of sys.argv[0] at the front of sys.path.
        # Under ``python -m uvicorn`` that is uvicorn's package directory, and scan
        # workers inherit sys.path, so its logging.py shadows the stdlib in every
        # worker. lizard has finished its own imports by then, so drop what it added.
        before = list(sys.path)
        import lizard

        sys.path[:] = [p for p in sys.path if p in before]
        _analyzers["lizard"] = lizard
    return _analyzers["lizard"]


def get_reader_for(path: str):
    """lizard's reader for ``path``, or None when lizard does not know the language."""
    _lizard()
    from lizard_languages import get_reader_for as reader_for

    return reader_for(path)


def load_analyzers() -> None:
    """Import and build everything a worker needs to analyze any file (``scan_worker_boot``)."""
    from app.services import tree_json  # noqa: F401

    for load in (get_ts_analyzer, get_md_analyzer, get_ipynb_analyzer, get_css_analyzer, get_python_analyzer, _lizard):
        load()


def find_repo_root(start_path: Path) -> Path:
    current = start_path.resolve()
    for parent in [current, *current.parents]:
        if (parent / ".git").exists(): return parent
    return current

JS_SUFFIXES = (".js", ".mjs", ".cjs")
# Component files whose code typescript/template_regions.py finds.
TEMPLATE_SUFFIXES = (".astro", ".svelte", ".vue")


def language_for_path(path: str) -> str:
    """Which analyzer handles ``path``; mirrors ``analyze_single_file``."""
    lower = path.lower()
    for suffix in TEMPLATE_SUFFIXES:
        if lower.endswith(suffix):
            return suffix[1:]
    if lower.endswith(".tsx"):
        return "tsx"
    if lower.endswith(".ts"):
        return "ts"
    if lower.endswith(".jsx"):
        return "jsx"
    if lower.endswith(JS_SUFFIXES):
        return "js"
    if lower.endswith(".py"):
        return "python"
    if lower.endswith(".ipynb"):
        return "notebook"
    if lower.endswith((".md", ".markdown")):
        return "markdown"
    if lower.endswith((".css", ".scss")):
        return "css"
    return "code" if get_reader_for(path) is not None else "text"


def _scope_value(func, name: str):
    if name == "complexity":
        return func.cyclomatic_complexity
    if name in COMPONENT_METRICS:
        return getattr(func, name, None)  # None unless the scope is a component
    return getattr(func, name, 0) or 0


def _translate_gitignore_pattern(raw_line: str, base_rel: str) -> str | None:
    """
    Translate a single .gitignore pattern that lives in a directory `base_rel`
    (relative to the repo root) into a repo-root-relative gitwildmatch pattern.

    This approximates Git's semantics including:
    - patterns starting with '!' (negation)
    - patterns starting with '/' (anchored to the .gitignore directory)
    - patterns without '/' applying within the directory subtree
    """
    line = raw_line.rstrip("\n")
    if not line or line.lstrip().startswith("#"):
        return None

    negated = line.startswith("!")
    body = line[1:] if negated else line

    # Strip leading slash: anchored to the directory containing the .gitignore
    anchored = body.startswith("/")
    if anchored:
        body = body[1:]

    # Compute prefix for this .gitignore directory
    prefix = f"{base_rel}/" if base_rel else ""

    # If the pattern is anchored or contains a slash, it's relative to the
    # directory root. Otherwise, it matches that name anywhere under the directory.
    if anchored or "/" in body.rstrip("/"):
        pat = prefix + body
    else:
        if base_rel:
            pat = f"{base_rel}/**/{body}"
        else:
            pat = f"**/{body}"

    return f"!{pat}" if negated else pat


def _read_gitignore_patterns(gitignore_file: Path, base_rel: str) -> list[str]:
    try:
        with open(gitignore_file, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return []
    patterns: list[str] = []
    for raw in lines:
        translated = _translate_gitignore_pattern(raw, base_rel)
        if translated is not None:
            patterns.append(translated)
    return patterns


def _is_pruned_dir_name(name: str) -> bool:
    return name in IGNORE_DIRS or name.startswith(".srcly")


def _load_gitignore_spec(
    root_path: Path, cancel: Optional[CancelToken] = None
) -> tuple[Path, PathSpec | None]:
    """
    Load a PathSpec representing .gitignore rules visible from the given
    root path, honoring nested .gitignore files similarly to Git.

    We treat the *repository root* (where .git lives) as the base for all
    ignore patterns, so that scanning a subdirectory still respects repo-level
    .gitignore files and nested ones.

    Only .gitignore files that can affect the scan are read: those in the
    ancestors between the repo root and ``root_path``, and those inside the
    ``root_path`` subtree. Directories the scan will never enter (built-in
    ignore dirs such as ``node_modules``, or directories already gitignored by
    a parent rule) are pruned, matching Git, which never re-includes files
    beneath an excluded directory.
    """
    repo_root = find_repo_root(root_path)
    root_path = root_path.resolve()

    all_patterns: list[str] = []

    def rel_of(path: Path) -> str:
        return "" if path == repo_root else path.relative_to(repo_root).as_posix()

    # Ancestors from the repo root down to (but excluding) root_path.
    try:
        ancestors = list(reversed(root_path.relative_to(repo_root).parents))
    except ValueError:
        ancestors = []
    for rel in ancestors:
        directory = repo_root / rel
        if directory == root_path:
            continue
        all_patterns.extend(_read_gitignore_patterns(directory / ".gitignore", rel_of(directory)))

    from pathspec import PathSpec

    spec = PathSpec.from_lines("gitwildmatch", all_patterns) if all_patterns else None

    for dirpath, dirnames, filenames in os.walk(root_path):
        if cancel is not None:
            cancel.raise_if_cancelled()
        current = Path(dirpath)

        if ".gitignore" in filenames:
            added = _read_gitignore_patterns(current / ".gitignore", rel_of(current))
            if added:
                all_patterns.extend(added)
                spec = PathSpec.from_lines("gitwildmatch", all_patterns)

        dirnames[:] = [
            d
            for d in dirnames
            if not _is_pruned_dir_name(d)
            and not _is_gitignored(current / d, repo_root, spec, is_dir=True)
        ]

    return repo_root, spec


def _is_gitignored(
    path: Path, ignore_root: Path, spec: PathSpec | None, *, is_dir: bool = False
) -> bool:
    """
    Return True if the given path should be ignored according to the
    provided PathSpec and root_path.

    Pass ``is_dir=True`` for directories: directory-only patterns such as
    ``build/`` only match when the path carries a trailing slash.
    """
    if spec is None:
        return False

    try:
        rel = path.relative_to(ignore_root)
    except ValueError:
        rel = path

    rel_str = rel.as_posix()
    if is_dir:
        rel_str += "/"
    return spec.match_file(rel_str)


@dataclass
class DiscoveryResult:
    """Files a scan should analyze, plus what discovery left out."""

    files: list[str] = field(default_factory=list)
    # Directory path -> number of gitignored files directly inside it.
    ignored_counts: dict[str, int] = field(default_factory=dict)
    skipped_binary: int = 0
    skipped_minified: int = 0
    # True when the listing came from ``git ls-files`` (honoring
    # .git/info/exclude and global excludes), False for the pathspec walk.
    used_git: bool = False
    # Size of each file in ``files`` that the listing already knows.
    sizes: dict[str, int] = field(default_factory=dict)

    root: str = ""

    @property
    def folder_count(self) -> int:
        """Folders the scan tree will have below the root (ancestors of listed files)."""
        folders: set[str] = set()
        for f in self.files:
            parent = os.path.dirname(f)
            while parent != self.root and parent not in folders and len(parent) > len(self.root):
                folders.add(parent)
                parent = os.path.dirname(parent)
        return len(folders)


def _has_ignored_extension(name: str) -> bool:
    # endswith rather than Path.suffix so multi-part entries like ".min.js" match.
    return name.lower().endswith(_IGNORE_EXTENSIONS)


_IGNORE_EXTENSIONS = tuple(IGNORE_EXTENSIONS)


def _looks_minified(chunk: bytes) -> bool:
    if len(chunk) < 2048:
        return False
    lines = chunk.count(b"\n") + 1
    return len(chunk) / lines >= MINIFIED_MIN_AVG_LINE_LENGTH


def classify_candidate(path: Path) -> str:
    """
    Decide whether a discovered file should be analyzed.

    Returns "ok", "ignored" (built-in ignore lists), "binary", or "minified".
    Only "binary" and "minified" need to read the file, and only its head.
    """
    return _classify_by_name(path) or _classify_by_content(path)


def _classify_by_name(path: Path) -> str | None:
    """ "ignored" or "binary" when the file's name alone says so."""
    name = path.name
    if name in IGNORE_FILES or _has_ignored_extension(name):
        return "ignored"
    if path.suffix.lower() in BINARY_EXTENSIONS:
        return "binary"
    return None


def _classify_by_content(path: Path) -> str:
    """ "ok", "binary" or "minified", from the head of the file."""
    check_minified = path.suffix.lower() in MINIFIED_CHECK_EXTENSIONS
    try:
        with open(path, "rb") as f:
            chunk = f.read(MINIFIED_SNIFF_BYTES if check_minified else BINARY_SNIFF_BYTES)
    except OSError:
        # Unreadable now; let the analyzer report it so it shows up flagged.
        return "ok"
    if b"\0" in chunk[:BINARY_SNIFF_BYTES]:
        return "binary"
    if check_minified and _looks_minified(chunk):
        return "minified"
    return "ok"


def _has_pruned_component(rel_parts) -> bool:
    return any(_is_pruned_dir_name(part) for part in rel_parts)


def _start_git_ls_files(root_path: Path, *args: str) -> subprocess.Popen | None:
    """Start ``git ls-files -z`` in ``root_path``; ``_git_ls_files_output`` reads it."""
    try:
        return subprocess.Popen(
            ["git", "-c", "core.quotepath=off", "ls-files", "-z", *args],
            cwd=root_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _git_ls_files_output(proc: subprocess.Popen | None) -> list[str] | None:
    """The paths a ``_start_git_ls_files`` process lists; None if git is unavailable or fails."""
    if proc is None:
        return None
    try:
        stdout, _ = proc.communicate(timeout=120)
    except (OSError, subprocess.SubprocessError):
        proc.kill()
        proc.communicate()
        return None
    if proc.returncode != 0:
        return None
    return [p for p in stdout.decode("utf-8", "surrogateescape").split("\0") if p]


def _start_work_tree_check(root_path: Path) -> subprocess.Popen | None:
    """Start git's answer to "is this folder inside a work tree?"; ``_is_work_tree`` reads it."""
    try:
        return subprocess.Popen(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=root_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _is_work_tree(proc: subprocess.Popen | None) -> bool:
    if proc is None:
        return False
    try:
        stdout, _ = proc.communicate(timeout=30)
    except (OSError, subprocess.SubprocessError):
        proc.kill()
        proc.communicate()
        return False
    return proc.returncode == 0 and stdout.strip() == b"true"


def _is_inside_git_work_tree(root_path: Path) -> bool:
    return _is_work_tree(_start_work_tree_check(root_path))


@dataclass
class _GitListing:
    """One repository's ``git ls-files`` view, before classification."""

    files: list[str]
    """Existing candidate files (absolute), outside pruned directories."""
    stats: list[os.stat_result]
    """``os.stat`` of each entry in ``files``, in the same order."""
    nested: list[Path]
    """Checked-out submodules and nested repositories, listed with their own git."""
    ignored: list[str]
    """Ignored entries relative to the root; wholly ignored trees end in "/"."""


def _list_with_git(
    root_path: Path, cancel: CancelToken | None = None, *, include_ignored: bool = True, check_work_tree: bool = False
) -> _GitListing | None:
    """
    List ``root_path`` with ``git ls-files --cached --others --exclude-standard``.

    Returns None if git cannot list the tree, or with ``check_work_tree`` if the folder is not
    inside a work tree. Nested repositories and submodules show up as directories and are
    returned in ``nested``.
    """
    # All of git's answers are asked for at once: each call is 15 to 40 ms of waiting.
    # --directory collapses wholly ignored trees (node_modules, build output) into one
    # "dir/" entry; listing every file in them costs seconds on big repos.
    work_tree = _start_work_tree_check(root_path) if check_work_tree else None
    listing_ignored = _start_git_ls_files(root_path, "--others", "--ignored", "--exclude-standard", "--directory") if include_ignored else None
    listed = _git_ls_files_output(_start_git_ls_files(root_path, "--cached", "--others", "--exclude-standard"))
    ignored = _git_ls_files_output(listing_ignored) if include_ignored else []
    inside = _is_work_tree(work_tree) if check_work_tree else True
    if listed is None or not inside:
        return None

    listing = _GitListing(files=[], stats=[], nested=[], ignored=list(dict.fromkeys(ignored or [])))
    root_str = str(root_path)
    seen: set[str] = set()
    for rel in listed:
        if cancel is not None:
            cancel.raise_if_cancelled()
        rel = rel.rstrip("/")
        # A path can appear twice (e.g. tracked but with merge stages).
        if rel in seen:
            continue
        seen.add(rel)
        # Plain strings: git lists thousands of paths, and a ``Path`` for each costs more than its ``stat``.
        parts = rel.split("/")
        if not rel or _has_pruned_component(parts[:-1]):
            continue
        full = os.path.join(root_str, *parts)
        # One stat per file: the fingerprint reuses it, and repos list thousands.
        try:
            st = os.stat(full)
        except OSError:
            # Tracked but deleted in the working tree, or a dangling symlink.
            continue
        if stat.S_ISDIR(st.st_mode):
            # Submodule (gitlink) or untracked nested repository. Only descend
            # into ones that are checked out; an uninitialized submodule is an
            # empty directory that git would resolve back to this repo.
            if (
                not os.path.islink(full)
                and not _is_pruned_dir_name(parts[-1])
                and os.path.exists(os.path.join(full, ".git"))
            ):
                listing.nested.append(Path(full))
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        listing.files.append(full)
        listing.stats.append(st)
    return listing


def git_inventory_files(root_path: Path) -> list[str] | None:
    """The tree scan's Git candidates, before per-view analysis filters.

    Tracked files stay visible even when they match an ignore rule. Structural
    views don't need the tree's ignored counts or its binary/minified sniff.
    None signals that callers should use their non-Git discovery fallback.
    """
    root_path = root_path.resolve()
    if not _is_inside_git_work_tree(root_path):
        return None
    pending = [root_path]
    files: list[str] = []
    while pending:
        listing = _list_with_git(pending.pop(), include_ignored=False)
        if listing is None:
            return None
        files.extend(listing.files)
        pending.extend(listing.nested)
    return files


def _discover_with_git(
    root_path: Path,
    result: DiscoveryResult,
    cancel: Optional[CancelToken],
    observer: ScanObserver,
    sniff: bool,
) -> bool:
    """
    Discover files with ``_list_with_git``.

    Returns False (leaving ``result`` untouched) if git cannot list the tree,
    so the caller can fall back to the pathspec walk.
    """
    listing = _list_with_git(root_path, cancel, check_work_tree=True)
    if listing is None:
        return False

    for full_str, st in zip(listing.files, listing.stats):
        path = Path(full_str)
        verdict = _classify_by_name(path) or (_classify_by_content(path) if sniff else "ok")
        if verdict == "ok":
            result.files.append(full_str)
            result.sizes[full_str] = st.st_size
        elif verdict == "binary":
            result.skipped_binary += 1
        elif verdict == "minified":
            result.skipped_minified += 1
    observer.discovering(len(result.files), str(root_path))

    for rel in listing.ignored:
        if rel.endswith("/"):
            # A wholly ignored directory; like the walk, count only files
            # sitting in directories the scan actually enters.
            continue
        rel_path = Path(rel)
        if _has_pruned_component(rel_path.parts[:-1]):
            continue
        parent = str((root_path / rel_path).parent)
        result.ignored_counts[parent] = result.ignored_counts.get(parent, 0) + 1

    for nested_root in listing.nested:
        _discover_into(nested_root, result, cancel, observer, sniff)
    return True


def _git_info_exclude(root_path: Path) -> Path | None:
    """The repo's .git/info/exclude (shared by worktrees), or None if ``root_path`` isn't in a work tree."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree", "--git-path", "info/exclude"],
            cwd=root_path,
            capture_output=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = proc.stdout.decode("utf-8", "surrogateescape").splitlines()
    if proc.returncode != 0 or len(lines) != 2 or lines[0] != "true":
        return None
    # Printed relative to the cwd unless it lives outside it (worktrees).
    return root_path / lines[1]


def _git_global_excludes_file(root_path: Path) -> Path:
    try:
        proc = subprocess.run(
            ["git", "config", "--path", "core.excludesFile"],
            cwd=root_path,
            capture_output=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        proc = None
    if proc is not None and proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.decode("utf-8", "surrogateescape").strip()).expanduser()
    config_home = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(config_home) / "git" / "ignore"


@dataclass
class FingerprintInputs:
    """What a git-based scan of a root depends on, for the analysis cache."""

    stats: dict[str, os.stat_result] = field(default_factory=dict)
    """Files whose path, mtime and size matter: candidates plus ignore-rule files."""
    names: list[str] = field(default_factory=list)
    """Entries whose presence alone matters: gitignored files (shown as counts)."""


def git_fingerprint_inputs(root_path: Path) -> FingerprintInputs | None:
    """
    The files a scan of ``root_path`` reads, from the same git listing as discovery.

    Includes every candidate (before binary/minified checks), each tracked or
    untracked .gitignore, .git/info/exclude and the global excludes file, so a
    file that becomes un-ignored still changes the result. Returns None when
    ``root_path`` (or a nested repository) can't be listed with git; callers
    then fall back to walking the tree.
    """
    root_path = root_path.resolve()
    inputs = FingerprintInputs()
    rule_files: list[Path] = []
    pending = [root_path]
    while pending:
        repo = pending.pop()
        info_exclude = _git_info_exclude(repo)
        if info_exclude is None:
            return None
        if not rule_files:
            rule_files.append(_git_global_excludes_file(repo))
        listing = _list_with_git(repo)
        if listing is None:
            return None
        rule_files.append(info_exclude)
        inputs.stats.update(zip(listing.files, listing.stats))
        inputs.names.extend(str(repo / rel) for rel in listing.ignored)
        pending.extend(listing.nested)
    for path in rule_files:
        try:
            inputs.stats[str(path)] = os.stat(path)
        except OSError:
            continue
    return inputs


def _discover_with_walk(
    root_path: Path,
    result: DiscoveryResult,
    cancel: Optional[CancelToken],
    observer: ScanObserver,
    sniff: bool,
) -> None:
    """Fallback discovery: os.walk plus translated nested .gitignore files."""
    ignore_root, gitignore_spec = _load_gitignore_spec(root_path, cancel)

    for dirs_walked, (root_dir, dirs, files) in enumerate(os.walk(root_path)):
        if cancel is not None:
            cancel.raise_if_cancelled()
        root_dir_path = Path(root_dir)
        if dirs_walked % DISCOVERY_REPORT_EVERY_DIRS == 0:
            observer.discovering(len(result.files), root_dir)

        # Prune ignored directories in place so os.walk skips them.
        dirs[:] = [
            d
            for d in dirs
            if not _is_pruned_dir_name(d)
            and not _is_gitignored(root_dir_path / d, ignore_root, gitignore_spec, is_dir=True)
        ]

        current_ignored_count = 0
        for file in files:
            file_path = root_dir_path / file
            if file in IGNORE_FILES or _has_ignored_extension(file):
                continue
            if _is_gitignored(file_path, ignore_root, gitignore_spec):
                current_ignored_count += 1
                continue
            verdict = classify_candidate(file_path) if sniff else (_classify_by_name(file_path) or "ok")
            if verdict == "ok":
                result.files.append(str(file_path))
            elif verdict == "binary":
                result.skipped_binary += 1
            elif verdict == "minified":
                result.skipped_minified += 1

        if current_ignored_count > 0:
            result.ignored_counts[str(root_dir_path)] = current_ignored_count


def _discover_into(
    root_path: Path,
    result: DiscoveryResult,
    cancel: Optional[CancelToken],
    observer: ScanObserver,
    sniff: bool,
) -> None:
    if _discover_with_git(root_path, result, cancel, observer, sniff):
        result.used_git = True
        return
    _discover_with_walk(root_path, result, cancel, observer, sniff)


def discover_files(
    root_path: Path,
    *,
    cancel: Optional[CancelToken] = None,
    observer: ScanObserver = NULL_OBSERVER,
    sniff: bool = True,
) -> DiscoveryResult:
    """
    Find the files a scan of ``root_path`` will analyze.

    With ``sniff=False`` no file is opened: ``files`` then still holds the binary and minified files
    that only their content gives away. The scan asks for that, and its workers sniff each file
    just before they read it (``scan_file``), ten at a time instead of one.

    Inside a git work tree this asks git (``ls-files --cached --others
    --exclude-standard``), so .gitignore, .git/info/exclude, and the global
    excludes file all apply. Elsewhere, or if git fails, it walks the tree and
    applies translated .gitignore patterns. Either way the built-in ignore
    lists in ``config`` apply, and binary and minified files are skipped.

    Shared by the scan and the landing-page estimate so the two agree.
    """
    root_path = root_path.resolve()
    result = DiscoveryResult(root=str(root_path))
    _discover_into(root_path, result, cancel, observer, sniff)
    return result


def ignored_root(root: Path) -> IgnoredRoot | None:
    """The Git ignore rule that hides ``root`` itself, else None. The topmost ignored folder is the one the rule names."""
    from app.models import IgnoredRoot

    root = root.resolve()
    try:
        top = Path(_git_text(root, "rev-parse", "--show-toplevel").strip()).resolve()
        if root == top:
            return None
        rel = root.relative_to(top)
        # No slash at the end: with one, a folder also matches a rule for its contents (`generated/*`), which can let files back in.
        folders = [p.as_posix() for p in [*reversed(rel.parents), rel] if p != Path(".")]
        out = _git_text(top, "check-ignore", "-v", "-z", "--stdin", stdin="\0".join(folders))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    fields = out.split("\0")
    for source, line, pattern, path in zip(*(fields[i::4] for i in range(4))):
        if not pattern.startswith("!"):
            return IgnoredRoot(folder=str(top / path.rstrip("/")), pattern=pattern, source=f"{source}:{line}")
    return None


def _git_text(cwd: Path, *args: str, stdin: str | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, input=stdin, capture_output=True, text=True, check=True, timeout=10).stdout


def _should_log_file_progress(completed_count: int, total_count: int) -> bool:
    """
    Decide whether to emit a per-file progress log.

    Rules:
    - If there are fewer than 10 files, log every file.
    - Otherwise:
      - Log the first 10 files.
      - Log at 15 and 20.
      - Log every 25th file after that (25, 50, 75, ...).
      - Always log the final file when done.
    """
    if total_count < 10:
        return True

    if completed_count <= 10:
        return True

    if completed_count in (15, 20):
        return True

    if completed_count % 25 == 0:
        return True

    if completed_count == total_count:
        return True

    return False

def analyze_single_file(file_path: str):
    """
    Wrapper to analyze a single file safely.
    Must be top-level for multiprocessing pickling.
    """
    try:
        # Lizard misreads JS template literals (a one-line arrow function took in 1,300 lines),
        # so JS goes through the same tree-sitter analyzer as TypeScript.
        if file_path.endswith((".ts", ".tsx", ".jsx", *JS_SUFFIXES)) or file_path.lower().endswith(TEMPLATE_SUFFIXES):
            analyzer = get_ts_analyzer()
            return analyzer.analyze_file(file_path)
        if file_path.endswith(".css") or file_path.endswith(".scss"):
            analyzer = get_css_analyzer()
            return analyzer.analyze_file(file_path)
        if file_path.endswith(".md") or file_path.endswith(".markdown"):
            analyzer = get_md_analyzer()
            return analyzer.analyze_file(file_path)
        if file_path.endswith(".ipynb"):
            analyzer = get_ipynb_analyzer()
            return analyzer.analyze_file(file_path)
        if file_path.endswith(".py"):
             # We can cache it similarly if we want, or just instantiate. 
             # For consistency let's add a getter or just instantiate for now to avoid circular imports / global clutter
             # actually lets follow pattern
             return get_python_analyzer().analyze_file(file_path)

        # lizard has no reader for .yaml, .mdx, .sh, .html, dotfiles, etc. It
        # would run its C tokenizer anyway, which finds no functions and can
        # take gigabytes on one long line. A line count gives the same nloc.
        if get_reader_for(file_path) is None:
            return _lizard().FileInformation(file_path, count_lizard_style_nloc(Path(file_path)), [])
        return _lizard().analyze_file(file_path)
    except Exception as e:
        # Return error info instead of crashing
        return {"error": str(e), "filename": file_path}


def scan_file(file_path: str):
    """
    What a scan worker does with one listed file. Returns "binary" or "minified" for a file
    the scan skips, else what ``analyze_file_node`` returns.
    """
    verdict = _classify_by_content(Path(file_path))
    if verdict != "ok":
        return verdict
    return analyze_file_node(file_path)


def _file_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


@cache
def _tree_layout():
    """The tree models' layout, with ``tree_json`` set up to write it in this process."""
    from app.services import tree_json, tree_layout

    layout = tree_layout.from_models()
    tree_json.configure(layout)
    return layout


def analyze_file_node(file_path: str):
    """
    Analyze one file and write its tree node.

    Returns the node as JSON bytes with the file's metrics (``tree_json.write_file``), or the
    analyzer's error dict. A scan worker gets ``tree_json`` configured by its parent; elsewhere
    the first call does it.
    """
    from app.services import tree_json

    if not tree_json.FOLDER_CLOSE:
        _tree_layout()
    file_info = analyze_single_file(file_path)
    if isinstance(file_info, dict):
        return file_info
    try:
        st = os.stat(file_path)
        last_modified, file_size = st.st_mtime, st.st_size
    except OSError:
        last_modified, file_size = 0.0, 0
    node, metrics = tree_json.write_file(
        os.path.basename(file_path), file_path, language_for_path(file_path), file_info, last_modified, file_size
    )
    return node.encode(), metrics


def _run_file_analyses_with_hard_timeouts(
    files_to_scan: list[str],
    timeout_seconds: float,
    max_workers: int,
    *,
    verbose: bool = True,
    cancel: Optional[CancelToken] = None,
    observer: ScanObserver = NULL_OBSERVER,
    worker_init: Optional[tuple] = None,
) -> tuple[dict[str, tuple[bytes, dict] | str], list[dict]]:
    """
    Analyze files in a pool of worker processes with a *hard* per-file timeout.

    Returns what ``scan_file`` gave for each file by path (a node and metrics, or why the
    file was skipped), and one failure dict (``{"filename", "error", "reason"}``) per file
    that timed out, crashed, or raised, so the tree builder can keep those files as fallback
    nodes. See ``scan_workers`` for the pool mechanics. Raises ``ScanCancelled`` if
    ``cancel`` fires.
    """

    def on_file_start(index: int, total: int, path: str) -> None:
        observer.file_started(path)
        # Log every file as a worker starts on it so we can identify the
        # last-started file if analysis hangs or crashes.
        if verbose:
            print(f"➡️ [{index}/{total}] Starting analysis: {path}", file=sys.stderr, flush=True)

    skipped = 0

    def on_file_done(completed: int, total: int, path: str, result, failure: FileFailure | None) -> None:
        # A worker found the file binary or minified: it is not one of the files that progress counts.
        nonlocal skipped
        skipped += isinstance(result, str)
        completed, total = completed - skipped, total - skipped
        observer.file_done(
            completed,
            total,
            path,
            failure.reason if failure else None,
            failure.detail if failure else "",
        )
        if not verbose:
            return
        if failure is None:
            if _should_log_file_progress(completed, total):
                print(f"✅ [{completed}/{total}] Analyzed {path}", file=sys.stderr, flush=True)
        elif failure.reason == "timeout":
            print(f"❌ [{completed}/{total}] Timeout analyzing {path} after {failure.detail} (terminated)", file=sys.stderr, flush=True)
        else:
            print(f"❌ [{completed}/{total}] Error analyzing {path}: {failure.detail}", file=sys.stderr, flush=True)

    outcome = run_file_analyses(
        files_to_scan,
        timeout_seconds=timeout_seconds,
        max_workers=max_workers,
        cancel=cancel,
        on_file_start=on_file_start,
        on_file_done=on_file_done,
        worker_init=worker_init,
    )
    failures = [
        {"filename": f.path, "error": f.detail, "reason": f.reason}
        for f in outcome.failures
    ]
    return dict(outcome.results), failures


# Fallback LOC for files the analyzer could not finish: read at most this many
# bytes so a pathological file cannot stall tree building.
FALLBACK_LOC_MAX_BYTES = 32 * 1024 * 1024


def count_fallback_loc(path: Path) -> int:
    """Count non-blank lines, as a cheap stand-in for lizard's ``nloc``."""
    count = 0
    read = 0
    try:
        with open(path, "rb") as f:
            for line in f:
                read += len(line)
                if read > FALLBACK_LOC_MAX_BYTES:
                    break
                if line.strip():
                    count += 1
    except OSError:
        return 0
    return count


# lizard's C tokenizer, used for files with no reader, drops ``//`` comments and
# ``#word`` lines (it parses them as preprocessor directives). That covers YAML
# and shell comments and Markdown headings.
_LIZARD_MACRO_LINE = re.compile(rb"#\s*\w")


def count_lizard_style_nloc(path: Path) -> int:
    """Approximate lizard's ``nloc`` for a file lizard has no reader for.

    Counts non-blank lines, skipping lines that start with ``//`` or ``#word``.
    This matches lizard exactly on most such files; the rest differ where
    lizard reads an apostrophe in prose as the start of a multi-line string.
    Streams the file, so memory stays flat regardless of size.
    """
    count = 0
    try:
        with open(path, "rb") as f:
            for line in f:
                stripped = line.strip()
                if not stripped or stripped.startswith(b"//") or _LIZARD_MACRO_LINE.match(stripped):
                    continue
                count += 1
    except OSError:
        return 0
    return count


def _failed_file_metrics(path: str, failure: dict) -> dict:
    """What we can fill in for a file whose analysis failed. Every other metric stays N/A: nothing was measured, so nothing is 0."""
    status = str(failure.get("reason") or "error")
    error = str(failure.get("error") or "")
    # A file over the size cap was skipped on purpose, not a failure.
    skipped = status == "too_large"
    detail = f": {error}" if error else ""
    try:
        st = os.stat(path)
        last_modified, file_size = st.st_mtime, st.st_size
    except OSError:
        last_modified, file_size = 0.0, 0
    return {
        "loc": count_fallback_loc(Path(path)),
        "last_modified": last_modified,
        "file_size": file_size,
        "file_count": 1,
        "analysis_status": status,
        "analysis_error": error,
        "analysis_failed_count": 0 if skipped else 1,
        "na_reason": f"Skipped{detail}" if skipped else f"Analysis failed ({status}){detail}",
    }


def _too_large_failure(path: str, size: int) -> dict:
    """The failure dict of a file over the size cap: it keeps its place in the tree with fallback metrics and status ``too_large``."""
    return {
        "filename": path,
        "error": f"{size / 1e6:.1f} MB is over the {MAX_ANALYZED_FILE_BYTES / 1e6:.1f} MB analysis limit",
        "reason": "too_large",
    }


def scan_codebase(
    root_path: Path,
    *,
    verbose: bool = True,
    cancel: Optional[CancelToken] = None,
    observer: Optional[ScanObserver] = None,
) -> Node:
    """``scan_codebase_json`` as a ``Node`` tree, for callers that walk it. Reading the JSON back costs more than the scan."""
    from app.models import Node

    return Node.model_validate_json(scan_codebase_json(root_path, verbose=verbose, cancel=cancel, observer=observer))


def scan_codebase_json(
    root_path: Path,
    *,
    verbose: bool = True,
    cancel: Optional[CancelToken] = None,
    observer: Optional[ScanObserver] = None,
) -> bytes:
    """
    Scan ``root_path`` and return the analysis tree as JSON, the bytes ``Node.model_dump_json(by_alias=True)`` gives.

    Raises ``ScanCancelled`` if ``cancel`` fires (or ``cancel_all_scans`` is
    called) before the scan finishes; worker processes are always cleaned up.
    ``observer`` receives progress callbacks (see ``scan_progress``).
    """
    token = cancel or CancelToken()
    with track_scan(token):
        return _scan_codebase(
            root_path, verbose=verbose, cancel=token, observer=observer or NULL_OBSERVER
        )


def _scan_codebase(
    root_path: Path, *, verbose: bool, cancel: CancelToken, observer: ScanObserver
) -> bytes:
    if verbose:
        print(f"🔍 Scanning: {root_path}", file=sys.stderr, flush=True)

    scan_workers.warm_up()  # the workers' imports run while the files are listed
    # So does the import of the models: it needs about as long as this thread waits for git.
    importing = threading.Thread(target=_tree_layout)
    importing.start()
    observer.discovering(0, str(root_path))

    discovery = discover_files(root_path, cancel=cancel, observer=observer, sniff=False)
    # Largest first: the long analyses start early and the last files are small, so the workers finish together.
    sizes = {path: discovery.sizes[path] if path in discovery.sizes else _file_size(path) for path in discovery.files}
    files_to_scan = sorted((path for path, size in sizes.items() if size <= MAX_ANALYZED_FILE_BYTES), key=sizes.__getitem__, reverse=True)
    # No worker reads a file over the cap, so the few there are get sniffed here.
    big = {path: _classify_by_content(Path(path)) for path, size in sizes.items() if size > MAX_ANALYZED_FILE_BYTES}
    oversized = [_too_large_failure(path, sizes[path]) for path, verdict in big.items() if verdict == "ok"]
    if verbose and oversized:
        print(
            f"⏭️ {len(oversized)} files over {MAX_ANALYZED_FILE_BYTES / 1e6:.1f} MB keep a line count only",
            file=sys.stderr,
            flush=True,
        )

    if verbose:
        print(
            f"📂 Analyzing {len(files_to_scan)} source files... (workers={MAX_ANALYSIS_WORKERS}, timeout={PER_FILE_ANALYSIS_TIMEOUT_SECONDS}s)",
            file=sys.stderr,
            flush=True,
        )

    from app.services import tree_json

    importing.join()
    observer.analyzing(len(files_to_scan))
    results, failures = _run_file_analyses_with_hard_timeouts(
        files_to_scan=files_to_scan,
        timeout_seconds=PER_FILE_ANALYSIS_TIMEOUT_SECONDS,
        max_workers=MAX_ANALYSIS_WORKERS,
        verbose=verbose,
        cancel=cancel,
        observer=observer,
        worker_init=(tree_json.configure, (_tree_layout(),)),
    )
    nodes = {path: result for path, result in results.items() if not isinstance(result, str)}
    skipped = [*big.values(), *(result for result in results.values() if isinstance(result, str))]
    binary, minified = discovery.skipped_binary + skipped.count("binary"), discovery.skipped_minified + skipped.count("minified")
    if verbose and (binary or minified):
        print(
            f"⏭️ Skipped {binary} binary and {minified} minified files",
            file=sys.stderr,
            flush=True,
        )
    cancel.raise_if_cancelled()
    observer.building()
    return _join_tree(root_path, nodes, [*failures, *oversized], discovery.ignored_counts)


def _join_tree(root_path: Path, nodes: dict[str, tuple[bytes, dict]], failures: list[dict], ignored_counts: dict[str, int]) -> bytes:
    """Put the files' nodes under their folders and write the whole tree."""
    from app.services import tree_json

    files: dict[str, tuple[bytes, dict] | dict] = {**nodes, **{failure["filename"]: failure for failure in failures}}
    # A folder is [name, path, children]; a child is a folder or a file's (node, metrics).
    root_str = str(root_path)
    root: list = ["root", root_str, []]
    folders = {root_str: root}
    below_root = root_str if root_str.endswith(os.sep) else root_str + os.sep

    # Workers finish in any order; build the tree in path order so an unchanged repo always serializes to the same bytes.
    for filename in sorted(files):
        path = filename
        if filename.startswith(below_root):
            # What ``Path.relative_to`` gives for a path that discovery made, without the cost of a ``Path``.
            parts = filename[len(below_root):].split(os.sep)
        else:
            try:
                parts = Path(filename).relative_to(root_path).parts
            except ValueError:
                continue
            path = str(Path(filename))

        folder = root
        key = root_str
        for part in parts[:-1]:
            key = os.path.join(key, part)
            if key not in folders:
                folders[key] = [part, key, []]
                folder[2].append(folders[key])
            folder = folders[key]

        file = files[filename]
        if isinstance(file, dict):
            # Failed files stay in the tree with fallback metrics.
            metrics = _failed_file_metrics(path, file)
            file = tree_json.write_failed_file(parts[-1], path, metrics).encode(), metrics
        folder[2].append(file)

    gitignored = _gitignored_totals(root_path, ignored_counts)
    out: list[bytes] = []
    separator, close = b",", tree_json.FOLDER_CLOSE.encode()

    def write(folder: list) -> dict:
        """Append the folder's node to ``out`` and return its metrics."""
        name, path, children = folder
        at = len(out)
        out.append(b"")  # the folder's opening, known once its children's metrics are
        child_metrics = []
        for i, child in enumerate(children):
            if i:
                out.append(separator)
            if isinstance(child, list):
                child_metrics.append(write(child))
            else:
                out.append(child[0])
                child_metrics.append(child[1])
        out.append(close)
        metrics = tree_json.folder_metrics(child_metrics)
        out[at] = tree_json.folder_open(name, path, {**metrics, "gitignored_count": gitignored.get(path, 0)}).encode()
        return metrics

    write(root)
    return b"".join(out)


def _gitignored_totals(root_path: Path, ignored_counts: dict[str, int]) -> dict[str, int]:
    """
    Each folder's ``gitignored_count``: the ignored files anywhere below it. Counts are
    rolled up from every directory that had ignored files, even ones with no analyzed
    files (and so no node of their own).
    """
    totals: dict[str, int] = {}
    root_str = str(root_path)
    for dir_path, count in ignored_counts.items():
        current = Path(dir_path)
        while True:
            key = str(current)
            totals[key] = totals.get(key, 0) + count
            if key == root_str or current.parent == current:
                break
            current = current.parent
    return totals
