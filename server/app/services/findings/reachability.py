"""Reachability: TS files no entry reaches, and exports nothing else uses.

Walks the TS/JS import graph from the entries and reports:

- ``unreachable-file``: no entry (production or test) reaches the file;
- ``unused-export``: nothing uses the export, not even its own file;
- ``export-used-in-file-only``: only its own file uses it, so ``export`` can go;
- ``test-only-export``: only test files import it.

``new URL("./x.worker.ts", import.meta.url)``, a Vite query import
(``./x.ts?worker``) and ``ssrLoadModule("/src/prerender.tsx")`` (from the
package folder) count as imports of the whole file. So do ``import(X)`` and
``new URL(X, import.meta.url)`` when ``X`` is one of the strings a ``const``
object or array in the file lists (``COMMANDS[name]``): each listed file counts. A
``?raw`` import reads the
file as text: the file is used, but its own imports are not. Files under
``examples`` and ``fixtures`` folders, and under a top-level ``docs`` folder,
are sample data and are not checked.

Each import is followed to the file that declares the name (through barrels
and ``export *``), so two exports that share a name never mix.

Entries, with no configuration:

- test files and ``*.bench.*`` files;
- every ``.astro``, ``.svelte`` and ``.vue`` file (a test entry on a test path). srcly never judges one, so
  a file that only an unused component imports counts as used;
- route files (any file under a ``routes`` or ``pages`` folder) and
  ``src/{app,main,index,entry-*,middleware}.*`` beside a ``package.json``;
- in a Next.js package (one with a ``next.config.*`` file or ``next`` in its
  dependencies), the files Next.js loads by name under ``app/`` or ``src/app/``
  (``page``, ``layout``, ``route``, ``template``, ``default``, ``error`` and
  the rest, and metadata files such as ``icon`` and ``sitemap``), and
  ``middleware``, ``proxy`` and ``instrumentation`` at the package root or in
  ``src/``;
- in a Nuxt package or layer (a ``nuxt.config.*`` file or ``nuxt`` in its
  dependencies), the files Nuxt loads or auto-imports by folder
  (``_nuxt_loads``), under the root, ``app/`` or the config's ``srcDir``; every
  file and every folder that its config, a file the config imports or a local
  module names (``langDir``, ``storesDirs``, ``imports.dirs``), and the ``i18n/``
  folder of ``@nuxtjs/i18n``. A Nuxt module can load any folder with no trace in
  the project (``server/mcp/`` for ``@nuxtjs/mcp-toolkit``), so an unreachable
  file of a Nuxt package is listed at ``medium`` with no fix: ``srcly fix``
  never deletes it;
- files directly in a ``scripts`` or ``bin`` folder beside a ``package.json``
  (run by hand or by another program);
- every ``*.config.*`` and ``.*rc.*`` file (``.eslintrc.cjs``), and each string in it, in a JSON file it
  imports, or in a package's
  ``.*rc*`` files that names a source file (``"./src/ws/jobs.ts"`` in a Vite
  route table, a Vitest alias target, an oxlint JS plugin);
- ``index.html`` script sources, and those of any other ``.html`` page outside
  sample data: ``viewer.js`` beside the page is the output of ``viewer.ts``;
- the script a file starts with ``spawn``, ``execFile`` or ``fork``, and the
  modules it preloads there (``spawn(process.execPath, ["--import", join(repo,
  "scripts/clock.ts"), ...])``), when that file is reached;
- a browser extension's files: every script its ``manifest.json`` names
  (``service_worker``, ``content_scripts``), the script sources of the HTML
  pages it names (``default_popup``), and the ``files: [...]`` that the
  extension's code injects with ``executeScript``;
- a file below a ``scripts`` or ``bin`` folder that a Markdown doc names by
  its path (``scripts/browser/example-check.mjs``): people run or copy it;
- a script that is run, not imported: a Markdown doc (a skill doc in a hidden
  folder too) holds a command that runs it (``node --experimental-strip-types
  prepare/wine.ts`` in a fenced block or a code span), its own comment shows
  that command, or it starts with a shebang;
- ``package.json`` ``main``/``module``/``types``/``bin``/``exports`` and the files its
  ``scripts`` run. A path into build output (``./dist/core.js``) maps back to
  its source through the build config's entry object (``entry: { core:
  "src/charts/registry.ts" }``, also from a JSON file the config imports), or
  else to ``src/core.*``. An import by a workspace package's name
  (``from "exploreda/core"``) resolves the same way.

An entry's exports are not judged. Neither are the names a production entry
re-exports, by name or through ``export *``, at any depth: they are its
public surface.

``srcly.toml`` at the Git root can add entry globs, relative to that file::

    [reachability]
    entries = ["app/scripts/**/*.ts"]
"""

from __future__ import annotations

import json
import os
from html.parser import HTMLParser
import re
import time
from pathlib import Path
from typing import Iterable, Iterator, Optional
from urllib.parse import unquote

from app.services import inputs, srcly_config
from app.services.deps.common import is_test_path, walk_source_files
from app.services.deps.typescript_deps import _JSON_IMPORT, TS_EXTENSIONS, TsFileInfo, TsImport, TsModuleResolver, parse_ts_file
from app.services.findings import confidence
from app.services.findings.model import Finding
from app.services.findings.tools import Tool, ToolTimeout, timeout_for
from app.services.typescript.template_regions import REGION_SCANNERS

RULES = ("unreachable-file", "unused-export", "export-used-in-file-only", "test-only-export")

_ROUTE_DIRS = {"routes", "pages"}
# Files Next.js loads by name, with no import: route segment files, metadata files, and root hooks.
_NEXT_SPECIAL = frozenset({
    "page", "layout", "route", "loading", "error", "global-error", "not-found", "global-not-found",
    "template", "default", "forbidden", "unauthorized",
    "icon", "apple-icon", "opengraph-image", "twitter-image", "sitemap", "robots", "manifest",
})
_NEXT_ROOT_FILES = frozenset({"middleware", "proxy", "instrumentation", "instrumentation-client"})
_NEXT_CONFIG = re.compile(r"^next\.config\.[cm]?[jt]s$")
_NEXT_DEPS = ("dependencies", "devDependencies", "peerDependencies")
_NUXT_CONFIG = re.compile(r"^nuxt\.config\.[cm]?[jt]s$")
_NUXT_SRC_DIR = re.compile(r"""\bsrcDir["']?\s*:\s*["'`]([^"'`]+)["'`]""")
# A string that can name a file or a folder, without the alias or `${dir}` it starts with.
_NUXT_NAME = re.compile(r"""["'`](?:(?:~~?|@@?|\$\{[^}"'`]*\})/)?([^"'`\s]+)["'`]""")
# The files Nuxt finds beside `app.vue`.
_NUXT_APP_FILES = frozenset({"app", "error", "app.config", "router.options"})
_NUXT_SERVER_DIRS = frozenset({"api", "routes", "middleware", "plugins", "utils", "types", "tasks", "assets"})
_RUN_DIRS = {"scripts", "bin"}
_DATA_DIRS = {"examples", "fixtures", "__fixtures__"}
_NEW_URL = re.compile(r"""new\s+URL\(\s*["'`]([^"'`]+)["'`]\s*,\s*import\.meta\.url""")
_SRC_ENTRY = re.compile(r"^(app|main|index|middleware|entry-[\w-]+)\.[cm]?[jt]sx?$")
_CONFIG = re.compile(r"(?:\.config|^\..*rc)\.[cm]?[jt]s$")
_STRING = re.compile(r"""["'`]([^"'`\s]+\.[cm]?[jt]sx?)["'`]|["'`](\.{1,2}/[^"'`\s]+)["'`]""")
# The `files` of a script-injection call (`chrome.scripting.executeScript({ files: [...] })`), not of any object.
_INJECTORS = {"executeScript", "insertCSS", "registerContentScripts"}
# A command that runs a script, and the script it names: `node --experimental-strip-types prepare/wine.ts`.
_RUNNERS = {"node", "tsx", "bun", "deno", "ts-node", "vite-node"}
_WRAPPERS = {"$", "npx", "pnpx", "bunx", "pnpm", "yarn", "npm", "exec", "dlx", "env", "time"}
_TAKES_VALUE = {"--filter", "-F", "--dir", "-C", "--prefix", "workspace"}
# A runner's flags whose value is a module it loads before the script (Node's `--import`, Bun's `--preload`): it runs too.
_PRELOAD_FLAGS = {"--import", "--require", "-r", "--loader", "--experimental-loader", "--preload"}
# Flags whose value is code, not a file: the command runs no script file.
_EVAL_FLAGS = {"-e", "--eval", "-p", "--print"}
_COMMENT = re.compile(r"^\s*(?://+|/?\*+|#+)?\s*")
_SCRIPT = re.compile(r"\.[cm]?[jt]sx?$")
# `vitest bench` runs these the way `vitest` runs tests.
_BENCH = re.compile(r"\.bench\.[cm]?[jt]sx?$")
# Vite's dev server loads this module path from its root: `server.ssrLoadModule("/src/docs/prerender.tsx")`.
_SSR_LOAD = re.compile(r"""ssrLoadModule\(\s*["'`]([^"'`]+)["'`]""")
_PATH_TOKEN = re.compile(r"[\w@.-]+(?:/[\w@.\[\]-]+)+")
_WORD = re.compile(r""""[^"]*"|'[^']*'|`[^`]*`|\S+""")
_IDENT = frozenset({"identifier", "type_identifier", "shorthand_property_identifier"})
# Import aliases of SvelteKit, Nuxt and Vue projects: folders from the package. The config that sets them can be one
# srcly does not read: a generated tsconfig Git ignores (`.svelte-kit/`, `.nuxt/`), a jsconfig or the Vite config.
_ALIASES = {"$lib": ("src/lib",), "@": ("src", "app", "."), "~": ("src", "app", "."), "@@": (".",), "~~": (".",)}


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _sample_data(rel: str) -> bool:
    dirs = rel.split("/")[:-1]
    return bool(_DATA_DIRS & set(dirs)) or dirs[:1] == ["docs"]


