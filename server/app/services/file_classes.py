"""
What kind of file a path is, from its repo-relative path, with the reason.

The findings queue ranks ``code``. Every other class stays visible in reports,
counted with its reason, so a snapshot or a long doc is never silently dropped
and never mistaken for a refactor target. The rules are path-only on purpose:
cheap, deterministic and easy to explain; the reason names the rule that fired.
A project whose layout the rules miss overrides them by glob in ``srcly.toml``
(``[classes]``, see ``srcly_config``).
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from typing import Literal, Optional

from app.services import srcly_config

FileClass = Literal["code", "test", "docs", "style", "fixture", "generated", "vendored", "config", "data"]
CLASSES: tuple[FileClass, ...] = ("code", "test", "docs", "style", "fixture", "generated", "vendored", "config", "data")

_VENDORED_DIRS = {"vendor", "vendors", "third_party", "third-party", "node_modules", "bower_components"}
_GENERATED_DIRS = {"dist", "build", "generated", "__generated__", "out"}
_FIXTURE_DIRS = {"fixtures", "__fixtures__", "fixture", "testdata", "__snapshots__", "snapshots", "examples", "golden"}
_TEST_DIRS = {"test", "tests", "__tests__", "e2e", "spec", "specs"}
_DOC_SUFFIXES = {".md", ".mdx", ".mdc", ".markdown", ".rst", ".txt", ".adoc"}
# Stylesheets have no functions to start at, and their size is not a refactor signal for code.
_STYLE_SUFFIXES = {".css", ".scss", ".sass", ".less", ".styl"}
# A schema file (.sql, .prisma) is one list of declarations: its size is not a refactor signal.
_DATA_SUFFIXES = {".csv", ".tsv", ".jsonl", ".ndjson", ".parquet", ".sql", ".prisma"}
_CONFIG_SUFFIXES = {".json", ".jsonc", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".lock", ".env"}
# Legal text and diagram sources: read by people, not run.
_DOC_NAMES = re.compile(r"(LICEN[CS]E|COPYING|NOTICE)([-_.][\w.-]*)?")
_DIAGRAM_SUFFIXES = {".dot", ".gv", ".draft"}
# Recognize configuration by name. Extensionless scripts can still be source.
_CONFIG_NAMES = {"Makefile": "Makefile", "GNUmakefile": "Makefile", "makefile": "Makefile", "CODEOWNERS": "CODEOWNERS"}
_CONFIG_DIRS = {".storybook"}
_SCRIPT_SUFFIXES = {".js", ".cjs", ".mjs", ".ts", ".cts", ".mts"}
# Source types: a file of one of these under `snapshots/` is code (`snapshots` is also a product word).
_SOURCE_SUFFIXES = _SCRIPT_SUFFIXES | {
    ".tsx", ".jsx", ".py", ".go", ".rs", ".java", ".rb", ".php", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".cs",
    ".kt", ".kts", ".swift", ".scala", ".m", ".mm", ".lua", ".vue", ".svelte", ".astro", ".sh",
}
_LOCKFILES = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "uv.lock", "poetry.lock", "Cargo.lock", "Gemfile.lock"}


def classify(path: str, root: Optional[Path] = None) -> tuple[FileClass, str]:
    """``(class, reason)`` for a path relative to ``root`` (``::symbol`` suffixes are ignored).

    With ``root``, a ``[classes]`` glob in ``srcly.toml`` wins over the rules below, and the
    reason names the glob. Without it, only the built-in rules apply.
    """
    if root is not None:
        config = srcly_config.load(root)
        if hit := config.class_override(path):
            return hit  # type: ignore[return-value]
        # The built-in rules read the Git-root path too, so a scan of a subfolder agrees with one of the repo.
        path = config.rel(path)
    p = PurePosixPath(path.split("::", 1)[0].replace("\\", "/"))
    name, suffix = p.name, p.suffix.lower()
    dirs = [part.lower() for part in p.parts[:-1]]

    if hit := next((d for d in dirs if d in _VENDORED_DIRS), None):
        return "vendored", f"under {hit}/"
    if ".min." in name:
        return "vendored", "minified (.min.)"
    if name in _LOCKFILES:
        return "generated", "lockfile"
    if ".generated." in name or name.endswith(("_pb2.py", ".pb.go")):
        return "generated", "generated file name"
    if hit := next((d for d in dirs if d in _GENERATED_DIRS), None):
        return "generated", f"under {hit}/"
    if suffix == ".snap":
        return "fixture", "test snapshot (.snap)"
    # `snapshots` is also a product word (a route `routes/admin/snapshots/[id].tsx`): there, only files that are not source.
    if hit := next((d for d in dirs if d in _FIXTURE_DIRS and (d != "snapshots" or suffix not in _SOURCE_SUFFIXES)), None):
        return "fixture", f"under {hit}/"
    if ".stories." in name:
        return "fixture", "Storybook story (.stories.)"
    if suffix in _DOC_SUFFIXES:
        return "docs", f"{suffix} document"
    if _DOC_NAMES.fullmatch(name):
        return "docs", "license or notice"
    if suffix in _DIAGRAM_SUFFIXES:
        return "docs", f"{suffix} diagram source"
    if suffix in _STYLE_SUFFIXES:
        return "style", f"{suffix} stylesheet"
    if hit := next((d for d in dirs if d in _TEST_DIRS), None):
        return "test", f"under {hit}/"
    if name.startswith("test_") or name.endswith(("_test.py", "_test.go")) or ".test." in name or ".spec." in name:
        return "test", "test file name"
    if name == "conftest.py":
        return "test", "pytest conftest"
    if hit := next((d for d in dirs if d in _CONFIG_DIRS), None):
        return "config", f"under {hit}/"
    if reason := _CONFIG_NAMES.get(name):
        return "config", reason
    if suffix in _SCRIPT_SUFFIXES and (".config." in name or name.startswith(".")):
        return "config", "tool config file"
    if suffix in _DATA_SUFFIXES:
        return "data", f"{suffix} data"
    if suffix in _CONFIG_SUFFIXES or (name.startswith(".") and not suffix) or name.startswith(".env"):
        return "config", f"{suffix or name} config"
    return "code", "source"
