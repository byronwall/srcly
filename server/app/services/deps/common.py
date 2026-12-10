"""Shared types and helpers for the language-neutral dependency graph."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

from app.config import IGNORE_DIRS

MAX_SOURCE_BYTES = 1_000_000
SourceSignature = tuple[tuple[Path, int, int], ...]

_TEST_DIRS = {"test", "tests", "__tests__", "__mocks__", "spec", "e2e"}
_TEST_FILE = re.compile(
    r"(\.(test|spec|e2e)\.[cm]?[jt]sx?$)|(^test_.*\.py$)|(_test\.py$)|(^conftest\.py$)"
)


def is_test_path(rel_path: str) -> bool:
    parts = rel_path.replace("\\", "/").split("/")
    if any(p in _TEST_DIRS for p in parts[:-1]):
        return True
    return bool(_TEST_FILE.search(parts[-1]))


def _gitignore_spec(root: Path):
    """PathSpec for .gitignore files from the repo root down, pruning ignored dirs."""
    from pathspec import PathSpec

    from app.services.analysis import _translate_gitignore_pattern, find_repo_root

    repo_root = find_repo_root(root)
    patterns: List[str] = []
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = [d for d in dirnames if d not in IGNORE_DIRS and not d.startswith(".")]
        if ".gitignore" not in filenames:
            continue
        base = Path(dirpath)
        base_rel = "" if base == repo_root else base.relative_to(repo_root).as_posix()
        try:
            lines = (base / ".gitignore").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for raw in lines:
            t = _translate_gitignore_pattern(raw, base_rel)
            if t is not None:
                patterns.append(t)
    return repo_root, (PathSpec.from_lines("gitwildmatch", patterns) if patterns else None)


def walk_source_files(root: Path, extensions: Set[str]) -> List[Path]:
    """Eligible Imports/Symbols source files, with the tree's Git visibility."""
    from app.services.analysis import git_inventory_files

    root = root.resolve()
    inventory = git_inventory_files(root)
    if inventory is not None:
        out: list[Path] = []
        for name in inventory:
            path = Path(name)
            if any(part.startswith(".") for part in path.relative_to(root).parts[:-1]):
                continue
            source = _eligible_source(root, path, extensions)
            if source is not None:
                out.append(source)
        return sorted(set(out))
    return _walk_source_files(root, extensions)


def _eligible_source(root: Path, path: Path, extensions: Set[str]) -> Path | None:
    if path.name.endswith(".d.ts") or path.suffix not in extensions:
        return None
    try:
        source = path.resolve()
        return source if source.is_relative_to(root) and source.stat().st_size <= MAX_SOURCE_BYTES else None
    except OSError:
        return None


def _walk_source_files(root: Path, extensions: Set[str]) -> List[Path]:
    """Keep the existing pathspec discovery for folders without a Git listing."""
    repo_root, spec = _gitignore_spec(root)

    def ignored(p: Path, is_dir: bool) -> bool:
        if spec is None:
            return False
        try:
            rel = p.relative_to(repo_root).as_posix()
        except ValueError:
            return False
        return spec.match_file(rel + "/" if is_dir else rel)

    out: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in IGNORE_DIRS and not d.startswith(".") and not ignored(base / d, True)
        )
        for name in sorted(filenames):
            p = base / name
            if ignored(p, False):
                continue
            source = _eligible_source(root, p, extensions)
            if source is not None:
                out.append(source)
    return list(dict.fromkeys(out))


def source_signature(files: List[Path]) -> SourceSignature:
    """Exact source identities and file stats, independent of inventory order."""
    stamps = []
    for path in sorted(files):
        try:
            st = path.stat()
            stamps.append((path, st.st_mtime_ns, st.st_size))
        except OSError:
            stamps.append((path, -1, -1))
    return tuple(stamps)


@dataclass
class SymbolDef:
    """A top-level declaration in a file."""

    name: str
    kind: str
    line: int
    exported: bool = False


@dataclass
class DepEdge:
    """importer → imported at file granularity (optionally refined to symbols)."""

    source: Path
    # A file path inside the root, or an external package name.
    target: Path | str
    symbols: List[str] = field(default_factory=list)
    type_only: bool = False
    via_barrel: bool = False
    # The modules the imports name when they pass through them to `target` (barrels, `__init__`).
    through: List[Path] = field(default_factory=list)
    # Symbol-level refinement: (using symbol in source or None, symbol in target or None).
    source_symbol: Optional[str] = None
    target_symbol: Optional[str] = None
    # Where the import is written: its first line in `source` and the specifier as written (`react`, `./a`).
    line: int = 0
    spec: str = ""
    # Loaded when a function runs, not when the file loads: an `import()`, `require` or Python import inside a function.
    lazy: bool = False


def unique(items: Iterable[str]) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for i in items:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


@dataclass
class ImportBinding:
    """A local name bound by an import statement."""

    target_file: Path
    # Declared name in the target file the binding refers to (None = module itself).
    target_symbol: Optional[str]
    display: str
    type_only: bool = False
    via_barrel: bool = False
    # The module the import names, when the binding passes through it to `target_file`.
    through: Optional[Path] = None
    # Namespace / module binding: `ns.attr` picks a symbol in target_file.
    namespace: bool = False
    line: int = 0
    spec: str = ""


def emit_symbol_edges(
    source: Path,
    bindings: dict,
    usages: dict,
    declared: dict,
) -> List[DepEdge]:
    """
    Turn import bindings plus per-declaration usages into the finest edges.

    `usages` maps a top-level declaration name in `source` (None = module level)
    to (local, attr) pairs it references. `declared` maps a file to the set of
    names it declares. Bindings that are never referenced still produce a
    file-level edge so no import disappears.
    """
    out: Dict[tuple, DepEdge] = {}
    used: Set[str] = set()

    def add(user: Optional[str], b: ImportBinding, target_symbol: Optional[str], name: str) -> None:
        if target_symbol is not None and target_symbol not in declared.get(b.target_file, set()):
            target_symbol = None
        key = (user, b.target_file, target_symbol)
        e = out.get(key)
        if e is None:
            out[key] = DepEdge(
                source=source,
                target=b.target_file,
                symbols=[name],
                type_only=b.type_only,
                via_barrel=b.via_barrel,
                through=[b.through] if b.through else [],
                source_symbol=user,
                target_symbol=target_symbol,
                line=b.line,
                spec=b.spec,
            )
        else:
            if name not in e.symbols:
                e.symbols.append(name)
            # The line of the first value import, so a value edge names an import that loads the module.
            if b.line and ((e.type_only and not b.type_only) or (e.type_only == b.type_only and b.line < e.line)):
                e.line, e.spec = b.line, b.spec
            e.type_only = e.type_only and b.type_only
            e.via_barrel = e.via_barrel or b.via_barrel
            if b.through and b.through not in e.through:
                e.through.append(b.through)

    for user, refs in usages.items():
        for local, attr in refs:
            b = bindings.get(local)
            if b is None or b.target_file == source:
                continue
            used.add(local)
            if b.namespace:
                add(user, b, attr, attr or b.display)
            else:
                add(user, b, b.target_symbol, b.display)
    for local, b in bindings.items():
        if local not in used and b.target_file != source:
            add(None, b, b.target_symbol, b.display)
    return list(out.values())