class Graph:
    """Files, their import edges, and which files use each declared export. ``components`` (``.vue`` ...) only import."""

    def __init__(self, root: Path, files: list[Path], deadline: float = float("inf"), components: Iterable[Path] = ()) -> None:
        self.root = root
        self.files = set(files)
        self.infos: dict[Path, TsFileInfo] = {}
        for f in [*files, *components]:
            if time.monotonic() > deadline:
                raise ToolTimeout("while parsing")
            try:
                self.infos[f] = parse_ts_file(f)
            except Exception:  # noqa: BLE001 - an unparsable file is skipped
                continue
        self.resolver = TsModuleResolver(root, self.files)
        self.deadline = deadline
        self.vite_roots = _vite_roots(self)
        """Folders a Vite dev server or build serves: each package folder, and each ``root`` its configs or scripts name."""
        self._resolved: dict[tuple[Path, str], Optional[Path]] = {}
        self.nuxt = _nuxt_projects(self)
        """Each Nuxt project's folder → the folders that can hold its source."""
        self.has_components = any(f.suffix in REGION_SCANNERS for f in self.infos)
        self.edges: dict[Path, set[Path]] = {f: set() for f in self.infos}
        # (declaring file, the name it exports) -> files that import it. The public name, not the local
        # binding: `export { a, a as spare }` has two exports, and an importer of `a` uses only one (#688).
        self.users: dict[tuple[Path, str], set[Path]] = {}
        # (declaring file, the name it exports) -> barrels that re-export it by name
        self.passers: dict[tuple[Path, str], set[Path]] = {}
        self.whole: set[Path] = set()
        """Files imported as a whole (namespace, dynamic, ``require``): every export counts as used."""
        self._exported: dict[Path, set[tuple[Path, str]]] = {}
        self.texts: dict[Path, set[Path]] = {}
        """Files each file imports as text (``./x.tsx?raw``)."""
        for f, info in self.infos.items():
            self._link(f, info)

    def resolve(self, spec: str, from_file: Path) -> Optional[Path]:
        key = (from_file, spec)
        if key not in self._resolved:
            self._resolved[key] = self.resolver.resolve(spec, from_file) or self._alias(spec, from_file)
        return self._resolved[key]

    def _alias(self, spec: str, from_file: Path) -> Optional[Path]:
        """The file an unresolved ``_ALIASES`` import names, in a project with component files or a Nuxt one: from the nearest package that has it."""
        head, _, tail = spec.partition("/")
        if not (self.has_components or self.nuxt) or not tail:
            return None
        tries: list[Path] = []
        for d in from_file.parents:
            if d in self.nuxt and head == "#shared":
                tries.append(d / "shared" / tail)
            elif d in self.nuxt and head in ("~", "@"):
                tries += [source / tail for source in self.nuxt[d]]
            if d == self.root or d in self.resolver.packages:
                tries += [d / folder / tail for folder in _ALIASES.get(head, ())]
        return next((hit for t in tries if (hit := self.resolver._try_module(t)) is not None), None)

    def definer(self, file: Path, name: str, seen: Optional[set] = None, depth: int = 0) -> Optional[tuple[Path, str]]:
        """
        The file that declares export ``name`` of ``file`` (through re-exports), and the name it exports there.
        ``seen`` stops cycles and repeat visits. The cap is on chain depth, not on the visits: a wide
        ``export *`` barrel (45 lines in ``@pandacss/shared``) visits more than 24 files before its last name.
        """
        seen = seen if seen is not None else set()
        if (file, name) in seen or depth > 24:
            return None
        seen.add((file, name))
        info = self.infos.get(file)
        if info is None:
            return None
        if name in info.local_exports:
            return file, name
        if name in info.reexports:
            spec, imported = info.reexports[name]
            target = self.resolve(spec, file)
            if target is None or imported == "*":
                return None
            return self.definer(target, imported, seen, depth + 1)
        if name == "default":
            return None
        for spec in info.star_reexports:
            target = self.resolve(spec, file)
            hit = self.definer(target, name, seen, depth + 1) if target is not None else None
            if hit is not None:
                return hit
        return None

    def export_names(self, file: Path, seen: Optional[set[Path]] = None) -> set[str]:
        """Every name ``file`` exports: its own, its named re-exports, and what its ``export *`` passes on."""
        seen = seen if seen is not None else set()
        info = self.infos.get(file)
        if file in seen or info is None:
            return set()
        seen.add(file)
        names = set(info.local_exports) | set(info.reexports)
        for spec in info.star_reexports:
            target = self.resolve(spec, file)
            if target is not None:
                names |= self.export_names(target, seen) - {"default"}
        return names

    def exposed(self, entries: Iterable[Path]) -> set[tuple[Path, str]]:
        """The exports (declaring file, exported name) that an entry exports, directly or through re-exports."""
        out: set[tuple[Path, str]] = set()
        for e in entries:
            for name in self.export_names(e):
                hit = self.definer(e, name)
                if hit is not None:
                    out.add(hit)
        return out

    def _exports_of(self, file: Path) -> set[tuple[Path, str]]:
        if file not in self._exported:
            self._exported[file] = self.exposed([file])
        return self._exported[file]

    def _link(self, f: Path, info: TsFileInfo) -> None:
        source = info.tree_root.text.decode("utf-8", "replace") if info.tree_root is not None else ""
        for spec in _NEW_URL.findall(source):
            info.imports.append(TsImport(source=spec, kind="url"))
        for spec in _table_paths(info.tree_root):
            info.imports.append(TsImport(source=spec if spec.startswith((".", "/")) else f"./{spec}", kind="url"))
        for spec, elsewhere in _spawned_scripts(info.tree_root):
            if elsewhere:
                tail = "/" + spec.lstrip("./")
                for other in self.infos:
                    if other.as_posix().endswith(tail):
                        info.imports.append(TsImport(source="./" + os.path.relpath(other, f.parent), kind="url"))
            # `join(repo, "scripts/x.ts")`, or a `cwd` option: the folder is a value srcly cannot read, so the usual
            # ones are tried, and with a `cwd` every file whose path ends so.
            pkg = next((d for d in f.parents if d == self.root or (d / "package.json").is_file()), self.root)
            for base in dict.fromkeys((f.parent, pkg, self.root)):
                info.imports.append(TsImport(source="./" + os.path.relpath(base / spec.lstrip("/"), f.parent), kind="url"))
        for spec in [*_SSR_LOAD.findall(source), *_ssr_paths(info.tree_root)]:
            # The path is from the server's root: the package folder, or a `root` a Vite config sets. Each one that
            # holds the file counts: keeping one too many is the safe side.
            pkg = next((d for d in f.parents if d == self.root or (d / "package.json").is_file()), self.root)
            for base in [pkg, *sorted(self.vite_roots - {pkg})]:
                info.imports.append(TsImport(source="./" + os.path.relpath(base / spec.lstrip("/"), f.parent), kind="url"))
        for imp in info.imports:
            # `./x.tsx?raw` (Vite) imports the file as text or a URL: the file is used, not its exports.
            spec, _, query = imp.source.partition("?")
            kind = "url" if query else imp.kind
            target = self.resolve(spec, f)
            if target is None or target == f:
                continue
            if "raw" in query.split("&"):
                # Read as text: the file is used, but nothing it imports runs.
                self.texts.setdefault(f, set()).add(target)
                self.whole.add(target)
                continue
            self.edges[f].add(target)
            if kind == "static":
                for n in imp.names:
                    hit = self.definer(target, n.imported)
                    if hit is not None:
                        self.users.setdefault(hit, set()).add(f)
                        if hit[0] != target:
                            self.edges[f].add(hit[0])
            elif kind in ("namespace", "dynamic", "reexport_ns", "url"):
                # The whole module is used: every name it exports, including what it re-exports
                # from other files. Those files' other exports stay judged.
                self.whole.add(target)
                for hit in self._exports_of(target):
                    self.users.setdefault(hit, set()).add(f)
                    self.edges[f].add(hit[0])
            elif kind == "reexport":
                # `export {a} from` only passes the name through: the barrel's
                # importer is the user, but the barrel needs the export to stay.
                for n in imp.names:
                    hit = self.definer(target, n.imported)
                    if hit is not None:
                        self.passers.setdefault(hit, set()).add(f)

    def reach(self, starts: Iterable[Path]) -> set[Path]:
        seen: set[Path] = set()
        text: set[Path] = set()
        stack = [s for s in starts if s in self.infos]
        while stack:
            f = stack.pop()
            if f in seen:
                continue
            seen.add(f)
            stack.extend(self.edges.get(f, ()))
            text |= self.texts.get(f, set())
        return seen | text


