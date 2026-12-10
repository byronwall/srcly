"""srcly's ``boundary`` rule: the import promises a project writes in ``srcly.toml`` ``[boundaries]``.

    [boundaries]
    "analysis runs without React" = { from = ["src/analysis.ts"], reach = ["react", "@radix-ui/*"] }
    "core never imports UI" = { from = ["src/lib/**"], import = ["src/components/**"] }

A ``reach`` rule walks the value imports from each ``from`` file and reports the first import that
lands on a target: a package name (``react``, ``@radix-ui/*``) or a glob of files. A ``import`` rule
reports each import in a ``from`` file that lands on a target. Globs are relative to the Git root.

The edges are ``services/deps``' graph (``collect_edges``): tsconfig paths, workspace packages and
barrels resolved, and an import whose names are used only as types is a type edge, which the rule
does not follow. A worker a file starts with ``new URL("./x.worker.ts", import.meta.url)`` is an
edge too: the build ships it. A file that holds ``"use server"`` is a stop (a ``from`` file too): its
imports run on the server only. A target matches the file an import names (a barrel, a package
entry) as well as the file that declares the name.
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
from typing import Optional

from app.services import srcly_config
from app.services.deps.common import DepEdge, _gitignore_spec, walk_source_files
from app.services.deps.graph import collect_edges
from app.services.deps.tsconfig import TsConfigResolver
from app.services.deps.typescript_deps import _OUTPUT_EXT, TS_EXTENSIONS, TsModuleResolver, external_package
from app.services.findings.model import Finding
from app.services.findings.tools import Tool, ToolTimeout, timeout_for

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
        packages = _Packages(repo)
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
        self._stops: set[Path] = set()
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
                self._stops.add(f)
            for m in _NEW_URL.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                spec = m.group(1)
                target = _worker_file(f, spec, known, resolver)
                if target is not None:
                    self.out.setdefault(f, []).append(DepEdge(source=f, target=target, line=line, spec=spec))
                elif not _asset(spec, f):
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

    def stop(self, path: Path) -> bool:
        """A ``"use server"`` file: the bundler leaves its imports on the server."""
        return path in self._stops

    def match(self, e: DepEdge, targets: tuple[str, ...]) -> Optional[str]:
        names = [e.target] if isinstance(e.target, str) else [self.rel(e.target)]
        names += [self.rel(t) for t in e.through]  # the barrel or package entry the import names
        if isinstance(e.target, Path) and e.spec and not e.spec.startswith((".", "/")):
            names.append(external_package(e.spec))  # a workspace package, resolved to its source
        return next((t for t in targets if any(PurePosixPath(n).full_match(t) for n in names)), None)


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


def _not_checked(g: _Graph, name: str, sources: set[Path], imports: list[DepEdge]) -> str:
    shown = ", ".join(f'{g.rel(e.source)}:{e.line} imports "{e.spec}"' for e in imports[:3])
    more = f" and {len(imports) - 3} more" if len(imports) > 3 else ""
    whom = ", ".join(sorted(g.rel(s) for s in sources)[:3]) + (f" and {len(sources) - 3} more" if len(sources) > 3 else "")
    return f'"{name}" is not checked past an import srcly cannot resolve ({shown}{more}), from {whom}'


def analyze(repo: Path, rules: tuple[srcly_config.Boundary, ...], tool_id: str = RULE, deadline: float = float("inf")):
    """``(findings, reasons, files checked)`` for every rule over the import graph of ``repo``.

    ``reasons``: rule name → (why it is not fully checked, its from files).
    """
    g = _Graph(repo, deadline)
    findings: list[Finding] = []
    reasons: dict[str, tuple[str, list[Path]]] = {}
    checked: set[Path] = set()
    for rule in rules:
        sources = [f for f in g.files if any(PurePosixPath(g.rel(f)).full_match(glob) for glob in rule.sources)]
        if not sources:
            reasons[rule.name] = (f'"{rule.name}": from matches no file ({", ".join(rule.sources)})', [])
            continue
        blocked: dict[tuple, DepEdge] = {}
        blocked_from: set[Path] = set()
        # (file, line, target) → the finding and every from file that hits it
        hits: dict[tuple, tuple[Finding, list[Path]]] = {}

        def hit(src: Path, path: list[DepEdge], target: str) -> None:
            last = path[-1]
            key = (last.source, last.line, target)
            if key in hits:
                hits[key][1].append(src)
                return
            if rule.kind == "import":
                text = f'"{rule.name}": {g.rel(last.source)}:{last.line} imports {_landing(g, last)[1:-1]}, which matches {target}'
            else:
                text = f'"{rule.name}": {g.rel(src)} reaches {target}: {_chain(g, path)}'
            hits[key] = (Finding(str(last.source), last.line, last.line, 1, RULE, text, "error", tool_id), [src])

        for src in sources:
            if time.monotonic() > deadline:
                raise ToolTimeout(f'while checking "{rule.name}"')
            checked.add(src)
            if rule.kind == "import":
                for e in g.out.get(src, []):
                    if target := g.match(e, rule.targets):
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
                for e in g.unresolved.get(f, []):
                    blocked[(e.source, e.line, e.spec)] = e
                    blocked_from.add(src)
                for e in g.out.get(f, []):
                    target = g.match(e, rule.targets)
                    if target is not None and target not in found:
                        found.add(target)
                        path = [e]
                        while (p := prev[path[0].source]) is not None:
                            path.insert(0, p)
                        hit(src, path, target)
                    # Past a forbidden file too: another target behind it is a break of its own.
                    if isinstance(e.target, Path) and e.target not in prev:
                        prev[e.target] = e
                        queue.append(e.target)
        for finding, froms in hits.values():
            others = len(set(froms)) - 1
            if others:
                finding.message += f" (also from {others} other from file{'s' if others > 1 else ''})"
            findings.append(finding)
        if blocked:
            imports = sorted(blocked.values(), key=lambda e: (g.rel(e.source), e.line))
            reasons[rule.name] = (_not_checked(g, rule.name, blocked_from, imports), sources)
    findings.sort(key=lambda f: (f.path, f.line, f.message))
    return findings, reasons, sorted(checked)


class BoundaryTool(Tool):
    rules = (RULE,)

    def signature(self) -> str:
        # A scan of a subfolder reads the whole repo's graph, whose changes its own fingerprint does not see.
        root = self.root.resolve()
        if root == self.config.repo:
            return super().signature()
        from app.services import cache

        return f"{super().signature()}|repo={cache.fingerprint(self.config.repo)}"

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
        root = self.root.resolve()
        findings, reasons, checked = analyze(self.config.repo, self.config.boundaries, self.id, deadline)
        inside = lambda p: p == root or root in p.parents  # noqa: E731
        # A scan of a subfolder lists what the repo's rules find in it.
        findings = [f for f in findings if inside(Path(f.path))]
        errors = [e for e in self.config.errors if "[boundaries]" in e]
        relevant = [why for why, sources in reasons.values() if not sources or any(inside(s) for s in sources)]
        if errors or relevant:
            self.unchecked = {RULE: "; ".join(errors + relevant)}
        return findings, [str(p) for p in checked if inside(p)]


def plan(root: Path) -> list[Tool]:
    """The boundary tool, when ``srcly.toml`` has a ``[boundaries]`` table."""
    config = srcly_config.load(root)
    if not config.boundaries and not any("[boundaries]" in e for e in config.errors):
        return []
    return [BoundaryTool(root, config)]
