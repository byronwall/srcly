"""srcly's ``boundary`` rule: the import promises a project writes in ``srcly.toml`` ``[boundaries]``.

    [boundaries]
    "analysis runs without React" = { from = ["src/analysis.ts"], reach = ["react", "@radix-ui/*"] }
    "core never imports UI" = { from = ["src/lib/**"], import = ["src/components/**"] }

A ``reach`` rule walks the value imports from each ``from`` file and reports the first import that
lands on a target: a package name (``react``, ``@radix-ui/*``) or a glob of files. A ``import`` rule
reports each import in a ``from`` file that lands on a target. Globs are relative to the Git root;
``layer:<name>`` stands for the files ``[layers]`` puts in that layer, and ``except`` leaves files or
packages out (not a from file, not a target). Test files are never from files.

A break is reported on its leaving import: the first import on the path that lands on a target, since
a target behind it (``pg`` behind ``db.ts``) goes when that import goes. The fix is to move the first forbidden file on the leaving import (a
barrel before the files it passes through), so the breaks at one such file fold into one finding that
lists every importer; an import of two forbidden files is in both. A match on a package name or a
written specifier only is cut at each import: its own finding. A target that no file matches, no file imports and no
``package.json`` declares (``fastapii``) marks the rule not fully checked.

The edges are ``services/deps``' graph (``collect_edges``): tsconfig paths, workspace packages and
barrels resolved, and an import whose names are used only as types is a type edge, which the rule
does not follow. A ``new URL("./x.worker.ts", import.meta.url)`` that names a code file is an edge
too (a worker, also when the URL is kept in a variable first): the build ships it. A URL of a folder
or a data file is not. A file that starts with ``"use server"`` is a stop (a ``from`` file too):
its imports run on the server only. In a file whose functions say ``"use server"`` (SolidStart's
``query(async () => { "use server"; ... })``), a ``reach`` rule does not follow an import used only
inside those functions, and follows every other import. An ``import`` rule still reports it: the
file imports it. A target matches the file an import names (a barrel, a
package entry) as well as the file that declares the name.
A target is judged by what the import resolves to (a workspace package name resolves to its source
files); the message shows the specifier as written.

An import that srcly cannot resolve (a relative path to no file, an alias it does not know, a package
no ``package.json`` declares) could lead anywhere, so the rules that reach one are named as not fully
checked (``Tool.unchecked``), never clean. An import into a git-ignored folder (directly or through a
tsconfig alias) is generated code, such as Panda's ``styled-system``: a leaf, not followed and not
unresolved. With no ``[boundaries]`` table the tool is not planned.
"""

from __future__ import annotations

import json
import re
import time
from collections import deque
from pathlib import Path, PurePosixPath
from typing import Callable, Optional

from tree_sitter import Node, Parser

from app.services import srcly_config
from app.services.deps.common import DepEdge, _gitignore_spec, is_test_path, walk_source_files
from app.services.deps.graph import collect_edges
from app.services.deps.tsconfig import TsConfigResolver
from app.services.deps.typescript_deps import (
    _OUTPUT_EXT,
    _TS,
    _TYPE_NODES,
    _has_type_keyword,
    _TSX,
    TS_EXTENSIONS,
    TsModuleResolver,
    _string_value,
    _text,
    external_package,
)
from app.services.findings.model import Finding
from app.services.findings.tools import RepoTool, Tool, ToolTimeout, timeout_for

RULE = "boundary"
_USE_SERVER = re.compile(r"""^\s*["']use server["']""", re.M)
_NEW_URL = re.compile(r"""new\s+URL\(\s*["'`](\.{1,2}/[^"'`]+)["'`]\s*,\s*import\.meta\.url""")
_JS_TO_TS = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
_PACKAGE_NAME = re.compile(r"^(@[\w][\w.-]*/)?[\w][\w.-]*$")
_CODE = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".py"}
_ASSETS = {
    ".css", ".scss", ".sass", ".less", ".styl", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico",
    ".json", ".wasm", ".txt", ".md", ".mdx", ".html", ".woff", ".woff2", ".ttf", ".otf", ".mp3", ".mp4", ".webm",
    ".wav", ".glsl", ".vert", ".frag", ".yaml", ".yml", ".toml", ".csv", ".graphql", ".gql",
}
_NODE_BUILTINS = frozenset(
    "assert async_hooks buffer child_process cluster console constants crypto dgram diagnostics_channel dns domain "
    "events fs http http2 https inspector module net os path perf_hooks process punycode querystring readline repl "
    "stream string_decoder sys timers tls trace_events tty url util v8 vm wasi worker_threads zlib node".split()
)