# -- entries -----------------------------------------------------------------


def _strings_to_files(text: str, base: Path, graph: Graph) -> set[Path]:
    out: set[Path] = set()
    for m in _STRING.finditer(text):
        spec = m.group(1) or m.group(2)
        for cand in (spec, "./" + spec.lstrip("/")):
            hit = graph.resolver._try_module(base / cand)
            if hit is not None:
                out.add(hit)
                break
    return out


def _package_json_entries(pkg: Path, graph: Graph) -> set[Path]:
    try:
        data = json.loads((pkg / "package.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return set()
    out = graph.resolver.package_entries(pkg)
    for cmd in (data.get("scripts") or {}).values():
        if not isinstance(cmd, str):
            continue
        for token in re.split(r"[\s;&|=()'\"]+", cmd):
            if "/" in token or re.search(r"\.[cm]?[jt]sx?$", token):
                hit = graph.resolver._try_module(pkg / token)
                if hit is not None:
                    out.add(hit)
    return out


def _extension_entries(folder: Path, graph: Graph) -> set[Path]:
    """Entries of the browser extension in ``folder``, when its ``manifest.json`` is an extension manifest."""
    try:
        data = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return set()
    if not isinstance(data, dict) or "manifest_version" not in data:
        return set()
    names: list[str] = []

    def collect(v, globs: bool = False) -> None:
        # Only a value that looks like a file: a permission (`storage`) names no file. A `*` is a file
        # glob only in `web_accessible_resources`; elsewhere (`externally_connectable.ids`) it names none.
        if isinstance(v, str):
            if "*" in v:
                if globs:
                    names.append(v)
            elif "." in v.rsplit("/", 1)[-1]:
                names.append(v)
        elif isinstance(v, dict):
            for k, x in v.items():
                collect(x, globs or k == "web_accessible_resources")
        elif isinstance(v, list):
            for x in v:
                collect(x, globs)

    collect(data)
    out: set[Path] = set()
    inside = {f.relative_to(folder).as_posix(): f for f in graph.infos if folder in f.parents}

    def add(path: Path) -> None:
        hit = graph.resolver._try_module(path)
        if hit is not None:
            out.add(hit)

    pages: set[Path] = set()
    for name in names:
        if "*" in name:  # `web_accessible_resources`: `*` spans folders, as in Chrome
            pattern = re.compile(".*".join(re.escape(part) for part in name.lstrip("/").split("*")))
            out.update(f for rel, f in inside.items() if pattern.fullmatch(rel))
            # A glob can expose pages too (`ui/*.html`); they are no source files, so match them on disk.
            pages.update(f for rel, f in _html_files(folder).items() if pattern.fullmatch(rel))
            continue
        # A manifest path is relative to the extension root; a leading `/` is that root too.
        add(folder / name.lstrip("/"))
        if name.endswith((".html", ".htm")):
            pages.add(folder / name.lstrip("/"))
    for page in pages:
        for path in _page_scripts(page, folder):
            add(path)
    for f in inside.values():
        root = graph.infos[f].tree_root
        for name in _injected_files(root) if root is not None and b"files" in root.text else []:
            add(folder / name.lstrip("/"))
    return out


def _html_files(folder: Path) -> dict[str, Path]:
    """The ``.html`` pages under ``folder`` by path from it, outside ``node_modules`` and hidden folders."""
    return {path.relative_to(folder).as_posix(): path for path in inputs.html_pages(folder)}


_VITE_CONFIG = re.compile(r"^vite(?:st)?(?:\.[\w-]+)?\.config\.[cm]?[jt]s$")
# `root: "site"`, `root: path.resolve(__dirname, "site")`: the expression up to the next option.
_VITE_ROOT = re.compile(r"""(?<![\w$.])root\s*:\s*([^,\n}]+(?:\([^)]*\))?)""")
_QUOTED = re.compile(r"""["'`]([^"'`]+)["'`]""")
_HTML = re.compile(r"""["'`]([^"'`\s]+\.html?)["'`]""")


def _vite_roots(graph: Graph) -> set[Path]:
    """
    The folders Vite serves pages from: each package folder (Vite's default root), each ``root`` a Vite config
    sets (``root: 'site'``, relative to the config), and each folder a package script gives ``vite`` on the
    command line (``vite build site``). A folder with no ``package.json`` is served too.
    """
    out = set(graph.resolver.packages) | {graph.root}
    for f in graph.infos:
        if not _VITE_CONFIG.match(f.name):
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for expr in _VITE_ROOT.findall(text):
            names = _QUOTED.findall(expr)
            folder = (f.parent / names[-1]).resolve() if names else None
            if folder is not None and folder.is_dir():
                out.add(folder)
    for pkg in graph.resolver.packages:
        scripts = graph.resolver._package_json(pkg).get("scripts")
        for cmd in scripts.values() if isinstance(scripts, dict) else ():
            if not isinstance(cmd, str):
                continue
            for part in re.split(r"&&|\|\||[;|]", cmd):
                words = part.split()
                if "vite" not in words:
                    continue
                # Any word after `vite` that is a folder of the package: `vite build site`, `vite --port 5174 docs`.
                for word in words[words.index("vite") + 1 :]:
                    if not word.startswith("-") and (pkg / word).is_dir():
                        out.add((pkg / word).resolve())
    return out


# Pages past this size are reports with their data inlined, not a site's pages.
_MAX_PAGE_BYTES = 2_000_000


def _static_pages(graph: Graph) -> set[Path]:
    """
    The sources behind the scripts of every ``.html`` page: ``viewer.js`` is ``viewer.ts`` beside it, or the
    source of a build output. A ``/`` path is from the page's own folder or its package.
    """
    out: set[Path] = set()
    inputs.note(graph.root / inputs.PAGES)  # a page added later can be one Git ignores, too
    for rel, page in _html_files(graph.root).items():
        if _sample_data(rel) or is_test_path(rel):
            continue
        inputs.note(page)  # a built page can be ignored by Git, so the saved result cannot see it change otherwise
        try:
            if page.stat().st_size > _MAX_PAGE_BYTES:
                continue
        except OSError:
            continue
        pkg = next((d for d in page.parents if d == graph.root or (d / "package.json").is_file()), graph.root)
        for site in dict.fromkeys((page.parent, pkg)):
            for path in _page_scripts(page, site):
                hit = graph.resolver._try_module(path)
                if hit is not None:
                    out.add(hit)
                elif pkg in path.parents and ".." not in path.parts:
                    out.update(graph.resolver.output_source(pkg, path.relative_to(pkg).as_posix()))
    return out


def _next_app_entries(graph: Graph) -> set[Path]:
    """Next.js entries: the files it loads by name under ``app/`` or ``src/app/``, and its root hook files."""
    roots = {f.parent for f in graph.infos if _NEXT_CONFIG.match(f.name)}
    for pkg in graph.resolver.packages:
        data = graph.resolver._package_json(pkg)
        if any(isinstance(data.get(k), dict) and "next" in data[k] for k in _NEXT_DEPS):
            roots.add(pkg)
    if not roots:
        return set()
    packages = graph.resolver.packages
    out: set[Path] = set()
    for f in graph.infos:
        holders = [d for d in (f.parent, *f.parents) if d in packages or d in roots]
        project = holders[0] if holders else None
        if project is None or project not in roots:
            continue
        if f.stem in _NEXT_SPECIAL and _rel(f, project).startswith(("app/", "src/app/")):
            out.add(f)
        elif f.stem in _NEXT_ROOT_FILES and f.parent in (project, project / "src"):
            out.add(f)
    return out


def _nuxt_projects(graph: Graph) -> dict[Path, list[Path]]:
    """Each Nuxt project or layer (a ``nuxt.config.*`` file, or ``nuxt`` in the dependencies) → its source folders, a ``srcDir`` first."""
    configs = {f for f in graph.infos if _NUXT_CONFIG.match(f.name)}
    packages = set(graph.resolver.packages)
    if not (graph.root / ".git").exists():
        # A scan of `app/` in an unpacked copy: the project that holds it is above the root, with no repository to find it by.
        above = next((d for d in (graph.root, *graph.root.parents) if (d / "package.json").is_file()), None)
        if above is not None:
            configs |= {f for f in above.glob("nuxt.config.*") if _NUXT_CONFIG.match(f.name)}
            packages.add(above)
    out = {f.parent: [f.parent / s for s in _NUXT_SRC_DIR.findall(_text(f))] for f in configs}
    for pkg in packages:
        data = graph.resolver._package_json(pkg)
        if any(isinstance(data.get(k), dict) and "nuxt" in data[k] for k in _NEXT_DEPS):
            out.setdefault(pkg, [])
    return {d: list(dict.fromkeys([*(Path(os.path.normpath(s)) for s in named), d / "app", d])) for d, named in out.items()}


def _nuxt_loads(parts: tuple[str, ...], stem: str) -> bool:
    """
    Whether Nuxt loads or auto-imports the file at ``parts`` below a source folder, with no import. The folders are
    Nuxt's documented ones (nuxt.com/docs/4.x/directory-structure).
    """
    if len(parts) == 1:
        return stem in _NUXT_APP_FILES
    top, below = parts[0], parts[1:]
    if top in ("components", "layouts"):
        return True
    if top in ("middleware", "plugins", "modules"):
        return len(below) == 1 or len(below) == 2 and stem == "index" or top == "modules" and below[1] == "runtime"
    if top == "server":
        return len(below) > 1 and below[0] in _NUXT_SERVER_DIRS
    if top == "shared":
        return len(below) == 2 and below[0] in ("utils", "types")
    # `stores`: @pinia/nuxt auto-imports it as Nuxt does `composables` (pinia.vuejs.org/ssr/nuxt.html).
    return top in ("composables", "utils", "stores") and len(below) == 1


def _nuxt_project(f: Path, graph: Graph) -> Optional[Path]:
    """The Nuxt project that ``f`` belongs to: its nearest package or layer, when that is one."""
    nearest = next((d for d in f.parents if d in graph.resolver.packages or d in graph.nuxt), None)
    return nearest if nearest in graph.nuxt else None


def _nuxt_named(project: Path, start: Iterable[Path], graph: Graph) -> tuple[set[Path], set[Path]]:
    """
    The files and the folders that a project's config and local modules (``start``) name, with the files they import
    and the modules the config names. A module can read a name from the root, a source folder, ``i18n/``
    (``langDir``) or another named folder (a locale's ``file``), so each name is tried from all of them.
    """
    sources = graph.nuxt[project]
    names: dict[str, set[Path]] = {}
    """Name → the folders of the files that hold it."""
    todo = list(start)
    read = set(todo)
    while todo:
        f = todo.pop()
        here = set(_NUXT_NAME.findall(_text(f)))
        for name in here:
            names.setdefault(name, set()).add(f.parent)
        hits = {graph.resolver._try_module(d / name) for name in here for d in (f.parent, *sources)}
        more = {h for h in hits if h in graph.infos and "defineNuxtModule" in _text(h)} | (graph.edges.get(f, set()) & graph.infos.keys())
        todo += more - read
        read |= more
    # A name for a whole project or source folder (`extends: ["./layers/base"]`, `srcDir`) says nothing about one file.
    whole = {d for p in graph.nuxt for s in graph.nuxt[p] for d in (s, *s.parents)}
    known = {d for f in graph.infos for d in f.parents}
    files: set[Path] = set()
    folders: set[Path] = {project / "i18n"}
    for _ in range(2):  # the second time from the folders that the first one found
        for name, dirs in names.items():
            # `stores/**` and `composables/*/index.{ts,js}` name the folder before the glob.
            name = name.partition("*")[0].rpartition("/")[0] if "*" in name else name
            for base in {*dirs, *sources, *folders}:
                at = Path(os.path.normpath(base / name))
                if at in known and at not in whole:
                    folders.add(at)
                if (hit := graph.resolver._try_module(at)) is not None:
                    files.add(hit)
    return files, folders


def _nuxt_entries(graph: Graph) -> set[Path]:
    """Nuxt entries: the files it loads by folder, and the files and folders that its config and its local modules name."""
    out: set[Path] = set()
    start: dict[Path, set[Path]] = {d: set() for d in graph.nuxt}
    """Project → its config and local modules."""
    for f in graph.infos if graph.nuxt else ():
        project = _nuxt_project(f, graph)
        if project is None or is_test_path(_rel(f, graph.root)):
            continue
        if f.parent == project and _NUXT_CONFIG.match(f.name):
            start[project].add(f)
        for source in graph.nuxt[project]:
            parts = f.relative_to(source).parts if source in f.parents else ()
            if parts and _nuxt_loads(parts, f.stem):
                out.add(f)
                if parts[0] == "modules" and "runtime" not in parts:
                    start[project].add(f)
    folders: set[Path] = set()
    for project, files in start.items():
        named = _nuxt_named(project, files, graph)
        out |= named[0]
        folders |= named[1]
    out.update(f for f in graph.infos if not folders.isdisjoint(f.parents) and not is_test_path(_rel(f, graph.root)))
    return out


def _page_entries(graph: Graph) -> set[Path]:
    """
    The script sources of the pages Vite serves: ``index.html`` in each Vite root, and each ``.html`` page a
    Vite config names (``rollupOptions.input``). A ``/`` path is from the Vite root, as Vite reads it.
    """
    pages: dict[Path, Path] = {}
    for base in graph.vite_roots:
        pages[base / "index.html"] = base
    for f in graph.infos:
        if _VITE_CONFIG.match(f.name):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for name in _HTML.findall(text):
                for base in graph.vite_roots:
                    if base == f.parent or f.parent in base.parents:
                        pages.setdefault((base / name).resolve(), base)
                pages.setdefault((f.parent / name).resolve(), f.parent)
    out: set[Path] = set()
    for page, base in pages.items():
        for path in _page_scripts(page, base):
            hit = graph.resolver._try_module(path)
            if hit is not None:
                out.add(hit)
    return out


def _local(url: str) -> Optional[str]:
    """A page URL as a local path with no query or fragment, or None for another origin."""
    if "://" in url or url.startswith("//"):
        return None
    return unquote(re.split(r"[?#]", url, maxsplit=1)[0])


def _page_scripts(page: Path, site: Path) -> list[Path]:
    """
    The files a page's ``<script src>`` tags load, as the browser resolves them: from the page's folder, or
    from its first ``<base href>``. A ``/`` path is from ``site``, the folder the page is served from.
    """
    try:
        html = page.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    found: list[str] = []
    base: list[str] = []

    class Page(HTMLParser):
        def handle_starttag(self, tag, attrs):
            url = _local(dict(attrs).get("src" if tag == "script" else "href") or "") if tag in ("script", "base") else None
            if url is None:
                return
            if tag == "script" and url:
                found.append(url)
            elif tag == "base" and not base:
                base.append(url)

    Page().feed(html)

    def at(folder: Path, url: str) -> Path:
        return site / url.lstrip("/") if url.startswith("/") else folder / url

    folder = page.parent
    if base:
        # `<base href="/assets/">` is a folder; `<base href="other.html">` is a page in one.
        folder = at(page.parent, base[0]) if base[0].endswith("/") or not base[0] else at(page.parent, base[0]).parent
    return [at(folder, src) for src in found]


def _const_objects(root) -> dict[bytes, list]:
    """The object literal of each ``const NAME = { ... }`` in a file, by name (one name can be declared in two scopes)."""
    out: dict[bytes, list] = {}
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "lexical_declaration" and node.children and node.children[0].type == "const":
            for decl in node.named_children:
                name, value = decl.child_by_field_name("name"), decl.child_by_field_name("value")
                if name is not None and value is not None and name.type == "identifier" and value.type == "object":
                    out.setdefault(name.text, []).append(value)
        stack.extend(node.children)
    return out


# Values the `ssrLoadModule` path evaluator tries before it gives up on an argument.
_MAX_PATHS = 16


def _ssr_paths(root) -> list[str]:
    """
    The module paths a script builds for ``ssrLoadModule`` from strings it holds (#835): a call whose argument is
    not a literal, and ``ssrLoadModule(${...})`` inside a template string the script writes to a file and runs
    (draftably's ``prove-frameworks.ts``). ``_paths`` reads the argument; an argument it cannot read adds none.
    """
    if root is None or b"ssrLoadModule" not in root.text:
        return []
    out: list[str] = []
    consts: Optional[dict[bytes, list]] = None
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        arg = None
        if node.type == "call_expression" and (fn := node.child_by_field_name("function")) is not None and fn.text.endswith(b"ssrLoadModule"):
            args = node.child_by_field_name("arguments")
            arg = args.named_children[0] if args is not None and args.named_children else None
            if arg is not None and arg.type == "string":
                arg = None  # `_SSR_LOAD` reads a literal
        elif node.type == "template_substitution" and node.prev_sibling is not None:
            before = node.parent.text[: node.start_byte - node.parent.start_byte]
            if re.search(rb"ssrLoadModule\(\s*$", before) and node.named_children:
                arg = node.named_children[0]
        if arg is not None:
            consts = _consts(root) if consts is None else consts
            out.extend(sorted(_paths(arg, consts, 0) or ()))
    return out


def _consts(root) -> dict[bytes, list]:
    """The value of each ``const NAME = ...`` in a file, by name."""
    out: dict[bytes, list] = {}
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "lexical_declaration" and node.children and node.children[0].type == "const":
            for decl in node.named_children:
                name, value = decl.child_by_field_name("name"), decl.child_by_field_name("value")
                if name is not None and value is not None and name.type == "identifier":
                    out.setdefault(name.text, []).append(value)
        stack.extend(node.children)
    return out


def _paths(node, consts: dict[bytes, list], depth: int) -> Optional[set[str]]:
    """
    Every string ``node`` can evaluate to, or None when it is not one srcly can read: a literal, a ``const`` of one
    value, either branch of a ``?:``, ``JSON.stringify(x)`` (the template writes the quotes) and ``x.replace("a", "b")``.
    """
    if depth > 6:
        return None
    if node.type == "parenthesized_expression" and node.named_children:
        return _paths(node.named_children[0], consts, depth + 1)
    if node.type == "string" or node.type == "template_string" and not any(c.type == "template_substitution" for c in node.children):
        return {node.text.decode("utf-8", "replace")[1:-1]}
    if node.type == "identifier":
        values = consts.get(node.text, [])
        return _paths(values[0], consts, depth + 1) if len(values) == 1 else None
    if node.type == "ternary_expression":
        a = _paths(node.child_by_field_name("consequence"), consts, depth + 1)
        b = _paths(node.child_by_field_name("alternative"), consts, depth + 1)
        return a | b if a is not None and b is not None and len(a | b) <= _MAX_PATHS else None
    if node.type == "call_expression":
        fn, args = node.child_by_field_name("function"), node.child_by_field_name("arguments")
        argv = args.named_children if args is not None else []
        if fn is None:
            return None
        if fn.text == b"JSON.stringify" and len(argv) == 1:
            return _paths(argv[0], consts, depth + 1)
        if fn.type == "member_expression" and fn.child_by_field_name("property").text == b"replace" and len(argv) == 2:
            base = _paths(fn.child_by_field_name("object"), consts, depth + 1)
            old, new = (_paths(a, consts, depth + 1) if a.type == "string" else None for a in argv)
            if base is None or old is None or new is None:
                return None
            # A string pattern replaces its first match, as JavaScript's `replace` does.
            return {b.replace(next(iter(old)), next(iter(new)), 1) for b in base}
    return None


def _bare(node):
    """``node`` without parentheses, ``as const`` and ``satisfies T``."""
    while node is not None and node.type in ("parenthesized_expression", "as_expression", "satisfies_expression") and node.named_children:
        node = node.named_children[0]
    return node


def _choices(node, consts: dict[bytes, list], depth: int = 0) -> list:
    """The nodes ``node`` can evaluate to: through a ``const``, ``?:``, ``a ?? b``, and a lookup in a ``const``
    object or array (``COMMANDS[name]``: every value; ``COMMANDS.init``: that one)."""
    node = _bare(node)
    if node is None or depth > 6:
        return []
    if node.type == "identifier":
        return [c for v in consts.get(node.text, []) for c in _choices(v, consts, depth + 1)]
    if node.type == "ternary_expression":
        return [c for part in ("consequence", "alternative") for c in _choices(node.child_by_field_name(part), consts, depth + 1)]
    if node.type == "binary_expression" and node.child_by_field_name("operator").text in (b"??", b"||"):
        return [c for part in ("left", "right") for c in _choices(node.child_by_field_name(part), consts, depth + 1)]
    if node.type in ("subscript_expression", "member_expression"):
        index = node.child_by_field_name("index" if node.type == "subscript_expression" else "property")
        key = index.text if node.type == "member_expression" else index.text[1:-1] if index.type == "string" else None
        out = []
        for holder in _choices(node.child_by_field_name("object"), consts, depth + 1):
            if holder.type == "array" and node.type == "subscript_expression":
                values = holder.named_children
            elif holder.type == "object":
                pairs = [(p.child_by_field_name("key"), p.child_by_field_name("value")) for p in holder.named_children if p.type == "pair"]
                values = [v for k, v in pairs if key is None or k.text.strip(b"\"'") == key]
            else:
                continue
            out += [c for v in values for c in _choices(v, consts, depth + 1)]
        return out
    return [node]


def _literal(node) -> Optional[str]:
    if node.type == "string" or node.type == "template_string" and not any(c.type == "template_substitution" for c in node.children):
        return node.text.decode("utf-8", "replace")[1:-1]
    return None


def _calls(root) -> Iterator:
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        if node.type in ("call_expression", "new_expression"):
            yield node


def _table_paths(root) -> list[str]:
    """
    The files that ``import(X)`` or ``new URL(X, import.meta.url)`` can load when ``X`` is not a literal but comes from
    strings the file lists: a dispatch table (``new URL(COMMANDS[command], import.meta.url)``). Strings that are only
    listed, and an ``X`` srcly cannot read, add none.
    """
    if root is None or (b"import(" not in root.text and b"import.meta.url" not in root.text):
        return []
    out: list[str] = []
    consts: Optional[dict[bytes, list]] = None
    for call in _calls(root):
        args = call.child_by_field_name("arguments")
        argv = args.named_children if args is not None else []
        if call.type == "new_expression":
            if call.child_by_field_name("constructor").text != b"URL" or len(argv) != 2 or argv[1].text != b"import.meta.url":
                continue
        elif call.child_by_field_name("function").type != "import" or not argv:
            continue
        if _literal(argv[0]) is not None:
            continue  # read as a plain import
        consts = _consts(root) if consts is None else consts
        out += [s for c in _choices(argv[0], consts) if (s := _literal(c)) is not None and _SCRIPT.search(s)]
    return sorted(set(out))


_SPAWNERS = frozenset({"spawn", "spawnSync", "execFile", "execFileSync", "fork"})
_JOINERS = frozenset({"join", "resolve"})


def _script_path(node, consts: dict[bytes, list]) -> list[str]:
    """The script paths ``node`` names: a literal, or the literal tail of ``join(repo, "scripts", "x.ts")``."""
    out = []
    for c in _choices(node, consts):
        text = _literal(c)
        if text is None and c.type == "call_expression":
            fn = c.child_by_field_name("function")
            last = fn.child_by_field_name("property") if fn.type == "member_expression" else fn
            argv = c.child_by_field_name("arguments").named_children
            tail = [_literal(a) for a in argv[1:]]
            if last.text.decode() in _JOINERS and tail and None not in tail:
                text = "/".join(t for t in tail if t is not None)
        if text is not None and _SCRIPT.search(text):
            out.append(text)
    return out


def _spawned_scripts(root) -> list[tuple[str, bool]]:
    """
    The scripts a file starts as another process: the first argument of ``fork``, and for a JavaScript runner
    (``process.execPath``, ``"node"``, ``"tsx"``) the script and the modules it preloads. Other arguments are the
    script's own, and name no script. Each comes with whether it is a
    plain path in a call that sets a ``cwd``, which the path is then from.
    """
    if root is None or not any(s.encode() in root.text for s in _SPAWNERS):
        return []
    out: list[tuple[str, bool]] = []
    consts: Optional[dict[bytes, list]] = None
    for call in _calls(root):
        fn = call.child_by_field_name("function") if call.type == "call_expression" else None
        last = fn.child_by_field_name("property") if fn is not None and fn.type == "member_expression" else fn
        args = call.child_by_field_name("arguments")
        argv = args.named_children if args is not None else []
        if last is None or last.text.decode("utf-8", "replace") not in _SPAWNERS or not argv:
            continue
        consts = _consts(root) if consts is None else consts
        moved = any(_literal(k) == "cwd" or k.text == b"cwd" for a in argv[1:] for o in _choices(a, consts) if o.type == "object"
                    for p in o.named_children for k in [p.child_by_field_name("key") or p])
        if last.text == b"fork":
            out += [(s, moved and _literal(argv[0]) is not None) for s in _script_path(argv[0], consts)]
            continue
        if argv[0].text != b"process.execPath" and not any(_literal(c) in _RUNNERS for c in _choices(argv[0], consts)):
            continue
        flag = ""
        for word in (w for a in (_choices(argv[1], consts) if len(argv) > 1 else []) if a.type == "array" for w in a.named_children):
            text = _literal(word) or ""
            if flag in _PRELOAD_FLAGS:
                out += [(s, moved and _literal(word) is not None) for s in _script_path(word, consts)]
                flag = ""
            elif text in _EVAL_FLAGS:
                break
            elif text.startswith("-"):
                flag = text
            elif word.type != "spread_element" and (found := _script_path(word, consts)):
                out += [(s, moved and _literal(word) is not None) for s in found]
                break
            elif word.type != "spread_element" and not flag and text not in ("run", "watch"):
                break
            else:
                flag = ""
    return sorted(set(out))


def _injected_files(root) -> list[str]:
    """
    The string literals of a ``files: [...]`` in the arguments of an injection call (``_INJECTORS``), written
    inline or in a ``const`` object the call passes by name (``executeScript(options)``).
    """
    out: list[str] = []
    consts: Optional[dict[bytes, list]] = None
    seen: set[int] = set()
    stack = [(root, False)]
    while stack:
        node, injected = stack.pop()
        if node.type == "call_expression":
            fn = node.child_by_field_name("function")
            last = fn.child_by_field_name("property") if fn is not None and fn.type == "member_expression" else fn
            injected = injected or (last is not None and last.text.decode() in _INJECTORS)
        if injected and node.type == "identifier" and node.parent is not None and node.parent.type == "arguments":
            consts = _const_objects(root) if consts is None else consts
            for obj in consts.get(node.text, []):
                if obj.id not in seen:
                    seen.add(obj.id)
                    stack.append((obj, True))
        if injected and node.type == "pair":
            key, value = node.child_by_field_name("key"), node.child_by_field_name("value")
            if key is not None and value is not None and key.text.strip(b"\"'") == b"files" and value.type == "array":
                out += [c.text[1:-1].decode("utf-8", "replace") for c in value.named_children if c.type == "string"]
        stack.extend((c, injected) for c in node.children)
    return out


def _run_tokens(command: str) -> set[str]:
    """
    The JS or TS files that a shell ``command`` runs: the script a runner (``node``, ``tsx`` ...) runs, when the
    runner is the command's first word past wrappers such as ``$``, ``VAR=1``, ``pnpm --filter app exec`` or
    ``npx``, and the local modules it preloads (``node --import ./deny-network.mjs --import tsx probe.mts``).
    The script's own arguments name no script: ``node pnpm.cjs exec eslint a.tsx`` runs ``pnpm.cjs``.
    """
    out: set[str] = set()
    for part in re.split(r"&&|\|\||[;|]", command):
        # A quoted word is one word: `node "scripts/build assets.js"`.
        words = _WORD.findall(part)
        i = 0
        while i < len(words) and (words[i] in _WRAPPERS or "=" in words[i] or words[i].startswith("-")):
            i += 2 if words[i] in _TAKES_VALUE else 1
        if i < len(words) and words[i] in _RUNNERS:
            flag = ""  # the flag just before this word, when the word can be its value
            for word in words[i + 1 :]:
                word = word.strip("`'\"()<>,").rstrip(".:").removeprefix("./")
                if flag in _PRELOAD_FLAGS:
                    # A preload runs before the script, and the script still follows.
                    if _SCRIPT.search(word):
                        out.add(word)
                    flag = ""
                    continue
                name, eq, value = word.partition("=")
                if name in _EVAL_FLAGS:
                    break  # `node -e "..."`: the code is the program, no file runs
                if name in _PRELOAD_FLAGS and eq:
                    if _SCRIPT.search(value):
                        out.add(value.removeprefix("./"))
                    continue
                if _SCRIPT.search(word):
                    out.add(word)
                    break
                if not (word.startswith("-") or word in ("run", "watch") or flag):
                    break  # a program, not a script: its arguments are its own
                # `node --stack-size 999 x.ts`: a word after another flag can be that flag's value.
                flag = name if word.startswith("-") and not eq else ""
    return out


def _doc_commands(text: str) -> Iterator[str]:
    """The commands in a Markdown text: each line of a fenced block, and each inline code span."""
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif fenced:
            yield line
        else:
            yield from re.findall(r"`([^`]+)`", line)


def _docs(root: Path) -> list[Path]:
    """Markdown files under ``root``, those in hidden folders (``.claude/skills``) too when Git lists them."""
    from app.services.analysis import git_inventory_files

    inventory = git_inventory_files(root)
    if inventory is None:
        return walk_source_files(root, {".md", ".mdx"})
    return [Path(n) for n in inventory if Path(n).suffix in (".md", ".mdx") and "node_modules" not in Path(n).parts]


def _run_scripts(graph: Graph, skip: set[Path]) -> set[Path]:
    """
    Files that are run, not imported: a Markdown doc or the file's own text holds a command that runs it
    (`node --experimental-strip-types prepare/wine.ts`), or the file starts with a shebang. A file below a
    ``scripts`` or ``bin`` folder needs only a doc that names its path, from that folder or one above it.
    A command names the path from any folder, or only the file's name. A short path keeps every file it
    fits: keeping one too many is the safe side.
    """
    files = [f for f in graph.infos if f not in skip]
    if not files:
        return set()
    named: set[str] = set()
    run: set[str] = set()
    for doc in _docs(graph.root):
        try:
            text = doc.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # A sentence can end on the path: `Run scripts/db/seed.ts.`
        named.update(token.lstrip("./").rstrip(".") for token in _PATH_TOKEN.findall(text))
        for command in _doc_commands(text):
            run |= _run_tokens(command)
    out: set[Path] = set()
    for f in files:
        parts = _rel(f, graph.root).split("/")
        start = next((i for i, part in enumerate(parts[:-1]) if part in _RUN_DIRS), None)
        if {"/".join(parts[i:]) for i in range(len(parts))} & run or start is not None and {"/".join(parts[i:]) for i in range(start + 1)} & named:
            out.add(f)
            continue
        root = graph.infos[f].tree_root
        own = root.text.decode("utf-8", "replace") if root is not None else ""
        # A script's own comment often shows how to run it: ` *   node --experimental-strip-types wine.ts`.
        if own.startswith("#!") or f.name in own and any(
            t.rsplit("/", 1)[-1] == f.name for line in own.splitlines() for t in _run_tokens(_COMMENT.sub("", line))
        ):
            out.add(f)
    return out


def config_entries(root: Path) -> list[str]:
    """Entry globs from ``srcly.toml`` at the Git root (relative to that file)."""
    return list(srcly_config.load(root).entries)


def find_entries(graph: Graph, extra_globs: Iterable[str] = ()) -> tuple[set[Path], set[Path]]:
    """(production entries, test entries)."""
    root = graph.root
    prod: set[Path] = set()
    tests: set[Path] = set()
    for f in graph.infos:
        rel = _rel(f, root)
        if is_test_path(rel) or _BENCH.search(f.name):
            tests.add(f)
        elif f.suffix in REGION_SCANNERS or _ROUTE_DIRS & set(rel.split("/")[:-1]) or _CONFIG.search(f.name):
            prod.add(f)
        elif f.parent.name == "src" and _SRC_ENTRY.match(f.name) and (f.parent.parent / "package.json").is_file():
            prod.add(f)
        elif f.parent.name in _RUN_DIRS and (f.parent.parent / "package.json").is_file():
            prod.add(f)
    for f in [p for p in graph.infos if _CONFIG.search(p.name)]:
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        # A JSON file the config imports holds config strings too (tsup's entries in `entries.json`).
        for spec in _JSON_IMPORT.findall(text):
            try:
                text += "\n" + (f.parent / spec).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
        hits = _strings_to_files(text, f.parent, graph)
        (tests if "vitest" in f.name or "playwright" in f.name else prod).update(hits)
    for pkg in graph.resolver.packages:
        prod |= _package_json_entries(pkg, graph)
        for rc in pkg.glob(".*rc*"):
            if rc.is_file():
                prod |= _strings_to_files(rc.read_text(encoding="utf-8", errors="replace"), pkg, graph)
    prod |= _page_entries(graph)
    prod |= _static_pages(graph)
    prod |= _next_app_entries(graph)
    prod |= _nuxt_entries(graph)
    # A manifest can sit above every source file (`extension/manifest.json` over `extension/src/`).
    folders = {d for f in graph.infos for d in f.parents if d == root or root in d.parents}
    for folder in folders:
        if (folder / "manifest.json").is_file():
            prod |= _extension_entries(folder, graph)
    prod |= _run_scripts(graph, prod | tests)
    from app.services.analysis import find_repo_root

    repo = find_repo_root(root)
    for pattern in extra_globs:
        for hit in repo.glob(pattern):
            if hit.resolve() in graph.infos:
                prod.add(hit.resolve())
    return prod, tests


# -- findings ----------------------------------------------------------------


_NAMED_DECLS = frozenset({
    "function_declaration", "generator_function_declaration", "function_signature", "class_declaration",
    "abstract_class_declaration", "interface_declaration", "type_alias_declaration", "enum_declaration", "internal_module",
})


def _top_decls(info: TsFileInfo) -> dict[str, list]:
    """
    Every top-level declaration of each name, in file order: each overload signature with its implementation,
    each half of a merge, and for a name a destructuring pattern binds, the whole declarator (its value types it).
    """
    from app.services.deps.typescript_deps import pattern_names

    out: dict[str, list] = {}
    for stmt in info.tree_root.children if info.tree_root is not None else []:
        node = stmt.child_by_field_name("declaration") if stmt.type == "export_statement" else stmt
        if node is not None and node.type == "ambient_declaration":
            node = node.named_children[0] if node.named_children else None
        if node is None:
            continue
        if node.type in ("lexical_declaration", "variable_declaration"):
            for d in node.named_children:
                name = d.child_by_field_name("name") if d.type == "variable_declarator" else None
                if name is not None:
                    for n in [name.text.decode()] if name.type == "identifier" else pattern_names(name):
                        out.setdefault(n, []).append(d)
        elif node.type in _NAMED_DECLS and node.child_by_field_name("name") is not None:
            out.setdefault(node.child_by_field_name("name").text.decode(), []).append(node)
    return out


_PATTERN_READS = {"object_assignment_pattern": "right", "assignment_pattern": "right", "pair_pattern": "key"}


def _binding_ids(decls: list, local: str) -> set[int]:
    """The ids of the nodes that bind ``local`` in ``decls`` (its ``_top_decls`` entry): no use reads them."""
    out: set[int] = set()
    for d in decls:
        name = d.child_by_field_name("name")
        stack = [name] if name is not None else []
        while stack:
            n = stack.pop()
            if n.text == local.encode() and n.type in ("identifier", "type_identifier", "shorthand_property_identifier_pattern"):
                out.add(n.id)
            # A pattern's default value and a computed key are reads, not bindings.
            read = n.child_by_field_name(_PATTERN_READS[n.type]) if n.type in _PATTERN_READS else None
            stack.extend(c for c in n.children if c != read)
    return out


def _used_in_own_file(info: TsFileInfo, local: str) -> bool:
    """Whether ``local`` is referenced in its file beyond its declarations and export clause."""
    skip = _binding_ids(_top_decls(info).get(local, []), local)
    stack = [info.tree_root] if info.tree_root is not None else []
    while stack:
        node = stack.pop()
        if node.type in _IDENT and node.text == local.encode() and node.id not in skip:
            parent = node.parent
            # `export { x }` and `export default x` are exports, not uses.
            if parent is None or parent.type not in ("export_specifier", "export_statement"):
                return True
        stack.extend(node.children)
    return False


_BINDERS = frozenset({
    "variable_declarator", "required_parameter", "optional_parameter", "arrow_function", "function_declaration",
    "generator_function_declaration", "class_declaration", "function_expression", "class", "import_specifier", "import_clause",
    "namespace_import", "array_pattern", "object_pattern", "pair_pattern", "rest_pattern", "assignment_pattern",
    "for_in_statement", "catch_clause", "type_alias_declaration", "interface_declaration", "enum_declaration", "type_parameter",
    "internal_module",
})
_FUNCTIONS = frozenset({"function_declaration", "generator_function_declaration", "arrow_function", "function_expression", "generator_function"})
_BINDER_FIELDS = ("name", "pattern", "parameter", "left", "alias")


def _own_use(info: TsFileInfo, local: str) -> Optional[bool]:
    """
    Whether the file reads its export ``local`` itself. None when the file binds that name more than
    once (a parameter or an inner ``const`` of the same name): which binding a use reads is then unknown.
    A function's call to itself is no use (#687), as the symbol index keeps it apart (``self_calls``).
    """
    want = local.encode()
    own = [
        (d.start_byte, d.end_byte) for d in _top_decls(info).get(local, [])
        if d.type in _FUNCTIONS or d.type == "variable_declarator" and (v := d.child_by_field_name("value")) is not None and v.type in _FUNCTIONS
    ]
    binds = uses = 0
    stack = [info.tree_root] if info.tree_root is not None else []
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        if node.text != want or node.type not in _IDENT | {"shorthand_property_identifier_pattern"}:
            continue
        parent = node.parent
        if parent is None or parent.type in ("export_specifier", "export_statement"):
            continue
        # `<button />` is the HTML tag and `JSX.Element` a member of `JSX`: neither reads the export.
        if parent.type.startswith("jsx_") and want[:1].islower() or parent.type == "nested_type_identifier":
            continue
        # An overload signature names the function its implementation binds: one binding, not a use.
        if parent.type == "function_signature" and parent.child_by_field_name("name") == node:
            continue
        held = [parent.child_by_field_name(f) for f in _BINDER_FIELDS]
        if node.type == "shorthand_property_identifier_pattern" or parent.type in _BINDERS and (
            any(h is not None and h.id == node.id for h in held) or parent.type in ("array_pattern", "import_clause", "namespace_import", "rest_pattern")
        ):
            binds += 1
        elif not any(start <= node.start_byte < end for start, end in own):
            uses += 1
    return uses > 0 if binds == 1 else None


def _export_specifier(info: TsFileInfo, name: str):
    """The ``x`` of an ``export { x }`` (or ``export { y as x }``) clause that exports ``name``.

    One walk of the tree per file, kept on ``info``: a walk per export cost a cold `srcly hotspots` 1.5 s (#985).
    """
    if info.export_specifiers is None:
        found: dict = {}
        stack = [info.tree_root] if info.tree_root is not None else []
        while stack:
            node = stack.pop()
            if node.type == "export_specifier":
                shown = node.child_by_field_name("alias") or node.child_by_field_name("name")
                if shown is not None:
                    found.setdefault(shown.text, node)
            stack.extend(node.children)
        info.export_specifiers = found
    return info.export_specifiers.get(name.encode())


def _export_line(info: TsFileInfo, name: str, local: str) -> tuple[int, int, int]:
    """Where ``name`` is exported: its ``export { }`` specifier when a clause exports it, else its declaration."""
    spec = _export_specifier(info, name)
    if spec is not None:
        return spec.start_point.row + 1, spec.end_point.row + 1, spec.start_point.column + 1
    decl = info.decl_nodes.get(local)
    if decl is not None:
        start = decl.parent if decl.type == "variable_declarator" and decl.parent is not None else decl
        top = start.parent if start.parent is not None and start.parent.type == "export_statement" else start
        return top.start_point.row + 1, top.end_point.row + 1, top.start_point.column + 1
    line = next((d.line for d in info.declarations if d.name == local), 1)
    return line, line, 1


_TYPE_DECLS = frozenset({"class_declaration", "abstract_class_declaration", "interface_declaration", "type_alias_declaration", "enum_declaration"})
_FUNCS = frozenset({
    "function_declaration", "generator_function_declaration", "arrow_function", "function_expression", "function",
    "generator_function", "method_definition",
})


def _type_refs(node) -> set[str]:
    """
    Names that can appear in the declared type of ``node``: the names in its annotations, and every name in
    a part whose type TS infers (a value with no type annotation, a body with no return type).
    """
    out: set[str] = set()
    stack = [(node, False)]
    while stack:
        n, inferred = stack.pop()
        # `{ value }` reads `value` as a plain identifier would.
        if n.type == "type_identifier" or n.type in ("identifier", "shorthand_property_identifier") and (
            inferred or n.parent is not None and n.parent.type == "type_query"
        ):
            out.add(n.text.decode())
        if n.type in _FUNCS:
            part, typed = n.child_by_field_name("body"), n.child_by_field_name("return_type") is not None
        elif n.type in ("variable_declarator", "public_field_definition", "required_parameter", "optional_parameter"):
            # `(o = DEF)` with no annotation: TS infers the parameter's type from its default.
            part, typed = n.child_by_field_name("value"), n.child_by_field_name("type") is not None
        else:
            part, typed = None, False
        for c in n.children:
            here = part is not None and c.id == part.id
            if not (here and typed):
                stack.append((c, inferred or here))
    return out


def _pinned(info: TsFileInfo, visible: Iterable[str]) -> dict[str, str]:
    """
    Each top-level type of the file that the type of a ``visible`` export uses, directly or through other
    top-level declarations, mapped to that export. Declaration output must name these types, so they keep
    ``export``. A function or variable on the way is followed but not kept: its name is never in the output.
    """
    pinned: dict[str, str] = {}
    # Every declaration of a name: an overload's signatures are what declaration output emits, not its body.
    decls = _top_decls(info)
    for top in visible:
        seen, todo = {top}, [top]
        while todo:
            for ref in set().union(*(_type_refs(d) for d in decls.get(todo.pop(), []))):
                if ref in decls and ref not in seen:
                    seen.add(ref)
                    todo.append(ref)
                    if any(d.type in _TYPE_DECLS for d in decls[ref]):
                        pinned.setdefault(ref, top)
    return pinned


_EMITS = re.compile(r'"(?:declaration|composite)"\s*:\s*true')


def _emits_declarations(pkg: Path) -> bool:
    """Whether the package writes `.d.ts` files: it publishes types, or one of its own tsconfigs turns them on."""
    try:
        data = json.loads((pkg / "package.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        data = {}
    if isinstance(data, dict) and (data.get("types") or data.get("typings") or '"types"' in json.dumps(data.get("exports", ""))):
        return True
    return any(_EMITS.search(t.read_text(encoding="utf-8", errors="ignore")) for t in pkg.glob("tsconfig*.json"))


def _drop_export_fix(info: TsFileInfo, local: str) -> Optional[dict]:
    """
    Delete the ``export`` keyword, when that keeps the file a module and touches no other name. An overloaded
    function loses it from every signature too: TS needs them all exported or none (TS2383).
    """
    decl = info.decl_nodes.get(local)
    if decl is None:
        return None
    target = decl.parent if decl.type == "variable_declarator" else decl
    if target is None or decl.type == "variable_declarator" and len(target.named_children) != 1:
        return None
    targets = [target, *(d for d in _top_decls(info).get(local, []) if d.type == "function_signature")]
    stmts = [t.parent for t in targets]
    if any(s is None or s.type != "export_statement" or any(c.type == "default" for c in s.children) for s in stmts):
        return None
    root = info.tree_root
    dropped = {s.id for s in stmts}
    others = [c for c in root.children if c.type in ("import_statement", "export_statement") and c.id not in dropped]
    if not others:
        return None  # with no import or export left, TS would read the file as a global script
    edits = [{"start": s.start_byte, "end": t.start_byte, "text": ""} for s, t in zip(stmts, targets)]
    return {"title": f"drop `export` from `{local}`", "edits": sorted(edits, key=lambda e: e["start"]), "sha256": info.digest}


def _as_on_disk(path: Path, top: Path) -> Path:
    """``path``, inside ``top``, with each name below ``top`` spelled as on disk (``SRC`` is ``src`` on macOS)."""
    out = top
    for part in path.relative_to(top).parts:
        names = os.listdir(out)
        out = out / (part if part in names else next((n for n in names if os.path.samefile(out / n, out / part)), part))
    return out


def analyze(root: Path, files: Optional[list[Path]] = None, tool_id: str = "srcly-reach", deadline: float = float("inf")) -> Optional[list[Finding]]:
    """
    Findings for ``root``, or ``None`` when it has no production entry to walk from. A scan of a folder inside a Git
    repository lists what the scan of the repository lists there: the entries, importers and tests outside the folder
    decide what is used inside it.
    """
    root = root.resolve()
    from app.services.analysis import find_repo_root

    repo = find_repo_root(root)
    if repo != root and root.is_dir():
        found = analyze(repo, None, tool_id, deadline)
        if found is None:
            return None
        # The repo scan spells each path as on disk; on a case-insensitive volume the folder can be typed `SRC`.
        folder = _as_on_disk(root, repo)
        keep = {folder / Path(f).resolve().relative_to(root) for f in files} if files is not None else None
        return [f for f in found if folder in Path(f.path).parents and (keep is None or Path(f.path) in keep)]
    files = files if files is not None else walk_source_files(root, TS_EXTENSIONS)
    files = [f for f in files if not _sample_data(_rel(f, root)) and not re.search(r"\.d\.[cm]?ts$", f.name)]
    graph = Graph(root, files, deadline, walk_source_files(root, set(REGION_SCANNERS)))
    prod, tests = find_entries(graph, config_entries(root))
    # Component files alone are no app: a feature folder copied out of its project has lost what its imports resolve by.
    if all(f.suffix in REGION_SCANNERS for f in prod):
        return None
    from_prod = graph.reach(prod)
    from_any = from_prod | graph.reach(tests)
    entries = prod | tests
    # A production entry's exports are its public surface, so are the names it re-exports (named or through
    # `export *`). A test re-exports for tests only: that hides no test-only export.
    exposed = graph.exposed(prod)
    findings: list[Finding] = []
    emits: dict[Path, bool] = {}

    def declares(f: Path) -> bool:
        pkg = next((d for d in f.parents if (d / "package.json").is_file() or d == root), root)
        if pkg not in emits:
            emits[pkg] = _emits_declarations(pkg)
        return emits[pkg]

    def add(path: Path, line: int, end: int, col: int, rule: str, message: str, fix: Optional[dict] = None) -> None:
        findings.append(Finding(str(path), line, end, col, rule, message, "warning", tool_id, fix))

    for f, info in sorted(graph.infos.items()):
        if f not in from_any:
            # No fix in a Nuxt project: a module can load the file by its folder, with nothing in the project that says so.
            fix = None if _nuxt_project(f, graph) else {"title": f"delete {_rel(f, root)}", "delete": True, "sha256": info.digest}
            add(f, 1, 1, 1, "unreachable-file", "No entry imports this file, directly or through other files", fix)
            continue
        if f in entries or f in graph.whole:
            continue
        pinned = None
        for name, local in sorted(info.local_exports.items()):
            if local == "default" and name == "default" or (f, name) in exposed:
                continue
            users = graph.users.get((f, name), set()) - {f}
            passers = graph.passers.get((f, name), set()) - {f}
            line, end, col = _export_line(info, name, local)
            if users:
                # Exports of test helpers (reached only from tests) are for tests.
                if all(u in tests for u in users) and f in from_prod:
                    # Two cases with different actions: the file needs the code, or nothing in production does.
                    # Neither claim when the file binds the name twice: which one a use reads is unknown.
                    used = _own_use(info, local)
                    own = "" if used is None else "; its own file uses it too" if used else "; no production code uses it"
                    add(f, line, end, col, "test-only-export", f"`{name}` is imported only by tests{own}")
                    if used is not None:
                        # A test seam: the file needs it, the export only lets a test reach it. Leave it.
                        findings[-1].confidence = "low" if used else "high"
                        findings[-1].why = "its own file uses it: a test seam" if used else "its own file does not use it either"
                continue
            clause = _export_specifier(info, name) if local in info.import_locals else None
            if clause is not None and not passers:
                # `import { x } from "./a"; export { x }`: the file does not declare `x`, so there is no `export` to drop.
                row = clause.start_point.row + 1
                add(f, row, row, clause.start_point.column + 1, "unused-export", f"`{name}` is in an `export {{ }}` clause here but is never imported from this file: delete it from the clause")
                continue
            # Another public name of the same binding that is used: the code is used, only this name is not (#1030).
            alias = next(
                (k for k, v in sorted(info.local_exports.items()) if v == local and k != name and ((f, k) in exposed or graph.users.get((f, k), set()) - {f})),
                None,
            )
            if passers:
                via = ", ".join(sorted(_rel(p, root) for p in passers))
                add(f, line, end, col, "unused-export", f"`{name}` is re-exported by {via} but never imported")
            elif alias is not None:
                used_as = f"`{name}` is never imported, but its binding is used as `{alias}`"
                if _export_specifier(info, name) is not None:
                    add(f, line, end, col, "unused-export", f"{used_as}: delete it from the `export {{ }}` clause")
                else:
                    add(f, line, end, col, "unused-export", f"{used_as}: drop `export`", _drop_export_fix(info, local) if name == local else None)
            elif _used_in_own_file(info, local):
                if pinned is None:
                    seen = [v for k, v in info.local_exports.items() if (f, k) in exposed or graph.users.get((f, k), set()) - {f}]
                    pinned = _pinned(info, seen) if declares(f) else {}
                if local in pinned:
                    # Another file's declaration output can need this name, so dropping `export` can break the build (TS4058).
                    add(f, line, end, col, "export-used-in-file-only", f"`{name}` is used only in this file, but keep `export`: the type of `{pinned[local]}` uses it, and declaration output can need the name (TS4058)")
                    continue
                if _export_specifier(info, name) is not None:
                    # `export { option as renamed }`: no `export` keyword on a declaration to drop (#686).
                    add(f, line, end, col, "export-used-in-file-only", f"`{name}` is used only in this file: delete it from the `export {{ }}` clause")
                    continue
                fix = _drop_export_fix(info, local) if name == local else None
                add(f, line, end, col, "export-used-in-file-only", f"`{name}` is used only in this file: drop `export`", fix)
            else:
                add(f, line, end, col, "unused-export", f"`{name}` is exported but never used")
    return findings


class ReachabilityTool(Tool):
    rules = RULES

    def __init__(self, root: Path, files: Optional[list[str]] = None) -> None:
        super().__init__(
            id="srcly-reach",
            tool="srcly-reach",
            label="srcly reachability",
            source="srcly defaults",
            root=root,
            extensions=(".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"),
            timeout=timeout_for("srcly-reach"),
        )
        self._files = files

    def signature(self) -> str:
        return f"{super().signature()}|confidence={confidence.signature(self.root)}"

    def check(self):
        deadline = time.monotonic() + self.timeout
        files = [Path(f) for f in self._files] if self._files is not None else walk_source_files(self.root, TS_EXTENSIONS)
        findings = analyze(self.root, files, self.id, deadline)
        if findings is None:
            return [], []
        confidence.tier_reach(findings, self.root)
        for f in findings:
            if f.rule == "unreachable-file" and f.fix is None and f.confidence == "high":
                f.confidence, f.why = "medium", "a Nuxt module can load a file by its folder"
        return findings, [str(f) for f in files]
