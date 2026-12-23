"""
``srcly.toml`` at the Git root: the one reader for every table in it.

    [reachability]
    entries = ["app/scripts/**/*.ts"]   # extra production entry points

    [classes]
    config = ["tools/**", "infra/*.ts"] # a glob here wins over the built-in file class rules
    fixture = ["demo/**"]

    [layers]
    client = ["client/**"]              # which layer a file belongs to, for the Capabilities view
    server = ["server/**"]

    [flows]                             # named groups of entry functions, for the Flows view
    "Jobs" = ["app/jobs/*.ts#run*"]     # globs over symbol ids: the entries themselves
    "MCP tools" = { called_by = ["app/mcp/*.ts#register*Tools"] }  # what the matched symbols call

    [boundaries]                        # promises about imports, checked by the `boundary` finding
    "analysis runs without React" = { from = ["src/analysis.ts"], reach = ["react", "react-dom", "@radix-ui/*"] }
    "core never imports UI" = { from = ["src/lib/**"], import = ["src/components/**"] }
    "transforms never import UI" = { from = ["layer:transforms"], import = ["layer:ui"], except = ["src/ui/format.ts"] }

    [ui]                                # rules about looks (``findings/ui.py``); none runs unless named here
    rules = ["weight-on-select", "all-caps-label", "left-accent"]

A ``reach`` rule: nothing a ``from`` file reaches over value imports may be one of the targets (a package
name or a glob of files). An ``import`` rule: a ``from`` file must not import a target directly.
``layer:<name>`` in ``from``, ``reach``, ``import`` or ``except`` stands for the files ``[layers]`` puts in
that layer. ``except`` lists files (or packages) the rule leaves out: not a from file, and not a target.
``stakes`` ranks the rule's findings: ``"style"`` by default (a misplaced module neither throws nor
does the wrong thing), ``"bug"`` when a break does (React in a headless bundle).

Globs are relative to the file (the Git root) and use ``pathlib`` rules: ``*`` stays inside one
folder, ``**`` spans folders. Callers pass paths relative to the folder they scan; ``Config.rel``
turns those into Git-root paths, so a scan of a subfolder matches the same globs.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Tuple

FILE_NAME = "srcly.toml"


@dataclass(frozen=True)
class Boundary:
    name: str
    sources: Tuple[str, ...]  # `from` globs
    kind: str  # "reach" | "import"
    targets: Tuple[str, ...]  # package names, file globs or `layer:<name>`
    exceptions: Tuple[str, ...] = ()  # `except`: files or packages the rule leaves out
    stakes: str = "style"  # `stakes`: "bug" when a break throws or does the wrong thing at run time


@dataclass(frozen=True)
class Config:
    repo: Path
    prefix: str  # the scanned folder relative to ``repo`` ("" at the Git root)
    entries: Tuple[str, ...] = ()
    classes: Tuple[Tuple[str, str], ...] = ()  # (class, glob) in file order
    layers: Tuple[Tuple[str, Tuple[str, ...]], ...] = ()  # (layer, globs) in file order
    flows: Tuple[Tuple[str, object], ...] = ()  # (group, globs or {"called_by": globs}) in file order
    boundaries: Tuple[Boundary, ...] = ()
    ui: Tuple[str, ...] = ()  # `[ui] rules`: the UI rules to run
    errors: Tuple[str, ...] = field(default=())

    def rel(self, path: str) -> str:
        """A scan-relative path as a Git-root-relative one."""
        p = path.split("::", 1)[0].replace("\\", "/").removeprefix("./")
        return f"{self.prefix}/{p}" if self.prefix else p

    def class_override(self, path: str) -> Optional[Tuple[str, str]]:
        """``(class, reason)`` from the first ``[classes]`` glob that matches, or None."""
        if not self.classes:
            return None
        p = PurePosixPath(self.rel(path))
        for cls, glob in self.classes:
            if p.full_match(glob):
                return cls, f'srcly.toml [classes] {cls} = "{glob}"'
        return None

    def layer(self, path: str) -> Optional[str]:
        """The first ``[layers]`` entry with a glob that matches, or None."""
        return self.repo_layer(self.rel(path))

    def repo_layer(self, rel: str) -> Optional[str]:
        """``layer`` for a Git-root-relative path."""
        p = PurePosixPath(rel)
        for name, globs in self.layers:
            if any(p.full_match(g) for g in globs):
                return name
        return None


def _globs(value: object) -> Tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(str(g) for g in value if isinstance(g, str) and g)
    return ()


@lru_cache(maxsize=32)
def _parse(path: Path, stamp: Tuple[int, int]) -> Tuple[dict, Tuple[str, ...]]:
    del stamp  # part of the cache key only: an edited file is read again
    try:
        return tomllib.loads(path.read_text(encoding="utf-8")), ()
    except OSError:
        return {}, ()
    except UnicodeDecodeError:
        return {}, (f"{FILE_NAME} must be UTF-8",)
    except tomllib.TOMLDecodeError as exc:
        return {}, (f"{FILE_NAME} is not valid TOML: {exc}",)


_found: Dict[Path, Tuple[Path, str]] = {}


def _locate(root: Path) -> Tuple[Path, str]:
    """``(Git root, root relative to it)``. ``classify`` calls this once per file, so a root that is
    itself a Git root is remembered while its ``.git`` is there: no repository created later can sit
    between it and itself. Any other root is looked up each time."""
    from app.services.analysis import find_repo_root

    real = root.resolve()  # the key: a symlinked root can be pointed at another worktree
    if (hit := _found.get(real)) and (hit[0] / ".git").exists():
        return hit
    repo = find_repo_root(real)
    try:
        prefix = real.relative_to(repo).as_posix()
    except ValueError:
        prefix = ""
    out = repo, "" if prefix == "." else prefix
    if out[1] == "" and real == repo and (repo / ".git").exists():
        _found[real] = out
    return out


def fingerprint(root: Path) -> Optional[Tuple[int, int]]:
    """``(mtime_ns, size)`` of the file, or None without one: part of every cache key whose result reads it."""
    repo, _ = _locate(root)
    try:
        st = (repo / FILE_NAME).stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _table(data: dict, name: str, errs: List[str]) -> dict:
    value = data.get(name)
    if value is None:
        return {}
    if not isinstance(value, dict):
        errs.append(f"{FILE_NAME} {name} must be a table ([{name}]), not a {type(value).__name__}")
        return {}
    return value


def load(root: Path) -> Config:
    """The config for a scan of ``root`` (any folder inside a Git repository)."""
    from app.services.file_classes import CLASSES

    repo, prefix = _locate(root)
    path = repo / FILE_NAME
    try:
        st = path.stat()
    except OSError:
        return Config(repo=repo, prefix=prefix)
    data, errors = _parse(path, (st.st_mtime_ns, st.st_size))
    errs = list(errors)
    classes: List[Tuple[str, str]] = []
    for cls, value in _table(data, "classes", errs).items():
        if cls not in CLASSES:
            errs.append(f"{FILE_NAME} [classes] {cls} is not a class; use one of {', '.join(CLASSES)}")
            continue
        classes.extend((cls, g) for g in _globs(value))
    layers: Dict[str, Tuple[str, ...]] = {}
    for name, value in _table(data, "layers", errs).items():
        if globs := _globs(value):
            layers[str(name)] = globs
    flows: List[Tuple[str, object]] = []
    for name, value in _table(data, "flows", errs).items():
        if isinstance(value, dict):
            unknown = sorted(set(value) - {"called_by"})
            if unknown or not _globs(value.get("called_by")):
                errs.append(f'{FILE_NAME} [flows] "{name}" must be a list of globs or {{ called_by = [globs] }}')
                continue
            flows.append((str(name), {"called_by": list(_globs(value["called_by"]))}))
        elif globs := _globs(value):
            flows.append((str(name), list(globs)))
        else:
            errs.append(f'{FILE_NAME} [flows] "{name}" must be a list of globs or {{ called_by = [globs] }}')
    boundaries: List[Boundary] = []
    for name, value in _table(data, "boundaries", errs).items():
        kinds = [k for k in ("reach", "import") if isinstance(value, dict) and k in value]
        if not isinstance(value, dict) or set(value) - {"from", "reach", "import", "except", "stakes"} or len(kinds) != 1:
            errs.append(
                f'{FILE_NAME} [boundaries] "{name}" must be {{ from = [globs], reach = [targets] }} or {{ from = [globs], import = [globs] }}'
                ', with an optional except = [globs] and stakes = "bug" | "style"'
            )
            continue
        sources, targets, exceptions = _globs(value.get("from")), _globs(value[kinds[0]]), _globs(value.get("except"))
        if not sources or not targets:
            errs.append(f'{FILE_NAME} [boundaries] "{name}" needs at least one glob in from and one target in {kinds[0]}')
            continue
        missing = [g for g in (*sources, *targets, *exceptions) if g.startswith("layer:") and g[6:] not in layers]
        if missing:
            errs.append(f'{FILE_NAME} [boundaries] "{name}" names {", ".join(missing)}, but [layers] has no such layer')
            continue
        stakes = value.get("stakes", "style")
        if stakes not in ("bug", "style"):
            errs.append(f'{FILE_NAME} [boundaries] "{name}" stakes must be "bug" or "style", not {stakes!r}')
            continue
        boundaries.append(Boundary(str(name), sources, kinds[0], targets, exceptions, stakes))
    ui: Tuple[str, ...] = ()
    if "ui" in data:
        from app.services.findings.ui import RULES

        table = _table(data, "ui", errs)
        named = _globs(table.get("rules"))
        if isinstance(data["ui"], dict) and (not named or set(table) - {"rules"}):
            errs.append(f"{FILE_NAME} [ui] must be rules = [names], from {', '.join(RULES)}")
        errs.extend(f"{FILE_NAME} [ui] {r} is not a UI rule; use one of {', '.join(RULES)}" for r in named if r not in RULES)
        ui = tuple(r for r in RULES if r in named)
    return Config(
        repo=repo,
        prefix=prefix,
        entries=_globs(_table(data, "reachability", errs).get("entries")),
        classes=tuple(classes),
        layers=tuple(layers.items()),
        flows=tuple(flows),
        boundaries=tuple(boundaries),
        ui=ui,
        errors=tuple(errs),
    )