def _asset(spec: str, source: Path) -> bool:
    """An import of a file that is not code (a stylesheet, an image, `?raw` text): nothing to follow."""
    if "?" in spec:
        return True
    suffix = PurePosixPath(spec).suffix.lower()
    if suffix in _ASSETS:
        return True
    if spec.startswith((".", "/")) and suffix not in _CODE:
        target = source.parent / spec
        return target.is_file()
    return False


class _Packages:
    """Whether a bare specifier names a package the project has: declared in a ``package.json`` or installed."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self._deps: dict[Path, set[str]] = {}

    def _declared(self, folder: Path) -> set[str]:
        if folder not in self._deps:
            names: set[str] = set()
            try:
                data = json.loads((folder / "package.json").read_text(encoding="utf-8"))
                for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                    if isinstance(data.get(key), dict):
                        names.update(data[key])
                if isinstance(data.get("name"), str):
                    names.add(data["name"])
            except (OSError, ValueError):
                pass
            self._deps[folder] = names
        return self._deps[folder]

    def known(self, name: str, source: Path) -> bool:
        if ":" in name or name in _NODE_BUILTINS:
            return True  # `node:fs`, `bun:test`, `virtual:pwa-register`
        if not _PACKAGE_NAME.match(name):
            return False  # `~`, `@/lib`, `#internal`: an alias, not a package
        for folder in source.parents:
            if name in self._declared(folder) or (folder / "node_modules" / name).is_dir():
                return True
            if folder == self.repo:
                break
        return False


def _top_level_code(path: Path) -> bool:
    """A top-level statement that runs when the module loads: a call or assignment, or a bare ``import "x"``."""
    if path.suffix == ".py":
        return False
    try:
        text = path.read_bytes()
    except OSError:
        return False
    root = Parser(_TSX if path.suffix in (".tsx", ".jsx", ".js", ".mjs", ".cjs") else _TS).parse(text).root_node
    for stmt in root.named_children:
        if stmt.type == "expression_statement" and _string_value(stmt.named_children[0] if stmt.named_children else None) is None:
            return True  # a directive (`"use client"`) is a string, not code
        if stmt.type == "import_statement" and not any(c.type == "import_clause" for c in stmt.named_children):
            return True
    return False


def _side_effects_allowed(path: Path, repo: Path) -> bool:
    """What the nearest ``package.json`` ``sideEffects`` says of ``path``: absent or ``true`` keeps it."""
    for folder in path.parents:
        try:
            data = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        except OSError:
            if folder == repo:
                return True
            continue
        except ValueError:
            return True
        flag = data.get("sideEffects", True) if isinstance(data, dict) else True
        if isinstance(flag, list):
            rel = path.relative_to(folder).as_posix()
            return any(isinstance(g, str) and (PurePosixPath(rel).match(g.removeprefix("./")) or PurePosixPath(rel).full_match(g.removeprefix("./"))) for g in flag)
        return flag is not False
    return True


class _Graph:
    def __init__(self, repo: Path, deadline: float) -> None:
        self.repo = repo
        files = walk_source_files(repo, TS_EXTENSIONS | {".py"})
        if time.monotonic() > deadline:
            raise ToolTimeout("while listing files")
        unresolved: list[DepEdge] = []
        edges, _ = collect_edges(repo, files, unresolved)
        if time.monotonic() > deadline:
            raise ToolTimeout("while building the import graph")
        self.packages = packages = _Packages(repo)
        self._tsconfigs = TsConfigResolver(stop_at=repo)
        self._ignored = _gitignore_spec(repo)[1]
        self.out: dict[Path, list[DepEdge]] = {}
        self.unresolved: dict[Path, list[DepEdge]] = {}
        seen: set[tuple] = set()
        for e in edges:
            key = (e.source, e.target, e.line)
            if e.type_only or key in seen:
                continue
            seen.add(key)
            self.out.setdefault(e.source, []).append(e)
            if isinstance(e.target, str) and e.source.suffix != ".py" and not packages.known(e.target, e.source):
                if not _asset(e.spec, e.source) and not self._generated(e):
                    self.unresolved.setdefault(e.source, []).append(e)
        for e in unresolved:
            if not e.type_only and not _asset(e.spec, e.source) and not self._generated(e):
                self.unresolved.setdefault(e.source, []).append(e)
        self.files = sorted(files)
        self._load: dict[Path, bool] = {}
        self._stops: set[Path] = set()
        # file → import lines used only by its "use server" functions: the bundle leaves them on the server.
        self._server_lines: dict[Path, set[int]] = {}
        known = set(files)
        resolver = TsModuleResolver(repo, known)
        for f in self.files:
            if f.suffix == ".py":
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if _USE_SERVER.search(text):
                whole, dead = _server_only(f, text)
                if whole:
                    self._stops.add(f)
                elif dead:
                    self._server_lines[f] = dead
            # A worker or asset URL: `new Worker(new URL("./x.worker.ts", import.meta.url))`, or the URL in a variable.
            for m in _NEW_URL.finditer(text):
                head = text[text.rfind("\n", 0, m.start()) + 1 : m.start()]
                if "//" in head or head.lstrip().startswith(("*", "/*")):
                    continue  # a comment that shows the syntax
                line = text.count("\n", 0, m.start()) + 1
                spec = m.group(1)
                target = _worker_file(f, spec, known, resolver)
                if target is not None:
                    self.out.setdefault(f, []).append(DepEdge(source=f, target=target, line=line, spec=spec))
                elif PurePosixPath(spec).suffix in _CODE:  # a folder or a data file is not code the bundle loads
                    self.unresolved.setdefault(f, []).append(DepEdge(source=f, target=spec, line=line, spec=spec))
        for out in (self.out, self.unresolved):
            for v in out.values():
                v.sort(key=lambda e: (e.line, str(e.target)))

    def _generated(self, e: DepEdge) -> bool:
        """An import into a git-ignored folder: build output the graph does not hold."""
        if self._ignored is None:
            return False
        if e.spec.startswith("."):
            places = [e.source.parent / e.spec]
        else:
            places = [c for cfg in self._tsconfigs.for_dir(e.source.parent) for c in cfg.candidates(e.spec)]
        for place in places:
            try:
                rel = Path(place).resolve().relative_to(self.repo).as_posix()
            except ValueError:
                continue
            if self._ignored.match_file(rel):
                return True
        return False

    def rel(self, path: Path) -> str:
        return path.relative_to(self.repo).as_posix()

    def reach(self, f: Path, edges: dict[Path, list[DepEdge]]) -> list[DepEdge]:
        """
        ``f``'s edges the bundle follows: not the imports only its "use server" functions use. An import that
        passes through a barrel also loads each file the barrel imports that runs code at load, since a
        bundler keeps that file whatever names the import takes (#792): an edge from ``f`` through the barrel.
        """
        dead = self._server_lines.get(f)
        own = [e for e in edges.get(f, []) if e.line not in dead] if dead else edges.get(f, [])
        if edges is not self.out:
            return own
        kept: list[DepEdge] = []
        seen = {e.target for e in own}
        for e in own:
            for i, barrel in enumerate(e.through):
                for b in self.out.get(barrel, []):
                    if isinstance(b.target, Path) and b.target not in seen and b.target not in e.through and self._runs_at_load(b.target):
                        seen.add(b.target)
                        kept.append(DepEdge(source=f, target=b.target, line=e.line, spec=e.spec, through=e.through[: i + 1]))
        return own + kept

    def _runs_at_load(self, path: Path) -> bool:
        """
        Whether a bundler keeps ``path`` when nothing uses its exports: it has a top-level statement that
        runs (``customElements.define(...)``, ``import "./x.css"``), and its package's ``sideEffects`` does
        not let the bundler drop it (``false``, or a glob list that leaves it out).
        """
        if path not in self._load:
            self._load[path] = _top_level_code(path) and _side_effects_allowed(path, self.repo)
        return self._load[path]

    def stop(self, path: Path) -> bool:
        """A ``"use server"`` file: the bundler leaves its imports on the server."""
        return path in self._stops

    def names(self, e: DepEdge, through: bool = True) -> list[tuple[str, bool]]:
        """``(name, is a file)`` for what an import lands on: the file or package, and the names it goes by."""
        if isinstance(e.target, str):
            out = [(e.target, False)]
            if e.spec and e.spec != e.target:
                out.append((e.spec, False))  # `solid-js/web`, for a `solid-js/*` target
            return out
        out = [(self.rel(e.target), True)]
        if through:
            out += [(self.rel(t), True) for t in e.through]  # the barrel or package entry the import names
        if e.spec and not e.spec.startswith((".", "/")):
            out.append((external_package(e.spec), False))  # a workspace package, resolved to its source
            if e.spec != out[-1][0]:
                out.append((e.spec, False))  # its subpath as written: `exploreda/analysis`
        return out

    def match(self, e: DepEdge, rule: srcly_config.Boundary, layer: Layer) -> list[str]:
        """The rule's targets an import lands on; none when a name it goes by is an ``except``: the file or
        package it resolves to, or the barrel or package entry it names (a public entry the rule allows)."""
        names = self.names(e)
        if rule.exceptions and any(_matches(n, f, rule.exceptions, layer) for n, f in names):
            return []
        return [t for t in rule.targets if any(_matches(n, f, (t,), layer) for n, f in names)]

    def declared(self) -> set[str]:
        """Every package a ``package.json`` above a source file declares."""
        folders = {d for f in self.files for d in f.parents if d == self.repo or self.repo in d.parents}
        return {n for d in folders for n in self.packages._declared(d)}


Layer = Callable[[str], Optional[str]]


def _matches(name: str, is_file: bool, patterns: tuple[str, ...], layer: Layer) -> bool:
    """Whether a file (Git-root path) or package name matches a glob, a package name or ``layer:<name>``."""
    for p in patterns:
        if p.startswith("layer:"):
            if is_file and layer(name) == p[6:]:
                return True
        elif PurePosixPath(name).full_match(p):
            return True
    return False


_FUNCTIONS = {"function_declaration", "function_expression", "arrow_function", "method_definition", "function"}


def _directives(block: Node) -> list[str]:
    """The string statements a program or function body starts with: ``"use server"``, ``"use strict"``."""
    out = []
    for stmt in block.named_children:
        if stmt.type == "comment":
            continue
        if stmt.type != "expression_statement" or (value := _string_value(stmt.named_children[0] if stmt.named_children else None)) is None:
            break
        out.append(value)
    return out


def _server_only(path: Path, text: str) -> tuple[bool, set[int]]:
    """``(whole file, import lines)``: a module ``"use server"``, or the imports only server code uses.

    Server code is a function whose body starts with ``"use server"``, and a top-level declaration the
    file does not export that only server code uses (the bundler drops both from the client). An import
    line is server-only when every use of its names is server code; so is a dynamic import inside it.
    Names are matched by text, so a local that shadows an import name keeps the import followed.
    """
    root = Parser(_TSX if path.suffix in (".tsx", ".jsx", ".js", ".mjs", ".cjs") else _TS).parse(text.encode()).root_node
    if "use server" in _directives(root):
        return True, set()
    spans: list[tuple[int, int]] = []
    imports: dict[int, set[str]] = {}  # import line → its local names
    uses: list[tuple[str, int, int]] = []  # every identifier outside the imports: (name, start, end)
    calls: list[Node] = []  # dynamic imports
    stack = [root]
    while stack:
        n = stack.pop()
        if n.type in _TYPE_NODES or (n.type == "export_statement" and n.child_by_field_name("source") is not None):
            continue  # a type loads nothing; `export { x } from "./y"` names y's binding, not a local
        if n.type == "import_statement":
            if names := {_text(i) for i in _import_locals(n)}:
                imports[n.start_point[0] + 1] = names
            continue
        if n.type == "statement_block" and n.parent is not None and n.parent.type in _FUNCTIONS and "use server" in _directives(n):
            spans.append((n.start_byte, n.end_byte))
        elif n.type in ("identifier", "shorthand_property_identifier"):
            uses.append((_text(n), n.start_byte, n.end_byte))
        elif n.type == "call_expression" and (fn := n.child_by_field_name("function")) is not None and fn.type == "import":
            calls.append(n)
        stack.extend(n.children)
    if not spans:
        return False, set()
    helpers: dict[str, tuple[int, int]] = {}  # top-level, not exported: name → its span
    for stmt in root.named_children:
        if stmt.type == "function_declaration" and (name := stmt.child_by_field_name("name")) is not None:
            helpers[_text(name)] = (stmt.start_byte, stmt.end_byte)
        elif stmt.type in ("lexical_declaration", "variable_declaration") and len(stmt.named_children) == 1:
            name = stmt.named_children[0].child_by_field_name("name")
            if name is not None and name.type == "identifier":
                helpers[_text(name)] = (stmt.start_byte, stmt.end_byte)
    within = lambda a, b: any(x <= a and b <= y for x, y in spans)  # noqa: E731
    changed = True
    while changed:  # a helper whose every use is server code is server code too
        changed = False
        for name, (a, b) in list(helpers.items()):
            if not any(u == name and not within(s, e) and not (a <= s and e <= b) for u, s, e in uses):
                spans.append((a, b))
                del helpers[name]
                changed = True
    live = {u for u, s, e in uses if not within(s, e)}
    dead = {line for line, names in imports.items() if not names & live}
    dead.update(c.start_point[0] + 1 for c in calls if within(c.start_byte, c.end_byte))
    return False, dead


def _import_locals(stmt: Node) -> list[Node]:
    clause = next((c for c in stmt.named_children if c.type == "import_clause"), None)
    if clause is None:
        return []  # `import "./polyfill"` runs for its effect
    out = []
    for c in clause.named_children:
        if c.type == "identifier":
            out.append(c)
        elif c.type == "namespace_import":
            out += [i for i in c.named_children if i.type == "identifier"]
        elif c.type == "named_imports":
            for spec in c.named_children:
                if spec.type == "import_specifier" and not _has_type_keyword(spec):
                    local = spec.child_by_field_name("alias") or spec.child_by_field_name("name")
                    if local is not None:
                        out.append(local)
    return out


def _worker_file(source: Path, spec: str, known: set[Path], resolver: TsModuleResolver) -> Optional[Path]:
    """The source file a worker URL loads: the file itself, or the build entry its output name comes from."""
    base = (source.parent / spec).resolve()
    tries = [base, *(base.with_suffix(s) for s in _JS_TO_TS.get(base.suffix, ()))]
    hit = next((t for t in tries if t in known), None)
    if hit is None:
        # `new URL("./analysis-worker.js", import.meta.url)` in a package that builds it from a named entry (tsup, Vite).
        pkg = next((d for d in source.parents if (d / "package.json").is_file()), None)
        if pkg is not None:
            hit = resolver._build_entries(pkg).get(_OUTPUT_EXT.sub("", PurePosixPath(spec).name))
    return hit


def _landing(g: _Graph, e: DepEdge) -> str:
    """What an import lands on: `(react)`, or `("../editor/state" → src/editor/state.ts)`."""
    if isinstance(e.target, str):
        return f"({e.spec})" if e.spec else f"({e.target})"
    via = "".join(f"{g.rel(t)} → " for t in e.through)
    return f'("{e.spec}" → {via}{g.rel(e.target)})'


def _chain(g: _Graph, path: list[DepEdge]) -> str:
    """`analysis.ts → lib/dsl/project.ts → charts/registry.ts:8 (react)`, paths after the folder all share."""
    files = [path[0].source] + [e.target for e in path[:-1]]
    rels = [g.rel(f) for f in files]
    common = "/".join(rels[0].split("/")[:-1])
    while common and not all(r.startswith(common + "/") for r in rels):
        common = "/".join(common.split("/")[:-1])
    short = [r[len(common) + 1 :] if common else r for r in rels]
    last = path[-1]
    steps = short[:-1] + [f"{short[-1]}:{last.line} {_landing(g, last)}"]
    return " → ".join(steps)


class _Group:
    """The breaks of one rule that are one fix: imports of one forbidden file, or one import of a package."""

    def __init__(self, name: str) -> None:
        self.name = name  # the file to move, or the package or specifier the import names
        self.targets: set[str] = set()
        self.froms: set[Path] = set()
        self.paths: dict[tuple[Path, int], tuple[Path, list[DepEdge]]] = {}  # leaving import → (from file, path)
        self.proves: dict[tuple[Path, int], set[str]] = {}  # leaving import → the targets reached through it


def _finding(g: _Graph, rule: srcly_config.Boundary, group: _Group, inside: Callable[[Path], bool], tool_id: str) -> Finding:
    """One finding for a group, on its first leaving import inside the scan, listing the others."""
    sites = sorted(group.paths, key=lambda k: (g.rel(k[0]), k[1]))
    at = next((k for k in sites if inside(k[0])), sites[0])
    src, path = group.paths[at]
    last = path[-1]
    targets = ", ".join(sorted(group.targets))
    name = group.name
    listed = ", ".join(f"{g.rel(f)}:{line}" for f, line in sites)  # every one: a break is never only counted
    files = len({f for f, _ in sites})
    who = f"{files} files import" if files == len(sites) else f"{len(sites)} imports in {files} files name"
    if rule.kind == "import":
        if len(sites) == 1:
            text = f'"{rule.name}": {g.rel(last.source)}:{last.line} imports {_landing(g, last)[1:-1]}, which matches {targets}'
        else:
            text = f'"{rule.name}": {who} {name}, which matches {targets}: {listed}'
    else:
        # The targets this path proves: another import of the group can reach others.
        text = f'"{rule.name}": {g.rel(src)} reaches {", ".join(sorted(group.proves[at]))}: {_chain(g, path)}'
        if len(sites) > 1:
            text += f"; {who} {name}: {listed}"
        others = len(group.froms) - 1
        if others:
            text += f" (also from {others} other from file{'s' if others > 1 else ''})"
    # A broken promise is a style break unless the rule says it throws or does the wrong thing at run time.
    others = [{"path": str(f), "line": line} for f, line in sites if (f, line) != at]
    return Finding(str(last.source), last.line, last.line, 1, RULE, text, "error", tool_id, stakes=rule.stakes, sites=others)


def _not_checked(g: _Graph, name: str, sources: set[Path], imports: list[DepEdge]) -> str:
    shown = ", ".join(f'{g.rel(e.source)}:{e.line} imports "{e.spec}"' for e in imports[:3])
    more = f" and {len(imports) - 3} more" if len(imports) > 3 else ""
    whom = ", ".join(sorted(g.rel(s) for s in sources)[:3]) + (f" and {len(sources) - 3} more" if len(sources) > 3 else "")
    return f'"{name}" is not checked past an import srcly cannot resolve ({shown}{more}), from {whom}'


def _no_such_target(repo: Path, rule: srcly_config.Boundary, layer: Layer, present: tuple[list[str], set[str]]) -> Optional[str]:
    """A target no file matches and no file imports or ``package.json`` declares: a typo reads as clean.

    The rule still checks its other targets, so this is a note, not a gap in the count."""
    files, packages = present
    dead = [t for t in rule.targets if not any(_matches(r, True, (t,), layer) for r in files) and not any(_matches(p, False, (t,), layer) for p in packages)]
    if not dead:
        return None
    # A target under a folder of the repo is a path; anything else is a package name.
    paths = [t for t in dead if t.startswith("layer:") or (not t.startswith("@") and (repo / t.split("/")[0]).is_dir())]
    names = [t for t in dead if t not in paths]
    parts = []
    if paths:
        parts.append(f"{', '.join(paths)} {'matches' if len(paths) == 1 else 'match'} no file")
    if names:
        parts.append(f"{', '.join(names)} {'is' if len(names) == 1 else 'are'} imported by no file and declared in no package.json")
    return f'"{rule.name}": {"; ".join(parts)}, so {"that target checks" if len(dead) == 1 else "those targets check"} nothing'


def analyze(
    repo: Path,
    rules: tuple[srcly_config.Boundary, ...],
    tool_id: str = RULE,
    deadline: float = float("inf"),
    layer: Layer = lambda rel: None,
    inside: Callable[[Path], bool] = lambda path: True,
):
    """``(findings, reasons, files checked)`` for every rule over the import graph of ``repo``.

    ``reasons``: rule name → (why it is not fully checked, its from files). ``layer``: a Git-root path's
    ``[layers]`` name, for ``layer:<name>`` patterns. ``inside``: whether a file is in the scan, so a
    folded finding sits on an import the scan shows.
    """
    g = _Graph(repo, deadline)
    findings: list[Finding] = []
    reasons: dict[str, tuple[str, list[Path]]] = {}
    notes: dict[str, str] = {}
    checked: set[Path] = set()
    rels = [g.rel(f) for f in g.files]
    imported = {n for out in (g.out, g.unresolved) for es in out.values() for e in es for n, is_file in g.names(e) if not is_file}
    present = (rels, imported | g.declared())
    for rule in rules:
        if note := _no_such_target(repo, rule, layer, present):
            notes[rule.name] = note
        whys: list[str] = []
        matched = [
            (f, rel) for f, rel in zip(g.files, rels) if _matches(rel, True, rule.sources, layer) and not _matches(rel, True, rule.exceptions, layer)
        ]
        # A test is not a source: it may import what its subject may not (a fixture, the database).
        sources = [f for f, rel in matched if not is_test_path(rel)]
        if not sources:
            what = "only test files, which are never from files" if matched else "no file"
            reasons[rule.name] = (f'"{rule.name}": from matches {what} ({", ".join(rule.sources)})', [])
            continue
        blocked: dict[tuple, DepEdge] = {}
        blocked_from: set[Path] = set()
        # The file or package the leaving import lands on → its breaks: one fix, so one finding.
        hits: dict[tuple, _Group] = {}  # the fix → its breaks
        # Each break before grouping: (fix key, its name, leaving import, from file, path, target).
        breaks: list[tuple[tuple, str, tuple[Path, int], Path, list[DepEdge], str]] = []

        def hit(src: Path, path: list[DepEdge], target: str) -> None:
            # The leaving import: the first on the path that lands on a target. A target behind it
            # (`pg` behind `db.ts`) is the same break, cut at the same import.
            lead = next(i for i, e in enumerate(path) if i == len(path) - 1 or g.match(e, rule, layer))
            path = path[: lead + 1]
            leave = path[-1]
            # The fix is to move the first file on the import that is forbidden (a barrel before what it passes
            # through), so imports of one such file are one fix. A match on a package name or a written
            # specifier only (`react`, `exploreda/analysis`) is cut at each import.
            files = [t for t in (*leave.through, leave.target) if isinstance(t, Path) and _matches(g.rel(t), True, rule.targets, layer)]
            if files:
                key: tuple = ("file", files[0])
                name = g.rel(files[0])
            else:
                name = leave.target if isinstance(leave.target, str) else leave.spec
                key = ("import", leave.source, leave.line, name)
            breaks.append((key, name, (leave.source, leave.line), src, path, target))

        for src in sources:
            if time.monotonic() > deadline:
                raise ToolTimeout(f'while checking "{rule.name}"')
            checked.add(src)
            if rule.kind == "import":
                for e in g.out.get(src, []):
                    for target in g.match(e, rule, layer):
                        hit(src, [e], target)
                for e in g.unresolved.get(src, []):
                    blocked[(e.source, e.line, e.spec)] = e
                    blocked_from.add(src)
                continue
            # Breadth first, so each target is reported on its shortest path; one finding per target matched.
            prev: dict[Path, Optional[DepEdge]] = {src: None}
            found: set[str] = set()
            queue = deque([src])
            while queue:
                f = queue.popleft()
                checked.add(f)
                if g.stop(f):
                    continue
                for e in g.reach(f, g.unresolved):
                    blocked[(e.source, e.line, e.spec)] = e
                    blocked_from.add(src)
                for e in g.reach(f, g.out):
                    for target in g.match(e, rule, layer):
                        if target in found:
                            continue
                        found.add(target)
                        path = [e]
                        while (p := prev[path[0].source]) is not None:
                            path.insert(0, p)
                        hit(src, path, target)
                    # Past a forbidden file too: another target behind it is a break of its own.
                    if isinstance(e.target, Path) and e.target not in prev:
                        prev[e.target] = e
                        queue.append(e.target)
        # One written import can give two edges (one per file that defines a name it imports): one lands on a
        # forbidden file, the other matches only by the written specifier. Both are cut at that import, so the
        # specifier's break joins the file's group: one finding per written import.
        site_file: dict[tuple[Path, int], tuple[tuple, str]] = {}
        for key, name, site, *_ in breaks:
            if key[0] == "file":
                site_file.setdefault(site, (key, name))
        # File breaks first, so a folded import shows the path that lands on the file.
        for key, name, site, src, path, target in sorted(breaks, key=lambda b: b[0][0] != "file"):
            if key[0] == "import" and site in site_file:
                key, name = site_file[site]
            group = hits.setdefault(key, _Group(name))
            group.targets.add(target)
            group.froms.add(src)
            group.paths.setdefault(site, (src, path))
            group.proves.setdefault(site, set()).add(target)
        for group in hits.values():
            findings.append(_finding(g, rule, group, inside, tool_id))
        if blocked:
            imports = sorted(blocked.values(), key=lambda e: (g.rel(e.source), e.line))
            whys.append(_not_checked(g, rule.name, blocked_from, imports))
        if whys:
            reasons[rule.name] = ("; ".join(whys), sources)
    findings.sort(key=lambda f: (f.path, f.line, f.message))
    return findings, reasons, notes, sorted(checked)


class BoundaryTool(RepoTool):
    rules = (RULE,)

    @property
    def repo(self) -> Path:
        return self.config.repo  # where srcly.toml is

    def __init__(self, root: Path, config: srcly_config.Config) -> None:
        super().__init__(
            id="srcly-boundaries",
            tool="srcly-boundaries",
            label="srcly boundaries",
            source="project",
            root=root,
            extensions=tuple(sorted(TS_EXTENSIONS | {".py"})),
            timeout=timeout_for("srcly-boundaries"),
            signature_paths=(config.repo / srcly_config.FILE_NAME,),
        )
        self.config = config

    def check(self):
        deadline = time.monotonic() + self.timeout
        inside = self.inside
        findings, reasons, notes, checked = analyze(self.repo, self.config.boundaries, self.id, deadline, self.config.repo_layer, inside)
        # A scan of a subfolder lists what the repo's rules find in it.
        findings = self.keep(findings)
        errors = [e for e in self.config.errors if "[boundaries]" in e]
        relevant = [why for why, sources in reasons.values() if not sources or any(inside(s) for s in sources)]
        if errors or relevant:
            self.unchecked = {RULE: "; ".join(errors + relevant)}
        self.notes = {RULE: "; ".join(notes.values())} if notes else {}
        return findings, [str(p) for p in checked if inside(p)]


def plan(root: Path) -> list[Tool]:
    """The boundary tool, when ``srcly.toml`` has a ``[boundaries]`` table."""
    config = srcly_config.load(root)
    if not config.boundaries and not any("[boundaries]" in e for e in config.errors):
        return []
    return [BoundaryTool(root, config)]
