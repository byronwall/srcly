"""
Tests through callers: when no test imports the file, or the tests that do never call the function,
``srcly mutate`` tries the tests of the function's callers (the references ``srcly refs`` lists), one
hop up and then two.

Each hop yields only its own new tests. A hop whose tests let the control survive never calls the
function, so those tests could kill no mutant: the next hop does not carry them.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

HOPS = 2


@dataclass
class Hop:
    n: int
    callers: list[tuple[str, int, str]] = field(default_factory=list)  # (Git-root-relative file, line, name)
    tests: list[str] = field(default_factory=list)  # Git-root-relative, under the run folder


def _index(root: Path):
    from app.services.dataflow.engine import EngineRegistry
    from app.services.symbols.index import build_symbol_index

    registry = EngineRegistry()
    try:
        return build_symbol_index(root, use_cache=False, binder="checker", registry=registry)
    finally:
        registry.close_all()


def hops(top: Path, run_dir: Path, path: Path, symbol: str, lines: tuple[int, int], seen_tests: set[str]) -> Iterator[Hop]:
    """
    The callers of ``symbol`` (the function on ``lines`` of ``path``) one hop up, then two, each with the
    test files that import a caller's file. The symbol index is built over ``run_dir`` only: a test in
    another package needs that package's runner. ``seen_tests`` (Git-root-relative) are never yielded again.
    """
    from app.services import affected

    idx = _index(run_dir)
    rel = path.relative_to(run_dir).as_posix()
    name = symbol.partition("@")[0].split(".")[-1]
    spans = [s for s in idx.symbols.values()
             if s.file == rel and s.name == name and s.kind != "module" and s.line <= lines[0] <= s.end_line]
    if not spans:
        return
    front = [max(spans, key=lambda s: s.line).id]
    done = set(front)
    prefix = run_dir.relative_to(top).as_posix()
    for n in range(1, HOPS + 1):
        hop, files, nxt = Hop(n), set(), []
        for sid in front:
            for i in idx.inc.get(sid, []):
                ref = idx.references[i]
                src = idx.symbols.get(ref.source)
                file = src.file if src else ref.source.partition("#")[0]
                if affected._is_test(file, run_dir):
                    continue
                files.add(file)
                if src is not None and src.kind != "module" and ref.source not in done:
                    done.add(ref.source)
                    nxt.append(ref.source)
                    hop.callers.append((file if prefix == "." else f"{prefix}/{file}", src.line, ref.source.partition("#")[2]))
        under = [f if prefix == "." else f"{prefix}/{f}" for f in sorted(files)]
        found = affected.importers(top, under) if under else {}
        hop.tests = sorted(t for t in found if t not in seen_tests and (prefix == "." or t.startswith(prefix + "/")))
        seen_tests.update(hop.tests)
        yield hop
        if not nxt:
            return
        front = nxt


def in_folder(tests: list[str], top: Path, folder: Path) -> tuple[list[str], list[str]]:
    """Git-root-relative tests split into those under ``folder`` and the rest."""
    inside, outside = [], []
    for t in tests:
        (inside if (top / t).resolve().is_relative_to(folder) else outside).append(t)
    return inside, outside


def rel_to(tests: list[str], top: Path, folder: Path) -> list[str]:
    return [os.path.relpath(top / t, folder) for t in tests]
