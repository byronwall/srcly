"""
Where the data-flow engine comes from, and whether a root can use it.

Pure lookups: nothing here starts a process. The reasons a root is N/A that
can be decided without spawning (no Node, no engine, no TypeScript or Python
project, no mypy for a Python one) are decided here; the rest (a broken config,
no source files, a crash) come from the child.

A root with a tsconfig or jsconfig is analyzed as TypeScript (the engine reads
both, and the checker reads JavaScript), and so is a ``package.json`` root with
source files. Otherwise a root with a Python project file or ``.py`` files is
analyzed as Python: the engine runs ``engine/python/srcly_pyfacts.py`` with this
server's own interpreter, which has mypy because srcly depends on it. Any other
root with JavaScript or TypeScript files is analyzed with no config: the engine
infers its options in memory and names the null-proof limit.
"""

from __future__ import annotations

import functools
import importlib.util
import os
import shutil
import sys
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

NODE_ENV = "SRCLY_NODE"
DEV_ENV = "SRCLY_ENGINE_DEV"

# server/app/services/dataflow -> repository root
_REPO_ROOT = Path(__file__).resolve().parents[4]
ENGINE_DIR = _REPO_ROOT / "engine"

_SKIP_DIRS = {"node_modules", ".git", "dist", "build", ".next", ".output", ".vinxi", "coverage", "__pycache__", "site-packages", "venv"}
_PYTHON_PROJECT_FILES = ("pyproject.toml", "setup.py", "setup.cfg")
_PROJECT_CONFIGS = ("tsconfig.json", "jsconfig.json")
_SCRIPT_SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
_DECLARATION_SUFFIXES = (".d.ts", ".d.mts", ".d.cts")


@dataclass(frozen=True)
class Launch:
    """How to start the engine: argv before ``--root``, and the working directory."""

    argv: tuple[str, ...]
    cwd: Path
    kind: str  # "bundle" | "dev" | "test"


@dataclass(frozen=True)
class Availability:
    available: bool
    reason: str | None = None
    message: str | None = None
    node: str | None = None
    launch: Launch | None = None
    language: str = "typescript"  # "typescript" | "python"
    # The interpreter that runs the engine's Python helper (Python roots only).
    python: str | None = None
    # Python apps below a root that is analyzed as TypeScript, relative to it.
    python_apps: tuple[str, ...] = ()


def locate_node() -> str | None:
    """``SRCLY_NODE`` when set and executable, else ``node`` on PATH."""
    explicit = os.environ.get(NODE_ENV)
    if explicit:
        return explicit if os.access(explicit, os.X_OK) else None
    return shutil.which("node")


def locate_bundle(node: str) -> Launch | None:
    """
    The engine entry, in order: with ``SRCLY_ENGINE_DEV=1``, the TypeScript
    source run through the engine's own ``tsx`` (so a checkout never runs a
    stale bundle that ``build-srcly.sh`` left in ``app/engine``); then the
    bundle packaged in the wheel, then the repository's built bundle.
    """
    if os.environ.get(DEV_ENV) == "1":
        entry = ENGINE_DIR / "bin" / "srcly-engine.ts"
        if entry.is_file() and (ENGINE_DIR / "node_modules" / "tsx").is_dir():
            # `--import tsx` resolves from the working directory, so run in engine/.
            return Launch((node, "--import", "tsx", str(entry)), ENGINE_DIR, "dev")
    try:
        packaged = resources.files("app") / "engine" / "srcly-engine.mjs"
        if packaged.is_file():
            path = Path(os.fspath(packaged))
            return Launch((node, str(path)), path.parent, "bundle")
    except (ModuleNotFoundError, TypeError):
        pass
    built = ENGINE_DIR / "dist" / "srcly-engine.mjs"
    if built.is_file():
        return Launch((node, str(built)), built.parent, "bundle")
    return None


