"""The package model: each package in a repo, and what commands need to know about it.

``find_packages(path)`` lists every package of the repository that holds
``path``: each ``package.json`` (a workspace member, the workspace root, or a
standalone app) and each ``pyproject.toml``. For each one it reads:

- ``entries``: ``exports``, ``main``, ``module``, ``types`` and ``bin`` of a
  ``package.json`` (``[project.scripts]`` of a ``pyproject.toml``), each mapped
  from its built file back to the source file where the package's own build
  config says how: a ``tsup`` config (with a JSON file its ``entry`` spreads,
  such as ``entries.json``), or a ``tsconfig`` ``outDir``/``rootDir``. A target
  that is a source file maps to itself. An entry that no config maps keeps
  ``source=None`` and says why; nothing is guessed.
- ``name``, the test runner and its config, the check scripts, the TypeScript
  it resolves and the checker its scripts call (``tsgo`` or ``tsc``), and
  whether its dependencies are installed.

Plain data, cached per repository while no manifest or ``node_modules``
folder changes. Paths are POSIX and relative to the repository root.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

MANIFESTS = ("package.json", "pyproject.toml")
CHECK_SCRIPTS = ("check-types", "typecheck", "type-check", "lint", "build", "check")
# The condition picked first when an export lists several (a source condition wins: it names the file itself).
CONDITIONS = ("source", "import", "module", "default", "require", "node", "browser", "development", "production", "types")
SOURCE_EXTS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
# A built file's extension → the source extensions that compile to it, longest first so `.d.ts` wins over `.ts`.
_OUTPUT_EXTS = (
    (".d.mts", (".mts",)),
    (".d.cts", (".cts",)),
    (".d.ts", (".ts", ".tsx")),
    (".mjs", (".mts", ".mjs", ".ts", ".tsx")),
    (".cjs", (".cts", ".cjs", ".ts", ".tsx")),
    (".js", (".ts", ".tsx", ".js", ".jsx")),
)
_OUTPUT_DIRS = frozenset({"dist", "build", "out"})
_WALK_SKIP = frozenset({"node_modules", "dist", "build", "out", "coverage", "vendor", "site-packages", "__pycache__"})
_TSUP_CONFIGS = ("tsup.config.ts", "tsup.config.mts", "tsup.config.cts", "tsup.config.js", "tsup.config.mjs", "tsup.config.cjs")


@dataclass(frozen=True)
class Entry:
    """One way into a package: an ``exports`` subpath, ``main``/``module``/``types``, or ``bin:<name>``."""

    key: str
    target: str
    """The built file it names, as written (``./dist/core.js``); the condition picked when there are several."""
    source: Optional[str] = None
    """The source file, relative to the repository root; None when no config maps it."""
    via: str = ""
    """How ``source`` was found (``tsup.config.ts + entries.json``, ``tsconfig.json outDir``, ``source file``)."""
    reason: str = ""
    """Why ``source`` is None."""


@dataclass(frozen=True)
class Package:
    path: str
    """The package folder, relative to the repository root (``.`` for the root)."""
    kind: str
    """``node`` or ``python``."""
    name: Optional[str]
    private: bool
    workspace: Optional[str]
    """The workspace root it is installed from (itself for a workspace root), or None when it stands alone."""
    entries: tuple[Entry, ...] = ()
    test_runner: Optional[str] = None
    """``vitest``, ``jest``, ``node:test``, ``mocha``, ``playwright`` or ``pytest``."""
    test_config: Optional[str] = None
    checks: dict[str, str] = field(default_factory=dict)
    """Check scripts by name (``check-types``, ``typecheck``, ``lint``, ``build``, ``check``)."""
    typescript: Optional[str] = None
    """The ``typescript`` version this package resolves, from its own install."""
    typescript_range: Optional[str] = None
    """The ``typescript`` version range it (or its workspace root) declares."""
    type_checker: Optional[str] = None
    """What its scripts type-check with: ``tsgo``, ``tsc`` or ``vue-tsc``; None when no script does."""
    installed: str = "yes"
    """``yes``, ``partly``, ``no``, ``no dependencies``, or ``unknown`` (see ``problem``)."""
    formatter: Optional[dict] = None
    """
    The JS/TS formatter this package is checked with, from static evidence only: ``{status, evidence}``. Status
    ``found``, ``none`` or ``incomplete`` (a config that does not parse, or a CI job in a reusable workflow);
    each evidence item is ``{kind: config|script|ci, path, detail, scope}``. None for a Python package.
    """
    missing: tuple[str, ...] = ()
    """Declared dependencies that resolve nowhere (not from its folder up to the repository root)."""
    problem: str = ""
    """Why the model could not read this package (a malformed manifest); its other fields are then empty."""

    @property
    def is_installed(self) -> bool:
        """Whether its dependencies are there to check it with: not ``no`` (``unknown`` counts as installed)."""
        return self.installed != "no"

    @property
    def entry_files(self) -> list[str]:
        """The mapped source file of every entry, once each: the files the export rules read public names from."""
        return list(dict.fromkeys(e.source for e in self.entries if e.source))

    @property
    def unmapped(self) -> list[Entry]:
        return [e for e in self.entries if e.source is None]

    def knows_newer_options(self) -> bool:
        """
        Its config may use options the resolved TypeScript does not know: it
        checks with ``tsgo``, or declares a newer TypeScript than it resolves.
        """
        if self.type_checker == "tsgo":
            return True
        low, have = _version(self.typescript_range or ""), _version(self.typescript or "")
        return bool(low and have and low > have)

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["entries"] = [asdict(e) for e in self.entries]
        out["missing"] = list(self.missing)
        return out


def _dict(value: Any) -> dict:
    """``value`` when it is a JSON object, else empty: a manifest field of another type reads as absent."""
    return value if isinstance(value, dict) else {}


def _version(text: str) -> tuple[int, ...]:
    """The first ``major.minor.patch`` in a version or range (``~5.4.5`` → (5, 4, 5)); empty when none."""
    match = re.search(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", text)
    return tuple(int(p or 0) for p in match.groups()) if match else ()


# -- discovery ---------------------------------------------------------------


def _manifests(repo: Path) -> list[str]:
    """Every manifest under ``repo`` that git does not ignore (all of them, by a walk, outside git)."""
    if (repo / ".git").exists():
        try:
            out = subprocess.run(
                ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *(f"*{m}" for m in MANIFESTS)],
                cwd=repo, capture_output=True, timeout=30, check=True,
            ).stdout.decode("utf-8", "replace")
            files = {f for f in out.split("\0") if f and Path(f).name in MANIFESTS}
            return sorted(f for f in files if not set(Path(f).parts[:-1]) & _WALK_SKIP and (repo / f).is_file())
        except (OSError, subprocess.SubprocessError):
            pass
    found = []
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = sorted(d for d in dirnames if d not in _WALK_SKIP and not d.startswith("."))
        rel = Path(dirpath).relative_to(repo)
        found += [(rel / name).as_posix() for name in filenames if name in MANIFESTS]
    return sorted(found)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _glob_regex(pattern: str) -> re.Pattern:
    pattern = pattern.strip().strip("/").removeprefix("./")
    out = ""
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out)


def _pnpm_globs(path: Path) -> Optional[list[str]]:
    """``packages:`` of a ``pnpm-workspace.yaml`` (an empty list when it has none); None when there is no file."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    globs: list[str] = []
    inside = False
    for line in text.splitlines():
        if re.match(r"^packages\s*:", line):
            inside = True
            inline = line.split(":", 1)[1].strip()
            if inline.startswith("["):
                globs += [g.strip().strip("'\"") for g in inline.strip("[]").split(",") if g.strip()]
                inside = False
            continue
        if inside:
            item = re.match(r"^\s+-\s*(.+?)\s*(#.*)?$", line)
            if item:
                globs.append(item.group(1).strip("'\""))
            elif line.strip() and not line.startswith((" ", "\t", "#")):
                inside = False
    return globs


def _workspace_globs(folder: Path, manifest: dict) -> Optional[list[str]]:
    """The member globs when ``folder`` is a workspace root (pnpm, npm or yarn), else None."""
    pnpm = _pnpm_globs(folder / "pnpm-workspace.yaml")
    if pnpm is not None:
        return pnpm
    ws = manifest.get("workspaces")
    if isinstance(ws, dict):
        ws = ws.get("packages")
    if isinstance(ws, list):
        return [g for g in ws if isinstance(g, str)]
    return None


def _member_of(rel: str, roots: dict[str, list[str]]) -> Optional[str]:
    """The nearest workspace root that lists ``rel`` (a root is a member of itself)."""
    best = None
    for root, globs in roots.items():
        if root == rel:
            return root
        inner = rel if root == "." else (rel[len(root) + 1:] if rel.startswith(root + "/") else None)
        if inner is None:
            continue
        hit = False
        for glob in globs:
            negate = glob.startswith("!")
            if _glob_regex(glob.lstrip("!")).fullmatch(inner):
                hit = not negate
        if hit and (best is None or len(root) > len(best)):
            best = root
    return best


# -- entries -----------------------------------------------------------------


def _leaves(value: Any, out: list[str]) -> None:
    """Every target string in an export value, conditions in ``CONDITIONS`` order, then the rest."""
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, list):
        for item in value:
            _leaves(item, out)
    elif isinstance(value, dict):
        keys = sorted(value, key=lambda k: CONDITIONS.index(k) if k in CONDITIONS else len(CONDITIONS))
        for key in keys:
            _leaves(value[key], out)


def _raw_entries(manifest: dict) -> list[tuple[str, list[str]]]:
    """(key, targets in preference order) for every entry field of a ``package.json``."""
    out: list[tuple[str, list[str]]] = []
    exports = manifest.get("exports")
    if isinstance(exports, (str, list)) or (isinstance(exports, dict) and not any(k.startswith(".") for k in exports)):
        exports = {".": exports}
    if isinstance(exports, dict):
        for key, value in exports.items():
            targets: list[str] = []
            _leaves(value, targets)
            if targets:
                out.append((key, list(dict.fromkeys(targets))))
    for key in ("main", "module", "types", "typings"):
        if isinstance(manifest.get(key), str):
            out.append((key, [manifest[key]]))
    binary = manifest.get("bin")
    if isinstance(binary, str):
        binary = {str(manifest.get("name") or "").split("/")[-1]: binary}
    if isinstance(binary, dict):
        out += [(f"bin:{name}", [target]) for name, target in binary.items() if isinstance(target, str)]
    return out


_JS_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*.*?\*/', re.S)


def _strip_comments(text: str) -> str:
    return _JS_TOKEN.sub(lambda m: "" if m.group(0)[:2] in ("//", "/*") else m.group(0), text)


def _match_close(text: str, start: int) -> int:
    """The index after the bracket that closes ``text[start]`` (skipping strings); -1 when unclosed."""
    pairs = {"{": "}", "[": "]", "(": ")"}
    stack = []
    i = start
    while i < len(text):
        ch = text[i]
        if ch in "\"'`":
            m = _JS_TOKEN.match(text, i)
            i = m.end() if m else i + 1
            continue
        if ch in pairs:
            stack.append(pairs[ch])
        elif stack and ch == stack[-1]:
            stack.pop()
            if not stack:
                return i + 1
        i += 1
    return -1


def _split_top(body: str) -> list[str]:
    """Split the inside of an object or array literal at its top-level commas."""
    parts, depth, cur, i = [], 0, "", 0
    while i < len(body):
        ch = body[i]
        if ch in "\"'`":
            m = _JS_TOKEN.match(body, i)
            end = m.end() if m else i + 1
            cur += body[i:end]
            i = end
            continue
        if ch in "{[(":
            depth += 1
        elif ch in "}])":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
        i += 1
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _string(text: str) -> Optional[str]:
    m = re.fullmatch(r"\s*([\"'])(.*)\1\s*", text, re.S)
    return m.group(2) if m and "${" not in m.group(2) else None


def _json_imports(text: str, folder: Path) -> dict[str, tuple[Any, str]]:
    """Identifiers a config imports from a JSON file: name → (value, file name)."""
    out: dict[str, tuple[Any, str]] = {}
    for m in re.finditer(r"import\s+(\{[^}]*\}|[\w$]+)\s+from\s+[\"']([^\"']+\.json)[\"']", text):
        names, spec = m.group(1), m.group(2)
        data = _read_json_any(folder / spec)
        if data is None:
            continue
        if names.startswith("{"):
            for part in names.strip("{}").split(","):
                bits = part.strip().split(" as ")
                if bits[0].strip() and isinstance(data, dict) and bits[0].strip() in data:
                    out[bits[-1].strip()] = (data[bits[0].strip()], Path(spec).name)
        else:
            out[names] = (data, Path(spec).name)
    return out