def has_tsconfig(root: Path, max_depth: int = 3) -> bool:
    """A ``tsconfig.json`` or ``jsconfig.json`` at ``root`` or a few levels below (not in dependency or build folders): the names the engine looks for."""
    stack = [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            if entry.is_file() and entry.name in _PROJECT_CONFIGS:
                return True
            if depth < max_depth and entry.is_dir(follow_symlinks=False):
                if entry.name in _SKIP_DIRS or entry.name.startswith("."):
                    continue
                stack.append((Path(entry.path), depth + 1))
    return False


def has_scripts(root: Path, max_depth: int = 3) -> bool:
    """A JavaScript or TypeScript source file at ``root`` or a few levels below."""
    stack = [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            if entry.is_file() and entry.name.endswith(_SCRIPT_SUFFIXES) and not entry.name.endswith(_DECLARATION_SUFFIXES):
                return True
            if depth < max_depth and entry.is_dir(follow_symlinks=False) and entry.name not in _SKIP_DIRS and not entry.name.startswith("."):
                stack.append((Path(entry.path), depth + 1))
    return False


def is_python_root(root: Path, max_depth: int = 2) -> bool:
    """A Python project file at ``root``, or ``.py`` files at most a couple of levels down."""
    if any((root / name).is_file() for name in _PYTHON_PROJECT_FILES):
        return True
    stack = [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            if entry.is_file() and entry.name.endswith(".py"):
                return True
            if depth < max_depth and entry.is_dir(follow_symlinks=False) and entry.name not in _SKIP_DIRS and not entry.name.startswith("."):
                stack.append((Path(entry.path), depth + 1))
    return False


@functools.cache
def python_apps(root: Path, max_depth: int = 3) -> tuple[str, ...]:
    """
    Folders below ``root`` to analyze as Python, where their imports resolve:
    a folder with ``manage.py`` (Django) wins over the project files around it;
    otherwise the deepest folder with a project file. A project file at the
    root itself names its packages instead (``mealie/``), since the root is
    taken by TypeScript.
    """
    django: list[Path] = []
    projects: list[Path] = []
    stack = [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        names = {e.name for e in entries if e.is_file()}
        if "manage.py" in names:
            django.append(folder)
        elif any(name in names for name in _PYTHON_PROJECT_FILES):
            projects.append(folder)
        for entry in entries:
            if depth < max_depth and entry.is_dir(follow_symlinks=False) and entry.name not in _SKIP_DIRS and not entry.name.startswith("."):
                stack.append((Path(entry.path), depth + 1))
    found = django or projects
    # A project file that only wraps a deeper app (a workspace, or the repo around src/manage.py) is not the app.
    apps = [f for f in found if not any(o != f and o.is_relative_to(f) for o in django + projects)]
    out: list[str] = []
    for app in apps:
        if app != root:
            out.append(app.relative_to(root).as_posix())
            continue
        for entry in sorted(os.scandir(root), key=lambda e: e.name):
            if entry.is_dir() and not entry.name.startswith(("test", ".")) and (Path(entry.path) / "__init__.py").is_file():
                out.append(entry.name)
    return tuple(sorted(out))


def python_checker() -> str | None:
    """This interpreter, when it can import mypy (the Python provider's type checker)."""
    return sys.executable if importlib.util.find_spec("mypy") is not None else None


def provider(root: Path) -> str | None:
    """
    The language provider the engine would use for ``root`` (``typescript`` or ``python``; None when it has
    neither), from the files alone: the same answer with and without Node.
    """
    if has_tsconfig(root) or ((root / "package.json").is_file() and has_scripts(root)):
        return "typescript"
    if is_python_root(root):
        return "python"
    return "typescript" if has_scripts(root) else None


def probe(root: Path) -> Availability:
    """Whether the engine can be started for ``root``, without starting it."""
    node = locate_node()
    if node is None:
        return Availability(False, "node-not-found", "Node.js was not found on PATH (set SRCLY_NODE to choose one).")
    launch = locate_bundle(node)
    if launch is None:
        return Availability(
            False,
            "engine-missing",
            "The data-flow engine is not bundled in this install (in a checkout, run `bash build-srcly.sh`, or set SRCLY_ENGINE_DEV=1 after `cd engine && pnpm install`).",
            node=node,
        )
    language = provider(root)
    if language == "typescript":
        return Availability(True, node=node, launch=launch, python_apps=python_apps(root))
    if language == "python":
        python = python_checker()
        if python is None:
            return Availability(
                False,
                "python-checker-not-found",
                f"{sys.executable} cannot import mypy, which the Python data-flow provider needs for checked types.",
                node=node,
                launch=launch,
                language="python",
            )
        return Availability(True, node=node, launch=launch, language="python", python=python)
    return Availability(False, "no-tsconfig", f"No JavaScript, TypeScript or Python project was found in {root}.", node=node, launch=launch)


def default_source(root: Path) -> Path:
    """The folder the engine treats as source: ``src`` when it exists, else the root."""
    src = root / "src"
    return src if src.is_dir() else root


def count_source_files(root: Path, limit: int = 20000, language: str = "typescript") -> int:
    """Source files under ``root`` (outside dependency and build folders), for the first-query timeout."""
    count = 0
    suffixes = (".py",) if language == "python" else _SCRIPT_SUFFIXES
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
        count += sum(1 for name in files if name.endswith(suffixes) and not name.endswith(_DECLARATION_SUFFIXES))
        if count >= limit:
            break
    return count