def _read_json_any(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


@dataclass
class _Build:
    """One tsup build block: output name → source (relative to the package), and where it writes."""

    out_dir: str
    names: dict[str, str]
    dts: bool
    via: str
    unknown: list[str]
    """Entry parts the parser could not read (a computed name or value)."""


def _array_names(files: list[str]) -> dict[str, str]:
    """tsup names array entries by their path from the entries' common folder, without the extension."""
    if not files:
        return {}
    dirs = [Path(f).parent.parts for f in files]
    common: list[str] = []
    for parts in zip(*dirs):
        if len(set(parts)) != 1:
            break
        common.append(parts[0])
    base = len(common)
    return {Path(*Path(f).parts[base:]).with_suffix("").as_posix(): f for f in files}


def _entry_value(text: str, imports: dict[str, tuple[Any, str]]) -> tuple[dict[str, str], list[str], list[str]]:
    """An ``entry`` literal → (name → file, JSON files it read, parts it could not read)."""
    names: dict[str, str] = {}
    used: list[str] = []
    unknown: list[str] = []
    text = text.strip()
    if text.startswith("["):
        files = []
        for item in _split_top(text[1:-1]):
            value = _string(item)
            if value is None:
                unknown.append(item)
            else:
                files.append(value.removeprefix("./"))
        return _array_names(files), used, unknown
    if not text.startswith("{"):
        if text in imports and isinstance(imports[text][0], dict):
            data, file = imports[text]
            used.append(file)
            return {k: v.removeprefix("./") for k, v in data.items() if isinstance(v, str)}, used, unknown
        return names, used, [text]
    for item in _split_top(text[1:-1]):
        if item.startswith("..."):
            ident = item[3:].strip()
            data, file = imports.get(ident, (None, ""))
            if isinstance(data, dict):
                used.append(file)
                names.update({k: v.removeprefix("./") for k, v in data.items() if isinstance(v, str)})
            else:
                unknown.append(item)
            continue
        m = re.match(r"^(?:([\w$]+)|([\"'])(.*?)\2)\s*:\s*(.+)$", item, re.S)
        value = _string(m.group(4)) if m else None
        if not m or value is None:
            unknown.append(item)
            continue
        names[m.group(1) or m.group(3)] = value.removeprefix("./")
    return names, used, unknown


# tsup flags whose next word is their value, not an entry file.
_TSUP_VALUE_FLAGS = frozenset({
    "--format", "--target", "--platform", "--tsconfig", "--external", "--noExternal", "--no-external", "--loader",
    "--inject", "--config", "-c", "--onSuccess", "--on-success", "--global-name", "--metafile", "--public-dir",
    "--publicDir", "--ignore-watch", "--killSignal", "--name", "--env", "--define", "--banner", "--footer",
})


@dataclass
class _Command:
    """One ``tsup`` command in a package script: its own entries (none: it builds what the config says)."""

    names: dict[str, str]
    out_dir: Optional[str]
    dts: bool


def _tsup_commands(folder: Path, manifest: dict) -> list[_Command]:
    """
    Each ``tsup`` command in the package's scripts: ``tsup src/index.ts src/cli.ts --dts``, ``tsup --entry.node
    src/node.ts -d out``. A positional entry is a source file or a glob of them; tsup names it by its path from
    the entries' common folder, as for an ``entry`` array.
    """
    out = []
    for cmd in _dict(manifest.get("scripts")).values():
        if not isinstance(cmd, str):
            continue
        for part in re.split(r"&&|\|\||[;|]", cmd):
            words = part.split()
            at = next((i for i, w in enumerate(words) if w == "tsup" or w.endswith("/tsup")), None)
            if at is None:
                continue
            names: dict[str, str] = {}
            files: list[str] = []
            out_dir, dts = None, False
            rest = words[at + 1:]
            i = 0
            while i < len(rest):
                word = rest[i]
                flag, eq, value = word.partition("=")
                takes = not eq and i + 1 < len(rest)
                if not eq and takes:
                    value = rest[i + 1]
                if flag.startswith("--entry."):
                    names[flag[len("--entry."):]] = value.removeprefix("./")
                elif flag == "--entry":
                    files.append(value.removeprefix("./"))
                elif flag in ("-d", "--out-dir", "--outDir"):
                    out_dir = value.removeprefix("./").rstrip("/")
                elif re.fullmatch(r"--(?:experimental-)?dts(?:-resolve|-only)?", flag):
                    dts = True
                    i += 1
                    continue
                elif flag in _TSUP_VALUE_FLAGS or flag.startswith(("--env.", "--define.")):
                    pass
                else:
                    if not word.startswith("-"):
                        # A source file or a glob of them; anything else (a quoted command's word) is no entry.
                        if "*" in word:
                            files += sorted(f.relative_to(folder).as_posix() for f in folder.glob(word.removeprefix("./")) if f.is_file())
                        elif word.endswith(SOURCE_EXTS) and (folder / word).is_file():
                            files.append(word.removeprefix("./"))
                    i += 1
                    continue
                i += 1 if eq else 2
            out.append(_Command({**_array_names(files), **names}, out_dir, dts))
    return out


def _tsup_builds(folder: Path, manifest: dict) -> list[_Build]:
    """
    The package's tsup builds: each script command that names its entries, then the blocks of its tsup config
    (``tsup.config.*`` or ``package.json`` ``tsup``). A command with no entries builds the config, with the
    command's ``--dts`` and ``--out-dir``.
    """
    commands = _tsup_commands(folder, manifest)
    own = [_Build(c.out_dir or "dist", c.names, c.dts, "package.json scripts tsup", []) for c in commands if c.names]
    builds = _tsup_config_builds(folder, manifest)
    for c in commands:
        if not c.names:
            for b in builds:
                b.dts = b.dts or c.dts
                b.out_dir = c.out_dir or b.out_dir
    return own + builds


def _tsup_config_builds(folder: Path, manifest: dict) -> list[_Build]:
    """The build blocks of the package's tsup config (``tsup.config.*`` or ``package.json`` ``tsup``)."""
    config = next((folder / n for n in _TSUP_CONFIGS if (folder / n).is_file()), None)
    if config is None:
        block = _dict(manifest.get("tsup"))
        if block.get("entry"):
            text = json.dumps(block["entry"])
            names, _, unknown = _entry_value(text, {})
            out_dir = block.get("outDir") if isinstance(block.get("outDir"), str) else "dist"
            return [_Build(out_dir.strip("./") or "dist", names, block.get("dts") not in (False, None), "package.json tsup", unknown)]
        return []
    try:
        text = _strip_comments(config.read_text(encoding="utf-8"))
    except OSError:
        return []
    imports = _json_imports(text, folder)
    builds = []
    for m in re.finditer(r"(?<![\w$.])entry\s*:", text):
        start = m.end()
        while start < len(text) and text[start].isspace():
            start += 1
        if start < len(text) and text[start] in "{[":
            end = _match_close(text, start)
            value = text[start:end] if end > 0 else ""
        else:
            end = re.search(r"[,}\n]", text[start:])
            value = text[start:start + end.start()] if end else ""
            end = start + len(value)
        names, used, unknown = _entry_value(value, imports)
        # The object that holds this `entry`: its options other than the entry itself.
        depth, open_at = 0, -1
        for i in range(m.start() - 1, -1, -1):
            if text[i] == "}":
                depth += 1
            elif text[i] == "{":
                if depth == 0:
                    open_at = i
                    break
                depth -= 1
        close = _match_close(text, open_at) if open_at >= 0 else -1
        block = text[open_at:m.start()] + text[end:close] if close > 0 else ""
        out = re.search(r"(?<![\w$])outDir\s*:\s*([\"'])([^\"']+)\1", block)
        dts = re.search(r"(?<![\w$])dts\s*:\s*(true|false|\{)", block)
        via = " + ".join([config.name, *dict.fromkeys(used)])
        builds.append(_Build((out.group(2) if out else "dist").removeprefix("./").rstrip("/"), names, bool(dts and dts.group(1) != "false"), via, unknown))
    return builds


def _tsconfig_dirs(folder: Path, repo: Path) -> list[tuple[str, str, str, str, Optional[re.Pattern]]]:
    """
    (output folder, rootDir, config name, ``outDir`` or ``declarationDir``, ``exclude`` as a regex of absolute paths) of each tsconfig that writes into the
    package, relative to the package: its own configs, and a config above it up to the repository root whose
    output folder is inside it (``declarationDir: "packages/editor/dist/types"`` at the root, Draftably). A
    ``declarationDir`` holds declarations only. rootDir may be above the package (``../..``).
    """
    out = []
    above = [d for d in folder.parents if d == repo or repo in d.parents]
    for config in [*sorted(folder.glob("tsconfig*.json")), *(c for d in above for c in sorted(d.glob("tsconfig*.json")))]:
        own = config.parent == folder
        home = config.parent
        options: dict[str, Any] = {}
        include: list = []
        exclude: Optional[list] = None
        current, seen = config, set()
        # Options a local base sets count, nearest file first; a package base (`@repo/config`) is not read.
        while current and current not in seen and current.is_file():
            seen.add(current)
            try:
                from app.services.findings.typescript import read_jsonc

                data = read_jsonc(current)
            except (OSError, ValueError):
                break
            for key, value in _dict(data.get("compilerOptions")).items():
                if key in ("outDir", "rootDir", "declarationDir") and key not in options and isinstance(value, str):
                    options[key] = (current.parent / value).resolve()
            if not include and isinstance(data.get("include"), list):
                include = [current.parent / str(i) for i in data["include"]]
            if exclude is None and isinstance(data.get("exclude"), list):
                exclude = [os.path.normpath(current.parent.resolve() / str(e)) for e in data["exclude"]]
            ext = data.get("extends")
            current = (current.parent / ext).resolve() if isinstance(ext, str) and ext.startswith(".") else None
            if current is not None and current.suffix != ".json":
                current = current.with_suffix(".json")
        # Only output inside the package maps its entries; a config above it counts only then.
        dirs = [(k, options[k]) for k in ("outDir", "declarationDir") if k in options and (own or folder in options[k].parents)]
        if not dirs:
            continue
        root_dir = options.get("rootDir")
        if root_dir is None:
            # tsc's default rootDir is the inputs' common folder; read it only when every include is one folder.
            tops = {Path(os.path.relpath(i, home)).parts[0] for i in include if Path(os.path.relpath(i, home)).parts}
            if len(tops) == 1 and (home / next(iter(tops))).is_dir() and not any(c in next(iter(tops)) for c in "*?"):
                root_dir = (home / next(iter(tops))).resolve()
        if root_dir is None:
            continue
        name = config.name if own else config.relative_to(repo).as_posix()
        # A pattern that names a folder excludes all below it.
        skip = re.compile("|".join(f"(?:{_glob_regex(e).pattern}(?:/.*)?)" for e in exclude)) if exclude else None
        for key, path in dirs:
            try:
                out.append((Path(os.path.relpath(path, folder)).as_posix(), Path(os.path.relpath(root_dir, folder)).as_posix(), name, key, skip))
            except ValueError:
                continue
    return out


def _strip_output_ext(rel: str) -> tuple[str, tuple[str, ...]]:
    for ext, sources in _OUTPUT_EXTS:
        if rel.endswith(ext):
            return rel[: -len(ext)], sources
    return rel, ()


def _under(rel: str, folder: str) -> Optional[str]:
    """``rel`` below ``folder`` (both relative to the package), or None."""
    if folder in ("", "."):
        return rel
    return rel[len(folder) + 1:] if rel.startswith(folder + "/") else None


def _expand(pattern: str, names: Iterable[str]) -> list[tuple[str, str]]:
    """(name, what ``*`` matched) for each name the one-star ``pattern`` matches."""
    head, _, tail = pattern.partition("*")
    rx = re.compile(re.escape(head) + "(.+)" + re.escape(tail))
    return [(n, m.group(1)) for n in sorted(names) if (m := rx.fullmatch(n))]


class _Mapper:
    def __init__(self, repo: Path, folder: Path, manifest: dict) -> None:
        self.repo = repo
        self.folder = folder
        self.builds = _tsup_builds(folder, manifest)
        self.tsconfigs = _tsconfig_dirs(folder, repo)
        if isinstance(tshy := manifest.get("tshy"), dict):
            # tshy writes each dialect from `src/`, and no tsconfig says so.
            dialects = ["esm", "commonjs", *(d for key in ("esmDialects", "commonjsDialects") for d in tshy.get(key) or [])]
            self.tsconfigs += [(f"dist/{d}", "src", "package.json", "tshy", None) for d in dialects]
        self.out_dirs = [b.out_dir for b in self.builds] + [t[0] for t in self.tsconfigs]

    def rel(self, file: str) -> str:
        return ((self.folder / file).resolve().relative_to(self.repo.resolve())).as_posix() if (self.folder / file).exists() else (Path(os.path.relpath(self.folder, self.repo)) / file).as_posix()

    def is_source(self, rel: str) -> bool:
        """
        A target that names itself as source: a script or declaration file
        that is not build output (under ``dist``/``build``/``out``, or git-ignored).
        """
        if not rel.endswith(SOURCE_EXTS + (".d.ts",)) or set(Path(rel).parts[:-1]) & _OUTPUT_DIRS:
            return False
        try:
            ignored = subprocess.run(
                ["git", "check-ignore", "-q", "--", str(self.folder / rel)], cwd=self.folder, capture_output=True, timeout=10
            ).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ignored = False
        return not ignored

    def _tsc_dirs(self, rel: str, dts: bool) -> list[tuple[str, str, str, str, Optional[re.Pattern]]]:
        """
        The tsconfig output folders that may build ``rel``: none inside a tsup outDir, where tsup (or a script
        that overrides ``--outDir``) writes, and a ``declarationDir`` only for a declaration file.
        """
        if any(rel == b.out_dir or _under(rel, b.out_dir) is not None for b in self.builds):
            return []
        return [t for t in self.tsconfigs if dts or t[3] != "declarationDir"]

    def candidates(self, target: str) -> list[tuple[str, str]]:
        """Names a ``*`` target can stand for: (built path relative to the package, what ``*`` matched)."""
        rel = target.removeprefix("./")
        stem, _ = _strip_output_ext(rel)
        ext = rel[len(stem):]
        built: set[str] = set()
        for b in self.builds:
            built |= {f"{b.out_dir}/{name}{ext}" for name in b.names}
        for out_dir, root_dir, _, _, skip in self._tsc_dirs(rel.split("*")[0].rstrip("/"), ext.startswith(".d.")):
            base = self.folder / root_dir
            if base.is_dir():
                for path in base.rglob("*"):
                    if path.suffix in SOURCE_EXTS and not path.name.endswith(".d.ts") and "node_modules" not in path.parts:
                        if skip and skip.fullmatch(path.resolve().as_posix().lstrip("/")):
                            continue
                        built.add(f"{out_dir}/{path.relative_to(base).with_suffix('').as_posix()}{ext}")
        if not any(_under(rel, d) is not None for d in self.out_dirs):
            # A pattern over source files (`./src/*.ts`).
            built |= {p.relative_to(self.folder).as_posix() for p in self.folder.rglob("*") if p.is_file() and "node_modules" not in p.parts}
        return [(f"./{b}", star) for b, star in _expand(rel, built)]

    def map(self, target: str) -> tuple[Optional[str], str, str]:
        """(source relative to the repository, via, reason)."""
        rel = os.path.normpath(target.removeprefix("./")).replace(os.sep, "/")
        if rel.startswith("../"):
            return None, "", f"{target} is outside the package"
        in_out = [d for d in self.out_dirs if _under(rel, d) is not None]
        stem, sources = _strip_output_ext(rel)
        if not in_out and (self.folder / rel).is_file() and self.is_source(rel):
            return self.rel(rel), "source file", ""
        for b in self.builds:
            name = _under(stem, b.out_dir)
            if name is None or not sources:
                continue
            if rel.endswith((".d.ts", ".d.mts", ".d.cts")) and not b.dts:
                continue
            if name in b.names and (self.folder / b.names[name]).is_file():
                return self.rel(b.names[name]), b.via, ""
        for out_dir, root_dir, config, key, _ in self._tsc_dirs(rel, rel.endswith((".d.ts", ".d.mts", ".d.cts"))):
            name = _under(stem, out_dir)
            if name is None:
                continue
            for ext in sources:
                src = f"{root_dir}/{name}{ext}" if root_dir not in ("", ".") else f"{name}{ext}"
                if (self.folder / src).is_file():
                    return self.rel(src), f"{config} {key}", ""
        if not sources:
            return None, "", f"{target} is not a script file"
        if not in_out and not self.builds and not self.tsconfigs:
            why = "no tsup config or tsconfig outDir says how it is built"
        elif rel.endswith((".d.ts", ".d.mts", ".d.cts")) and any(_under(stem, b.out_dir) is not None for b in self.builds):
            why = "tsup does not write declarations here (dts off), and no tsconfig outDir maps it"
        else:
            unknown = [u for b in self.builds for u in b.unknown]
            why = "no build entry writes it" + (f" (unread entry parts: {', '.join(unknown)[:120]})" if unknown else "")
        return None, "", f"{target}: {why}"


def _entries(repo: Path, folder: Path, manifest: dict) -> tuple[Entry, ...]:
    raw = _raw_entries(manifest)
    if not raw:
        return ()
    mapper = _Mapper(repo, folder, manifest)
    out: list[Entry] = []
    for key, targets in raw:
        if any("*" in t for t in targets):
            matches = {}
            for target in [t for t in targets if "*" in t]:
                for built, star in mapper.candidates(target):
                    matches.setdefault(star, []).append(built)
            if not matches:
                out.append(Entry(key, targets[0], None, "", f"{targets[0]}: no built or source file matches the pattern"))
            for star, builts in sorted(matches.items()):
                out.append(_mapped(mapper, key.replace("*", star), builts))
            continue
        out.append(_mapped(mapper, key, targets))
    return tuple(out)


def _mapped(mapper: _Mapper, key: str, targets: list[str]) -> Entry:
    first_reason = ""
    for target in targets:
        source, via, reason = mapper.map(target)
        if source:
            return Entry(key, target, source, via)
        first_reason = first_reason or reason
    return Entry(key, targets[0], None, "", first_reason)


# -- the other columns -------------------------------------------------------


_RUNNERS = (
    ("vitest", r"\bvitest\b"),
    ("jest", r"\bjest\b"),
    ("node:test", r"\bnode\b[^&|;]*--test\b|\btsx\b[^&|;]*--test\b"),
    ("mocha", r"\bmocha\b"),
    ("playwright", r"\bplaywright\s+test\b"),
)
_CONFIGS = {
    "vitest": ("vitest.config", "vitest.workspace", "vite.config"),
    "jest": ("jest.config",),
    "mocha": (".mocharc",),
    "playwright": ("playwright.config",),
}


def _config_file(folder: Path, stems: tuple[str, ...]) -> Optional[Path]:
    for stem in stems:
        for path in sorted(folder.glob(f"{stem}.*")):
            if path.is_file():
                return path
    return None


def _test_runner(folder: Path, manifest: dict) -> tuple[Optional[str], Optional[Path]]:
    scripts = manifest.get("scripts") if isinstance(manifest.get("scripts"), dict) else {}
    # `test` first, then other test scripts (`test:unit`), in the order the package lists them.
    commands = [scripts.get("test", "")] + [v for k, v in scripts.items() if k.startswith("test") and k != "test"]
    for command in commands:
        for runner, pattern in _RUNNERS:
            if isinstance(command, str) and re.search(pattern, command):
                if runner == "jest" and isinstance(manifest.get("jest"), dict):
                    return runner, folder / "package.json"
                return runner, _config_file(folder, _CONFIGS.get(runner, ()))
    for runner in ("vitest", "jest"):
        config = _config_file(folder, _CONFIGS[runner][:2] if runner == "vitest" else _CONFIGS[runner])
        if config:
            return runner, config
    deps = {**_dict(manifest.get("devDependencies")), **_dict(manifest.get("dependencies"))}
    for runner in ("vitest", "jest"):
        if runner in deps:
            return runner, _config_file(folder, _CONFIGS[runner])
    return None, None


def _resolve(chain: list[Path], package: str) -> Optional[Path]:
    """``<dir>/node_modules/<package>`` for the first folder of ``chain`` that has it."""
    for folder in chain:
        candidate = folder / "node_modules" / package
        if candidate.exists():
            return candidate
    return None


def _chain(folder: Path, top: Path) -> list[Path]:
    """``folder`` and its parents up to ``top`` inclusive."""
    out = [folder]
    while out[-1] != top and top in out[-1].parents:
        out.append(out[-1].parent)
    return out


FORMATTER_CONFIGS = (
    ".prettierrc", ".prettierrc.json", ".prettierrc.json5", ".prettierrc.yaml", ".prettierrc.yml", ".prettierrc.toml",
    ".prettierrc.js", ".prettierrc.cjs", ".prettierrc.mjs", ".prettierrc.ts",
    "prettier.config.js", "prettier.config.cjs", "prettier.config.mjs", "prettier.config.ts",
    "biome.json", "biome.jsonc", "dprint.json", ".dprint.json",
)
# A command that formats or checks formatting: prettier, `biome format|check|ci`, `dprint check|fmt`.
_FORMAT_CMD = re.compile(r"(?<![\w-])(prettier|biome\s+(?:format|check|ci)|dprint\s+(?:check|fmt))(?![\w-])((?:\s+[^&|;]+)?)")
# Targets that hold no JS or TS: a check over only these says nothing about the code.
_DOC_TARGET = re.compile(r"(\.(md|mdx|markdown|ya?ml|json|css|scss|html)[\"']?$)|(^[\"']?docs?(/|$))")
FORMATTER_OPTIONS = "Prettier (`.prettierrc.json` and `prettier --check .`), Biome (`biome.json` and `biome check`) or dprint"


def _formats_code(command: str) -> Optional[str]:
    """The formatter a shell command runs over code, or None (none runs, or only over Markdown, docs or data files)."""
    for m in _FORMAT_CMD.finditer(command):
        targets = [a for a in m.group(2).split() if not a.startswith("-")]
        if targets and all(_DOC_TARGET.search(t) for t in targets):
            continue
        return m.group(1).split()[0]
    return None


def _workflow_runs(repo: Path) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Each ``run:`` step of the repository's GitHub workflows as (file, working directory, command), and the reusable jobs (file: job) whose steps it cannot see."""
    import yaml

    runs, hidden = [], []
    for wf in sorted((repo / ".github" / "workflows").glob("*.y*ml")):
        rel = wf.relative_to(repo).as_posix()
        try:
            doc = yaml.safe_load(wf.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            hidden.append(f"{rel} (does not parse)")
            continue
        top_dir = _dict(_dict(_dict(doc).get("defaults")).get("run")).get("working-directory") or "."
        for jid, job in _dict(_dict(doc).get("jobs")).items():
            job = _dict(job)
            if isinstance(job.get("uses"), str):
                hidden.append(f"{rel}: {jid} uses {job['uses']}")
            job_dir = _dict(_dict(job.get("defaults")).get("run")).get("working-directory") or top_dir
            for step in job.get("steps") or []:
                if isinstance(step, dict) and isinstance(step.get("run"), str):
                    runs.append((rel, str(step.get("working-directory") or job_dir), step["run"]))
    return runs, hidden


def _formatter(repo: Path, rel: str, folder: Path, top: Path, manifest: dict, top_manifest: dict, workflows: tuple[list, list]) -> dict:
    """Static evidence that this package's JS/TS is formatted: a config up to its workspace root, a script, or a CI step."""
    evidence, broken = [], []
    for d in _chain(folder, top):
        scope = "package" if d == folder else f"workspace root {d.relative_to(repo).as_posix() or '.'}"
        for name in FORMATTER_CONFIGS:
            path = d / name
            if not path.is_file():
                continue
            prel = path.relative_to(repo).as_posix()
            if name.endswith(".json"):
                try:
                    json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    broken.append(f"{prel} does not parse")
                    continue
            evidence.append({"kind": "config", "path": prel, "detail": name, "scope": scope})
        man = manifest if d == folder else top_manifest if d == top else {}
        if "prettier" in man:
            evidence.append({"kind": "config", "path": (d / "package.json").relative_to(repo).as_posix(), "detail": "prettier key", "scope": scope})
    for d, man in ((folder, manifest), *(((top, top_manifest),) if top != folder else ())):
        for name, cmd in _dict(man.get("scripts")).items():
            if isinstance(cmd, str) and _formats_code(cmd):
                scope = "package" if d == folder else f"workspace root {d.relative_to(repo).as_posix() or '.'}"
                evidence.append({"kind": "script", "path": (d / "package.json").relative_to(repo).as_posix(), "detail": f"{name}: {cmd}", "scope": scope})
    runs, hidden = workflows
    homes = {rel, top.relative_to(repo).as_posix() or "."}
    for wf, wd, cmd in runs:
        wd = wd.strip("./") or "."
        if (wd in homes or (rel != "." and re.search(rf"(?:cd|--dir|-C|--prefix)\s+\.?/?{re.escape(rel)}\b", cmd))) and _formats_code(cmd):
            line = next(ln.strip() for ln in cmd.splitlines() if _formats_code(ln))
            evidence.append({"kind": "ci", "path": wf, "detail": line, "scope": "package" if wd == rel else f"working directory {wd}"})
    status = "found" if evidence else "incomplete" if broken or hidden else "none"
    out: dict = {"status": status, "evidence": evidence}
    if status == "incomplete":
        out["unread"] = broken + [f"{h}: steps not read" for h in hidden]
    return out


def _type_checker(scripts: dict) -> Optional[str]:
    text = " ".join(v for v in scripts.values() if isinstance(v, str))
    for name in ("tsgo", "vue-tsc", "tsc"):
        if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text):
            return name
    return None


def _node_package(repo: Path, rel: str, manifest: dict, workspace: Optional[str], roots_manifest: dict, workflows: tuple[list, list]) -> Package:
    folder = repo / rel if rel != "." else repo
    top = repo / workspace if workspace not in (None, ".") else (repo if workspace == "." else folder)
    # Its own install: the folders from it up to its workspace root (itself when it stands alone).
    own = _chain(folder, top)
    # Where Node and tsc look: up to the repository root.
    node = _chain(folder, repo)
    deps = {**_dict(manifest.get("dependencies")), **_dict(manifest.get("devDependencies"))}
    missing = tuple(sorted(d for d in deps if _resolve(node, d) is None))
    if not deps:
        installed = "no dependencies"
    elif not missing:
        installed = "yes"
    else:
        # Not installed: its own install has none of them, and some resolve nowhere.
        installed = "no" if all(_resolve(own, d) is None for d in deps) else "partly"
    ts_pkg = _resolve(node, "typescript")
    ts_version = _read_json(ts_pkg / "package.json").get("version") if ts_pkg else None
    ws_manifest = roots_manifest if workspace not in (None, rel) else {}
    ts_range = deps.get("typescript") or {**_dict(ws_manifest.get("dependencies")), **_dict(ws_manifest.get("devDependencies"))}.get("typescript")
    scripts = _dict(manifest.get("scripts"))
    runner, config = _test_runner(folder, manifest)
    return Package(
        path=rel,
        kind="node",
        name=manifest.get("name") if isinstance(manifest.get("name"), str) else None,
        private=bool(manifest.get("private")),
        workspace=workspace,
        entries=_entries(repo, folder, manifest),
        test_runner=runner,
        test_config=config.relative_to(repo).as_posix() if config else None,
        checks={k: scripts[k] for k in CHECK_SCRIPTS if isinstance(scripts.get(k), str)},
        typescript=ts_version if isinstance(ts_version, str) else None,
        typescript_range=ts_range if isinstance(ts_range, str) else None,
        type_checker=_type_checker(scripts),
        installed=installed,
        missing=missing,
        formatter=_formatter(repo, rel, folder, top, manifest, roots_manifest if workspace not in (None, rel) else manifest, workflows),
    )


def _module_file(folder: Path, module: str) -> Optional[Path]:
    parts = module.split(".")
    for base in (folder, folder / "src"):
        for candidate in (base.joinpath(*parts).with_suffix(".py"), base.joinpath(*parts, "__init__.py")):
            if candidate.is_file():
                return candidate
    return None


def _python_package(repo: Path, rel: str) -> Optional[Package]:
    folder = repo / rel if rel != "." else repo
    try:
        data = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    project = _dict(data.get("project"))
    tool = _dict(data.get("tool"))
    entries = []
    for name, spec in _dict(project.get("scripts")).items():
        module = str(spec).split(":")[0].strip()
        found = _module_file(folder, module)
        entries.append(
            Entry(f"bin:{name}", str(spec), found.relative_to(repo).as_posix() if found else None,
                  "pyproject.toml scripts" if found else "", "" if found else f"{spec}: module {module} not found in the package")
        )
    deps = [d for d in (project.get("dependencies") if isinstance(project.get("dependencies"), list) else []) if isinstance(d, str)]
    groups = [d for g in _dict(data.get("dependency-groups")).values() if isinstance(g, list) for d in g if isinstance(d, str)]
    extras = [d for g in _dict(project.get("optional-dependencies")).values() if isinstance(g, list) for d in g if isinstance(d, str)]
    every = " ".join(deps + groups + extras)
    runner, config = None, None
    if "pytest" in tool or re.search(r"(?<![\w-])pytest(?![\w-])", every) or (folder / "pytest.ini").is_file() or (folder / "conftest.py").is_file():
        runner = "pytest"
        config = folder / "pyproject.toml" if "pytest" in tool else (folder / "pytest.ini" if (folder / "pytest.ini").is_file() else None)
    venv = next((d / name for d in _chain(folder, repo) for name in (".venv", "venv") if (d / name / "pyvenv.cfg").is_file()), None)
    return Package(
        path=rel,
        kind="python",
        name=project.get("name") if isinstance(project.get("name"), str) else None,
        private=False,
        workspace=None,
        entries=tuple(entries),
        test_runner=runner,
        test_config=config.relative_to(repo).as_posix() if config else None,
        checks={},
        installed="no dependencies" if not deps else ("yes" if venv else "no"),
        missing=() if venv or not deps else tuple(re.split(r"[\s<>=!~;\[]", d, maxsplit=1)[0] for d in deps),
    )


# -- the model ---------------------------------------------------------------


_cache: dict[str, tuple[tuple, list[Package]]] = {}
_lock = threading.Lock()


def _signature(repo: Path, manifests: list[str]) -> tuple:
    """Every input's mtime: the manifests, the build configs next to them, and each install folder."""
    parts = []
    for rel in manifests:
        folder = (repo / rel).parent
        # A tsconfig above the package can write into it (`declarationDir`).
        above = [d for d in folder.parents if d == repo or repo in d.parents]
        for path in [repo / rel, folder / "node_modules", folder / "pnpm-workspace.yaml", *(folder / n for n in _TSUP_CONFIGS), *(folder / n for n in FORMATTER_CONFIGS), *folder.glob("tsconfig*.json"), *folder.glob("*.json"), *(c for d in above for c in d.glob("tsconfig*.json"))]:
            try:
                parts.append((str(path), path.stat().st_mtime_ns))
            except OSError:
                pass
    for wf in (repo / ".github" / "workflows").glob("*.y*ml"):
        parts.append((str(wf), wf.stat().st_mtime_ns))
    return tuple(parts)


def find_packages(path: Path, repo: Optional[Path] = None) -> list[Package]:
    """Every package of the repository that holds ``path``, root first, then by folder."""
    if repo is None:
        from app.services.analysis import find_repo_root

        start = path.resolve()
        repo = find_repo_root(start if start.is_dir() else start.parent)
    repo = repo.resolve()
    manifests = _manifests(repo)
    signature = _signature(repo, manifests)
    with _lock:
        hit = _cache.get(str(repo))
        if hit and hit[0] == signature:
            return hit[1]
    node_dirs = [Path(m).parent.as_posix() for m in manifests if Path(m).name == "package.json"]
    data = {d: _read_json(repo / d / "package.json") for d in node_dirs}
    roots = {d: globs for d in node_dirs if (globs := _workspace_globs(repo / d, data[d])) is not None}
    out: list[Package] = []
    # The workflows once per repository, not once per package: 32 packages read 5 workflows 160 times.
    workflows = _workflow_runs(repo) if node_dirs else ([], [])
    for rel in node_dirs:
        workspace = _member_of(rel, roots)
        try:
            out.append(_node_package(repo, rel, data[rel], workspace, data.get(workspace or "", {}), workflows))
        except Exception as exc:  # noqa: BLE001 - one unreadable manifest must not stop the model
            out.append(Package(rel, "node", None, False, workspace, installed="unknown", problem=f"{type(exc).__name__}: {exc}"))
    for m in manifests:
        if Path(m).name == "pyproject.toml":
            rel = Path(m).parent.as_posix()
            try:
                pkg = _python_package(repo, rel)
            except Exception as exc:  # noqa: BLE001
                pkg = Package(rel, "python", None, False, None, installed="unknown", problem=f"{type(exc).__name__}: {exc}")
            if pkg:
                out.append(pkg)
    out.sort(key=lambda p: (p.path != ".", p.path, p.kind))
    with _lock:
        _cache[str(repo)] = (signature, out)
    return out


def owner(packages: list[Package], path: Path, repo: Path, kind: str = "node") -> Optional[Package]:
    """The innermost package of ``kind`` whose folder holds ``path``."""
    try:
        rel = path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return None
    holders = [p for p in packages if p.kind == kind and (p.path == "." or rel == p.path or rel.startswith(p.path + "/"))]
    return max(holders, key=lambda p: 0 if p.path == "." else len(p.path), default=None)


def by_name(packages: list[Package]) -> dict[str, Package]:
    """Packages by the name other packages import them by."""
    return {p.name: p for p in packages if p.name and p.kind == "node"}


# -- output ------------------------------------------------------------------


def render(packages: list[Package]) -> str:
    """One row per package, then each package's entries that no config maps."""
    if not packages:
        return "No package.json or pyproject.toml in this repository.\n"
    rows = [("Package", "Name", "Entries", "Tests", "Checks", "TypeScript", "Installed")]
    for p in packages:
        mapped = len(p.entries) - len(p.unmapped)
        entries = f"{mapped} of {len(p.entries)} mapped" if p.entries else "none"
        tests = f"{p.test_runner} ({p.test_config or 'no config'})" if p.test_runner else "none"
        checks = ", ".join(p.checks) or "none"
        if p.kind == "python":
            ts = "n/a"
        else:
            ts = p.typescript or ("not installed" if p.typescript_range else "none")
            if p.type_checker and p.type_checker != "tsc":
                ts = f"{ts}; checks with {p.type_checker}"
        installed = p.installed if p.installed in ("yes", "no dependencies") else f"{p.installed} (missing {len(p.missing)}: {', '.join(p.missing[:3])}{', ...' if len(p.missing) > 3 else ''})"
        name = (p.name or "-") + (" (private)" if p.private else "")
        rows.append((p.path, name, entries, tests, checks, ts, installed))
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = ["| " + " | ".join(c.ljust(widths[i]) for i, c in enumerate(r)) + " |" for r in rows]
    lines.insert(1, "| " + " | ".join("-" * w for w in widths) + " |")
    fmt = [p for p in packages if p.formatter]
    if fmt:
        lines += ["", "Formatter (JS/TS; static evidence only):"]
        lines += [f"- {p.path}: {formatter_text(p.formatter)}" for p in fmt]
    problems = [p for p in packages if p.problem]
    if problems:
        lines += ["", "Packages the model could not read:"]
        lines += [f"- {p.path}: {p.problem}" for p in problems]
    unmapped = [(p, e) for p in packages for e in p.unmapped]
    if unmapped:
        lines += ["", "Entries with no source file:"]
        lines += [f"- {p.path} {e.key}: {e.reason}" for p, e in unmapped]
    return "\n".join(lines) + "\n"


def formatter_text(f: dict) -> str:
    """One line: what formats the package and from where, or why that is not known."""
    if f["status"] == "found":
        return "; ".join(f"{e['kind']} {e['path']} ({e['detail']}, {e['scope']})" for e in f["evidence"])
    if f["status"] == "incomplete":
        return "check incomplete: " + "; ".join(f["unread"])
    return f"none detected; options: {FORMATTER_OPTIONS}"


def formatter_advisories(packages: list[Package]) -> list[str]:
    """Setup advice, not findings: one line per JS/TS package with no formatter or a check that could not finish."""
    out = []
    for p in packages:
        f = p.formatter
        if f and f["status"] == "none":
            out.append(f"{p.path}: No formatter detected. Optional: {FORMATTER_OPTIONS}.")
        elif f and f["status"] == "incomplete":
            out.append(f"{p.path}: formatter check incomplete ({'; '.join(f['unread'])}).")
    return out


def as_json(packages: list[Package], repo: Path) -> dict:
    return {"root": str(repo), "packages": [p.as_dict() for p in packages]}
