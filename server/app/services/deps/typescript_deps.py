"""TypeScript / JavaScript import extraction and module resolution."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Set, Tuple

import tree_sitter_typescript as tstypescript
from tree_sitter import Language, Node, Parser

from app.services.deps.common import DepEdge, ImportBinding, SymbolDef, emit_symbol_edges
from app.services.deps.tsconfig import TsConfigResolver
from app.services.inputs import note
from app.services.typescript.template_regions import REGION_SCANNERS

TS_EXTENSIONS = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"}
_RESOLVE_EXTS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
_JS_TO_TS = {
    ".js": (".ts", ".tsx"),
    ".jsx": (".tsx",),
    ".mjs": (".mts",),
    ".cjs": (".cts",),
}

_TS = Language(tstypescript.language_typescript())
_TSX = Language(tstypescript.language_tsx())
_DECL_KINDS = {
    "function_declaration": "function",
    "generator_function_declaration": "function",
    "class_declaration": "class",
    "abstract_class_declaration": "class",
    "interface_declaration": "type",
    "type_alias_declaration": "type",
    "enum_declaration": "enum",
}


@dataclass
class ImportedName:
    imported: str  # name in the target module ("default" for default imports)
    local: str
    type_only: bool = False


@dataclass
class TsImport:
    source: str
    kind: str  # "static" | "side_effect" | "namespace" | "reexport" | "reexport_ns" | "reexport_all" | "dynamic"
    names: List[ImportedName] = field(default_factory=list)
    type_only: bool = False
    line: int = 0
    lazy: bool = False  # `import()` or `require()` inside a function, or an `import()` not awaited


_FUNCTION_NODES = {"function_declaration", "function_expression", "arrow_function", "method_definition", "function", "generator_function_declaration"}


def _in_type(n: Node) -> bool:
    p = n.parent
    while p is not None:
        if p.type in _TYPE_NODES:
            return True
        p = p.parent
    return False


def _in_function(n: Node) -> bool:
    p = n.parent
    while p is not None:
        if p.type in _FUNCTION_NODES:
            return True
        p = p.parent
    return False


@dataclass
class TsFileInfo:
    path: Path
    imports: List[TsImport] = field(default_factory=list)
    # exported name → local declaration name (for `export { a as b }` and declarations)
    local_exports: Dict[str, str] = field(default_factory=dict)
    # exported name → (source spec, imported name) for `export { a as b } from "x"`
    reexports: Dict[str, Tuple[str, str]] = field(default_factory=dict)
    # `export * from "x"`
    star_reexports: List[str] = field(default_factory=list)
    # local name → (source spec, imported name) of each static import binding ("*" for a namespace)
    import_locals: Dict[str, Tuple[str, str]] = field(default_factory=dict)
    # local names `export { a }` or `export default a` exports, in every namespace they have
    clause_exports: Set[str] = field(default_factory=set)
    declarations: List[SymbolDef] = field(default_factory=list)
    # Top-level declaration nodes, kept for symbol-usage analysis.
    decl_nodes: Dict[str, Node] = field(default_factory=dict)
    tree_root: Optional[Node] = None
    # exported name (bytes) → its first `export { }` specifier node; filled on first use by reachability
    export_specifiers: Optional[Dict[bytes, Node]] = None
    # SHA-256 of the bytes parsed: a fix made from this tree applies only to these bytes.
    digest: str = ""


def _text(n: Optional[Node]) -> str:
    return n.text.decode("utf-8", "replace") if n is not None and n.text is not None else ""


def first_arg(call: Node) -> Optional[Node]:
    """A call's first argument, past any comment before it (`import(/* c */ './x')`, #629)."""
    args = call.child_by_field_name("arguments")
    return next((c for c in args.named_children if c.type != "comment"), None) if args is not None else None


def _string_value(n: Optional[Node]) -> Optional[str]:
    if n is None or n.type not in ("string", "template_string"):
        return None
    raw = _text(n)
    if n.type == "template_string" and "${" in raw:
        return None
    return raw[1:-1] if len(raw) >= 2 else None


def _has_type_keyword(n: Node) -> bool:
    return any(c.type == "type" for c in n.children)


# `from "./x"`, `import "./x"`, `import("./x")`, `require("./x")` and `<script src="./x">`.
_NAMED_MODULE = re.compile(rb"""(?:\bfrom|\bimport|\b(?:import|require)\s*\(|\bsrc\s*=)\s*["'`]([^"'`\n]+)["'`]""")


def _component_code(content: bytes, suffix: str) -> Tuple[bytes, List[TsImport]]:
    """
    The scripts of an Astro, Svelte or Vue file at their own offsets, with the rest blank, and the modules the rest
    names: ``<script src>``, an ``import()`` in the template, a ``<script lang="tsx">``. Those count as whole-file uses.
    """
    code, rest = bytearray(re.sub(rb"[^\n]", b" ", content)), bytearray(content)
    for start, end, kind in REGION_SCANNERS[suffix](content):
        if kind == "body":
            code[start:end] = content[start:end]
            rest[start:end] = b" " * (end - start)
            if end < len(code) and code[end] != 0x0A:
                code[end] = 0x3B  # `;`: two scripts on one line stay two statements
    return bytes(code), [TsImport(source=m.decode("utf-8", "replace"), kind="url") for m in _NAMED_MODULE.findall(bytes(rest))]


def parse_ts_file(path: Path) -> TsFileInfo:
    content = path.read_bytes()
    code, named = _component_code(content, path.suffix) if path.suffix in REGION_SCANNERS else (content, [])
    parser = Parser(_TSX if path.suffix in (".tsx", ".jsx", ".js", ".mjs", ".cjs") else _TS)
    tree = parser.parse(code)
    info = TsFileInfo(path=path, imports=named, tree_root=tree.root_node, digest=hashlib.sha256(content).hexdigest())
    root = tree.root_node

    for stmt in root.children:
        line = stmt.start_point[0] + 1
        if stmt.type == "import_statement":
            _parse_import(stmt, info, line)
        elif stmt.type == "export_statement":
            _parse_export(stmt, info, line)
        else:
            _record_declaration(stmt, info, exported=False)

    # Dynamic import() and require() anywhere in the file.
    stack = [root]
    while stack:
        n = stack.pop()
        if n.type == "call_expression":
            fn = n.child_by_field_name("function")
            args = n.child_by_field_name("arguments")
            is_dynamic = fn is not None and (fn.type == "import" or (fn.type == "identifier" and _text(fn) == "require"))
            if is_dynamic and args is not None:
                first = first_arg(n)
                spec = _string_value(first)
                if spec:
                    # A module-level `await import()` loads while the file loads; one not awaited does not wait.
                    awaited = n.parent is not None and n.parent.type == "await_expression"
                    lazy = _in_function(n) or (fn.type == "import" and not awaited)
                    type_only = _in_type(n)  # `typeof import("./x")`, `import("./x").Foo` in an annotation
                    info.imports.append(TsImport(source=spec, kind="dynamic", line=n.start_point[0] + 1, lazy=lazy, type_only=type_only))
        stack.extend(n.children)
    return info


def _parse_import(stmt: Node, info: TsFileInfo, line: int) -> None:
    spec = _string_value(stmt.child_by_field_name("source"))
    if not spec:
        return
    type_only = _has_type_keyword(stmt)
    clause = next((c for c in stmt.children if c.type == "import_clause"), None)
    if clause is None:
        info.imports.append(TsImport(source=spec, kind="side_effect", line=line))
        return
    imp = TsImport(source=spec, kind="static", type_only=type_only, line=line)
    for c in clause.children:
        if c.type == "identifier":
            imp.names.append(ImportedName("default", _text(c), type_only))
            info.import_locals[_text(c)] = (spec, "default")
        elif c.type == "namespace_import":
            ident = next((x for x in c.children if x.type == "identifier"), None)
            imp.kind = "namespace"
            imp.names.append(ImportedName("*", _text(ident), type_only))
            info.import_locals[_text(ident)] = (spec, "*")
        elif c.type == "named_imports":
            for s in c.children:
                if s.type != "import_specifier":
                    continue
                name = _text(s.child_by_field_name("name"))
                alias = _text(s.child_by_field_name("alias")) or name
                imp.names.append(ImportedName(name, alias, type_only or _has_type_keyword(s)))
                info.import_locals[alias] = (spec, name)
    info.imports.append(imp)


def _parse_export(stmt: Node, info: TsFileInfo, line: int) -> None:
    spec = _string_value(stmt.child_by_field_name("source"))
    type_only = _has_type_keyword(stmt)
    clause = next((c for c in stmt.children if c.type == "export_clause"), None)
    ns_export = next((c for c in stmt.children if c.type == "namespace_export"), None)

    if spec:
        if clause is not None:
            imp = TsImport(source=spec, kind="reexport", type_only=type_only, line=line)
            for s in clause.children:
                if s.type != "export_specifier":
                    continue
                name = _text(s.child_by_field_name("name"))
                alias = _text(s.child_by_field_name("alias")) or name
                imp.names.append(ImportedName(name, alias, type_only or _has_type_keyword(s)))
                info.reexports[alias] = (spec, name)
            info.imports.append(imp)
        elif ns_export is not None:
            ident = next((x for x in ns_export.children if x.type == "identifier"), None)
            info.imports.append(TsImport(source=spec, kind="reexport_ns", names=[ImportedName("*", _text(ident))], line=line))
            info.reexports[_text(ident)] = (spec, "*")
        else:
            info.imports.append(TsImport(source=spec, kind="reexport_all", type_only=type_only, line=line))
            info.star_reexports.append(spec)
        return

    if clause is not None:
        for s in clause.children:
            if s.type == "export_specifier":
                name = _text(s.child_by_field_name("name"))
                alias = _text(s.child_by_field_name("alias")) or name
                info.local_exports[alias] = name
                info.clause_exports.add(name)
        return

    is_default = any(c.type == "default" for c in stmt.children)
    decl = stmt.child_by_field_name("declaration")
    if decl is not None:
        names = _record_declaration(decl, info, exported=True)
        for n in names:
            info.local_exports["default" if is_default else n] = n
        if is_default and not names:
            info.local_exports["default"] = "default"
    elif is_default:
        value = stmt.child_by_field_name("value")
        local = _text(value) if value is not None and value.type == "identifier" else "default"
        info.local_exports["default"] = local
        if local != "default":
            info.clause_exports.add(local)
        if local == "default":
            info.declarations.append(SymbolDef("default", "value", line, exported=True))


def _record_declaration(node: Node, info: TsFileInfo, exported: bool) -> List[str]:
    line = node.start_point[0] + 1
    names: List[str] = []
    if node.type in _DECL_KINDS:
        name = _text(node.child_by_field_name("name"))
        if name:
            names.append(name)
            info.declarations.append(SymbolDef(name, _DECL_KINDS[node.type], line, exported))
            info.decl_nodes[name] = node
    elif node.type in ("lexical_declaration", "variable_declaration"):
        for d in node.named_children:
            if d.type != "variable_declarator":
                continue
            name_node = d.child_by_field_name("name")
            if name_node is None:
                continue
            if name_node.type != "identifier":
                # `const { a, b } = x`: each bound name is a top-level variable.
                for name in pattern_names(name_node):
                    names.append(name)
                    info.declarations.append(SymbolDef(name, "variable", d.start_point[0] + 1, exported))
                continue
            value = d.child_by_field_name("value")
            kind = "function" if value is not None and value.type in ("arrow_function", "function_expression", "function") else "variable"
            name = _text(name_node)
            names.append(name)
            info.declarations.append(SymbolDef(name, kind, d.start_point[0] + 1, exported))
            info.decl_nodes[name] = d
    return names


def pattern_names(pattern: Node) -> Iterator[str]:
    """Every bound identifier in a destructuring pattern."""
    stack = [pattern]
    while stack:
        node = stack.pop()
        t = node.type
        if t in ("identifier", "shorthand_property_identifier_pattern"):
            yield _text(node)
        elif t == "pair_pattern":
            v = node.child_by_field_name("value")
            if v is not None:
                stack.append(v)
        elif t in ("object_assignment_pattern", "assignment_pattern"):
            left = node.child_by_field_name("left")
            if left is not None:
                stack.append(left)
        elif t in ("object_pattern", "array_pattern", "rest_pattern"):
            stack.extend(node.named_children)


class TsModuleResolver:
    """Resolve module specifiers to files inside the analysed root."""

    def __init__(self, root: Path, files: Set[Path]):
        self.root = root.resolve()
        self.files = files
        from app.services.analysis import find_repo_root

        # A scan of a subfolder still has the tsconfig and the package.json above it, up to the Git root.
        self.top = find_repo_root(self.root)
        self.tsconfigs = TsConfigResolver(stop_at=self.top)
        self.packages = self._package_dirs()
        """
        Every folder under the root with a ``package.json``, also one that holds no source (a package built from a
        shared ``src/``), and each folder above the root up to the Git root that has one.
        """
        self.workspace = self._workspace_packages()
        self._ws_root, self._globs = self._workspace_globs()
        self._built: Dict[Path, Dict[str, Path]] = {}
        self._manifests: Dict[Path, dict] = {}
        self._modules: Dict[Path, Optional[Path]] = {}

    def _package_dirs(self) -> Set[Path]:
        from app.services.deps.common import walk_source_files

        out = {f.parent for f in walk_source_files(self.root, {".json"}) if f.name == "package.json"}
        for d in {f.parent for f in self.files}:
            cur = d
            while True:
                if (cur / "package.json").is_file():
                    out.add(cur)
                if cur == self.top or cur.parent == cur:
                    break
                cur = cur.parent
        return out

    def _member(self, path: Path) -> bool:
        """
        Whether the package holding ``path`` is in the workspace, so a package manager links its imports of
        sibling packages to their source. A folder outside the workspace globs (an example that installs the
        published version) gets the published package. With no workspace definition, every package counts.
        """
        if self._globs is None:
            return True
        holder = next((p for p in [path, *path.parents] if p in self.packages), None)
        if holder is None or holder == self._ws_root:
            return True
        try:
            rel = holder.relative_to(self._ws_root).as_posix()
        except ValueError:
            return True
        hits = [not g.startswith("!") for g in self._globs if fnmatch.fnmatchcase(rel, g.lstrip("!").rstrip("/"))]
        return bool(hits) and hits[-1]

    def _workspace_globs(self) -> Tuple[Optional[Path], Optional[List[str]]]:
        """The workspace root and its member globs, from ``pnpm-workspace.yaml`` or ``package.json`` ``workspaces``."""
        for d in [self.root, *self.root.parents]:
            yaml = d / "pnpm-workspace.yaml"
            note(yaml)
            if yaml.is_file():
                globs: List[str] = []
                inside = False
                for line in yaml.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not line.strip() or line.lstrip().startswith("#"):
                        continue
                    if not line[:1].isspace():
                        inside = line.split(":", 1)[0].strip() == "packages"
                    elif inside and line.strip().startswith("-"):
                        globs.append(line.strip()[1:].strip().strip("'\""))
                return d, globs
            ws = _package_json(d).get("workspaces")
            if isinstance(ws, dict):
                ws = ws.get("packages")
            if isinstance(ws, list):
                return d, [g for g in ws if isinstance(g, str)]
            if (d / ".git").exists():
                break
        return None, None

    def _workspace_packages(self) -> Dict[str, Path]:
        out: Dict[str, Path] = {}
        for d in sorted(self.packages):
            name = _package_json(d).get("name")
            if isinstance(name, str) and name:
                out[name] = d
        return out

    def _try_module(self, candidate: Path) -> Optional[Path]:
        # Many imports name the same candidate; each `resolve` costs an `lstat` per path part.
        if candidate not in self._modules:
            self._modules[candidate] = self._find_module(candidate)
        return self._modules[candidate]

    def _find_module(self, candidate: Path) -> Optional[Path]:
        try:
            p = candidate.resolve()
        except OSError:
            return None
        if p in self.files:
            return p
        if not p.name:  # a filesystem root (`//` in a script): no file or suffix to try
            return None
        if p.suffix in _JS_TO_TS:
            for ext in _JS_TO_TS[p.suffix]:
                q = p.with_suffix(ext)
                if q in self.files:
                    return q
        for ext in _RESOLVE_EXTS:
            q = p.with_name(p.name + ext)
            if q in self.files:
                return q
        for ext in _RESOLVE_EXTS:
            q = p / f"index{ext}"
            if q in self.files:
                return q
        return None

    def verbatim(self, file: Path) -> bool:
        """Whether the config over ``file`` keeps every import but ``import type`` (``verbatimModuleSyntax``)."""
        return any(cfg.verbatim for cfg in self.tsconfigs.for_dir(file.parent))

    def resolve(self, spec: str, from_file: Path) -> Optional[Path]:
        if spec.startswith("."):
            return self._try_module(from_file.parent / spec)
        for cfg in self.tsconfigs.for_dir(from_file.parent):
            for cand in cfg.candidates(spec):
                hit = self._try_module(cand)
                if hit is not None:
                    return hit
        member = self._member(from_file)
        for name in sorted(self.workspace, key=len, reverse=True):
            if member and (spec == name or spec.startswith(name + "/")) and self._member(self.workspace[name]):
                pkg = self.workspace[name]
                rest = spec[len(name) + 1 :]
                hits = self.package_files(pkg, rest or ".")
                if hits:
                    return hits[0]
                tries = [pkg / rest, pkg / "src" / rest] if rest else [pkg / "src" / "index", pkg / "index"]
                for t in tries:
                    hit = self._try_module(t)
                    if hit is not None:
                        return hit
        return None

    # -- package entries ---------------------------------------------------------
    #
    # A package's `exports`, `main` and `bin` often name build output (`./dist/core.js`), not source.
    # The build config says which source file each output comes from: an entry object maps an output
    # name to a source file (tsup's `entry: { core: "src/charts/registry.ts" }`, here or in a JSON file
    # the config imports). Without one, `dist/x.js` and `dist/esm/x.js` are taken to come from `src/x.ts`, else from `x.ts`.

    def package_entries(self, pkg: Path) -> Set[Path]:
        """Every source file that the package in ``pkg`` publishes: its ``exports``, ``main``, ``module``, ``source``, ``types`` and ``bin``."""
        data = self._package_json(pkg)
        values: List[str] = []
        for key in ("main", "module", "source", "types", "typings", "bin", "exports"):
            _strings(data.get(key), values)
        _strings(tshy_exports(data), values)  # a package that was never built has no `exports` yet
        return {hit for v in values for hit in self.output_source(pkg, v)}

    def package_files(self, pkg: Path, subpath: str = ".") -> List[Path]:
        """The source files behind ``subpath`` of the package in ``pkg``: ``"."`` for ``import "pkg"``, ``"core"`` for ``"pkg/core"``."""
        data = self._package_json(pkg)
        values: List[str] = []
        if subpath == ".":
            _strings(data.get("source"), values)
        exports = data.get("exports")
        if exports is not None and not (isinstance(exports, dict) and any(k.startswith(".") for k in exports)):
            exports = {".": exports}  # a string, a list or bare conditions: the root entry
        key = "." if subpath == "." else "./" + subpath
        if isinstance(exports, dict):
            if key in exports:
                _strings(exports[key], values)
            else:
                for pattern, target in exports.items():
                    if pattern.count("*") == 1 and fnmatch.fnmatchcase(key, pattern):
                        head, tail = pattern.split("*")
                        star = key[len(head) : len(key) - len(tail)]
                        values += [v.replace("*", star) for v in _strings(target, [])]
        if subpath == ".":
            for k in ("module", "main", "types", "typings"):
                _strings(data.get(k), values)
        out: List[Path] = []
        for v in values:
            out += [hit for hit in self.output_source(pkg, v) if hit not in out]
        return out

    def output_source(self, pkg: Path, value: str) -> List[Path]:
        """The source files behind one path of ``pkg``'s ``package.json`` (``./dist/charts/*.js`` may name several)."""
        rel = value[2:] if value.startswith("./") else value.lstrip("/")
        if "*" not in rel:
            hit = self._try_module(pkg / _DTS.sub("", rel))
            if hit is not None:
                return [hit]
        name = _OUTPUT_EXT.sub("", rel)
        if name == rel and not rel.endswith("*"):
            return []  # not a script (`./dist/style.css`, `./package.json`)
        parts = name.split("/")
        built = self._build_entries(pkg)
        # The longest tail of the path that an entry object names: `dist/cli/x` is output `x` of a config with `outDir: "dist/cli"`.
        for i in range(len(parts)):
            tail = "/".join(parts[i:])
            hits = sorted({src for out, src in built.items() if fnmatch.fnmatchcase(out, tail)})
            if hits:
                return hits
        for folder in tshy_outputs(self._package_json(pkg)):
            if name.startswith(folder + "/") and (hits := self._under_src(pkg, name[len(folder) + 1 :])):
                return hits
        if len(parts) < 2:
            return []
        hits = self._under_src(pkg, "/".join(parts[1:]))
        if hits:
            return hits
        # Declarations mirror the source tree from the compiler's root, which can sit above the package:
        # `dist/types/src/runtime/host.d.ts` of `packages/runtime` comes from `<repo>/src/runtime/host.ts`.
        above = [a for a in pkg.parents if a == self.root or self.root in a.parents]
        for i in range(1, len(parts) - 1):
            tail = "/".join(parts[i:])
            for base in (pkg, *above):
                hit = self._try_module(base / tail)
                if hit is not None:
                    return [hit]
        # A build that writes one folder per module format: `dist/esm/utils.js` and `dist/cjs/utils.js` come from `src/utils.ts`.
        for i in range(2, len(parts)):
            if parts[i - 1] not in _FORMAT_DIRS:
                break
            hits = self._under_src(pkg, "/".join(parts[i:]))
            if hits:
                return hits
        # A package with no `src/`: `dist/cjs/index.js` of `tldts-core` comes from its `index.ts`.
        if "*" not in name and _FORMAT_DIRS.issuperset(parts[1:-1]) and (hit := self._try_module(pkg / parts[-1])) is not None:
            return [hit]
        return []

    def _under_src(self, pkg: Path, tail: str) -> List[Path]:
        """The files of ``pkg``'s ``src/`` that an output path without its extension names (``core``, ``charts/*``)."""
        src = pkg / "src"
        if "*" in tail:
            return sorted(f for f in self.files if src in f.parents and fnmatch.fnmatchcase(_OUTPUT_EXT.sub("", f.relative_to(src).as_posix()), tail))
        hit = self._try_module(src / tail)
        return [] if hit is None else [hit]

    def _package_json(self, pkg: Path) -> dict:
        if pkg not in self._manifests:
            self._manifests[pkg] = _package_json(pkg)
        return self._manifests[pkg]

    def _build_entries(self, pkg: Path) -> Dict[str, Path]:
        """Output name -> source file, from the entry objects of ``pkg``'s ``*.config.*`` files and the JSON files they import."""
        if pkg in self._built:
            return self._built[pkg]
        out: Dict[str, Path] = {}
        for text in config_texts(pkg):
            for m in _ENTRY_PAIR.finditer(text):
                key = (m.group(1) or m.group(2)).removeprefix("./")
                hit = self._try_module(pkg / m.group(3))
                if hit is not None:
                    out.setdefault(_OUTPUT_EXT.sub("", key), hit)
        self._built[pkg] = out
        return out


_DTS = re.compile(r"\.d\.[cm]?ts$")
_OUTPUT_EXT = re.compile(r"(\.d)?\.[cm]?[jt]sx?$")
# Output folders that name a module format or a build variant, not a source folder. A name that can also be an entry
# of its own (`dist/core/index.js`, `dist/node/index.js`) stays out: without it, that path would name `src/index.ts`.
_FORMAT_DIRS = frozenset("esm esm5 es es6 cjs commonjs umd module modern legacy lib types dts development production".split())
# `name: "src/x.ts"` or `"name": "./src/x.ts"`: one output of an entry object.
_ENTRY_PAIR = re.compile(r"""(?:["']([^"'\n]+)["']|([\w$-]+))\s*:\s*["'`]([^"'`\s]+\.[cm]?[jt]sx?)["'`]""")
_JSON_IMPORT = re.compile(r"""(?:from|require\()\s*["'](\.{1,2}/[^"']+\.json)["']""")


def config_texts(pkg: Path) -> List[str]:
    """The text of each ``*.config.*`` script in ``pkg`` and of each JSON file it imports (``import { entries } from "./entries.json"``)."""
    out: List[str] = []
    for cfg in sorted(pkg.glob("*.config.*")):
        if cfg.suffix not in _RESOLVE_EXTS or not cfg.is_file():
            continue
        note(cfg)
        try:
            text = cfg.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        out.append(text)
        for spec in _JSON_IMPORT.findall(text):
            note(cfg.parent / spec)
            try:
                out.append((cfg.parent / spec).read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
    return out


def _package_json(pkg: Path) -> dict:
    note(pkg / "package.json")
    try:
        data = json.loads((pkg / "package.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - a broken package.json names no entry
        return {}
    return data if isinstance(data, dict) else {}


def _strings(v, out: List[str]) -> List[str]:
    """Every string in a ``package.json`` value (conditions and ``bin`` maps nest)."""
    if isinstance(v, str):
        out.append(v)
    elif isinstance(v, dict):
        for x in v.values():
            _strings(x, out)
    elif isinstance(v, list):
        for x in v:
            _strings(x, out)
    return out


def tshy_exports(manifest: dict):
    """``tshy.exports``: the source file of each entry, which tshy turns into ``exports`` when it builds."""
    tshy = manifest.get("tshy")
    return tshy.get("exports") if isinstance(tshy, dict) else None


def tshy_outputs(manifest: dict) -> List[str]:
    """The folders tshy writes from ``src/``, one for each dialect, with no tsconfig to say so."""
    tshy = manifest.get("tshy")
    if not isinstance(tshy, dict):
        return []
    extra = [d for key in ("esmDialects", "commonjsDialects") for d in tshy.get(key) or [] if isinstance(d, str)]
    return [f"dist/{d}" for d in ("esm", "commonjs", *extra)]


def external_package(spec: str) -> str:
    if spec.startswith("node:"):
        return "node"
    parts = spec.split("/")
    if spec.startswith("@") and len(parts) > 1:
        return f"{parts[0]}/{parts[1]}"
    return parts[0]


def _is_external_spec(spec: str) -> bool:
    return not (spec.startswith(".") or spec.startswith("/"))


def _type_split(decls: List[SymbolDef]) -> Set[str]:
    kinds: Dict[str, Set[str]] = {}
    for d in decls:
        kinds.setdefault(d.name, set()).add(d.kind)
    # A class or an enum is a type and a value at once: an interface of its name merges into it.
    return {n for n, k in kinds.items() if "type" in k and k & {"variable", "function", "value"} and not k & {"class", "enum"}}


class TsProgram:
    """Every TS/JS file of a root parsed once, with module resolution and re-export passing."""

    def __init__(self, root: Path, files: List[Path]):
        self.root = root
        self.files = set(files)
        self.infos: Dict[Path, TsFileInfo] = {}
        for f in files:
            try:
                self.infos[f] = parse_ts_file(f)
            except Exception as e:  # pragma: no cover - parse failures are skipped
                print(f"[deps] failed to parse {f}: {e}", file=sys.stderr)
        self.resolver = TsModuleResolver(root, self.files)
        self._resolved: Dict[Tuple[Path, str], Optional[Path]] = {}
        self.declared: Dict[Path, Set[str]] = {f: {d.name for d in i.declarations} for f, i in self.infos.items()}
        # Names a file declares twice, once as a type only (interface, type alias) and once as a value only
        # (variable, function): `export const A = B; export type A = B`. They are two symbols; see type_split.
        self.type_split: Dict[Path, Set[str]] = {f: _type_split(i.declarations) for f, i in self.infos.items()}

    def exported_as(self, file: Path, name: str, type_ns: bool) -> bool:
        """Whether a split name (see type_split) is public in the type or the value namespace."""
        info = self.infos.get(file)
        if info is None:
            return False
        if name in info.clause_exports:
            return True
        return any(d.name == name and d.exported and (d.kind == "type") == type_ns for d in info.declarations)

    def resolve(self, spec: str, from_file: Path) -> Optional[Path]:
        key = (from_file.parent, spec) if not spec.startswith(".") else (from_file, spec)
        if key not in self._resolved:
            self._resolved[key] = self.resolver.resolve(spec, from_file)
        return self._resolved[key]

    def find_definer(self, file: Path, name: str, depth: int = 0, seen: Optional[Set[Tuple[Path, str]]] = None) -> Tuple[Path, str]:
        """Follow re-exports until the file that declares `name`."""
        seen = seen or set()
        if depth > 12 or (file, name) in seen or name in ("*",):
            return file, name
        seen.add((file, name))
        info = self.infos.get(file)
        if info is None:
            return file, name
        if name in info.local_exports:
            local = info.local_exports[name]
            # `import { A } from "./a"; export { A }`: the export names an import, so A lives in ./a.
            src = info.import_locals.get(local)
            if src is not None and local not in self.declared.get(file, set()) and src[1] != "*":
                target = self.resolve(src[0], file)
                if target is not None and target != file:
                    return self.find_definer(target, src[1], depth + 1, seen)
            return file, local
        if name in info.reexports:
            spec, imported = info.reexports[name]
            target = self.resolve(spec, file)
            if target is not None and imported != "*":
                return self.find_definer(target, imported, depth + 1, seen)
            return file, name
        for spec in info.star_reexports:
            target = self.resolve(spec, file)
            if target is None:
                continue
            t_file, t_name = self.find_definer(target, name, depth + 1, seen)
            t_info = self.infos.get(t_file)
            if t_info is not None and (t_name in t_info.local_exports.values() or t_name in t_info.local_exports):
                return t_file, t_name
        return file, name

    def bindings_for(self, f: Path) -> Dict[str, ImportBinding]:
        """The local names a file's static, default and namespace imports bind, to their defining file and symbol."""
        info = self.infos.get(f)
        bindings: Dict[str, ImportBinding] = {}
        if info is None:
            return bindings
        for imp in info.imports:
            target = self.resolve(imp.source, f)
            if target is None or target == f:
                continue
            if imp.kind == "static" and imp.names:
                for n in imp.names:
                    d_file, d_local = self.find_definer(target, n.imported)
                    bindings[n.local] = ImportBinding(
                        target_file=d_file,
                        target_symbol=d_local,
                        display=n.imported,
                        type_only=imp.type_only or n.type_only,
                        via_barrel=d_file != target,
                        through=target if d_file != target else None,
                        line=imp.line,
                        spec=imp.source,
                    )
            elif imp.kind == "namespace" and imp.names:
                bindings[imp.names[0].local] = ImportBinding(
                    target_file=target, target_symbol=None, display="*", type_only=imp.type_only, namespace=True, line=imp.line, spec=imp.source
                )
        return bindings


def build_ts_edges(
    root: Path, files: List[Path], unresolved: Optional[List[DepEdge]] = None
) -> Tuple[List[DepEdge], Dict[Path, TsFileInfo]]:
    """
    Parse TS/JS files and return importer → imported edges (barrels passed through).

    An import whose names are used only in type positions (`x: Foo`, `typeof foo`) is a type edge, as
    with the `type` keyword: TypeScript and bundlers drop it from the output. Under `verbatimModuleSyntax`
    (or `preserveValueImports`) only `import type` is dropped: `import { type X } from "./a"` still loads
    `./a`, so it is a value edge to that module. A relative or absolute
    import that resolves to no file goes to ``unresolved`` (``target`` is the specifier), when given.
    """
    program = TsProgram(root, files)
    infos = program.infos
    resolve = program.resolve
    find_definer = program.find_definer
    declared = program.declared
    edges: List[DepEdge] = []
    for f, info in infos.items():
        bindings = program.bindings_for(f)
        locals_ = set(info.import_locals)
        usages, value_used = collect_ts_usages(info, locals_) if locals_ else ({}, set())
        verbatim = program.resolver.verbatim(f)
        # Under verbatimModuleSyntax a name with no `type` keyword is kept, however it is used.
        type_used = set() if verbatim else {local for refs in usages.values() for local, _ in refs} - value_used
        for local in type_used & set(bindings):
            bindings[local].type_only = True

        def types_only(imp: TsImport) -> bool:
            if verbatim:
                return imp.type_only
            return imp.type_only or (bool(imp.names) and all(n.type_only or n.local in type_used for n in imp.names))

        for imp in info.imports:
            target = resolve(imp.source, f)
            if target is None:
                if _is_external_spec(imp.source):
                    edges.append(
                        DepEdge(
                            source=f,
                            target=external_package(imp.source),
                            symbols=[n.imported for n in imp.names],
                            type_only=types_only(imp),
                            line=imp.line,
                            spec=imp.source,
                        )
                    )
                elif unresolved is not None:
                    unresolved.append(DepEdge(source=f, target=imp.source, type_only=types_only(imp), line=imp.line, spec=imp.source))
                continue
            if target == f:
                continue
            if verbatim and not imp.type_only and imp.names and all(n.type_only for n in imp.names):
                # `import { type X } from "./a"` / `export { type X } from "./a"`: emitted as `import {} from "./a"`,
                # which loads the module though every name is erased.
                edges.append(DepEdge(source=f, target=target, symbols=[], type_only=False, line=imp.line, spec=imp.source))
            if imp.kind in ("static", "namespace") and imp.names:
                continue  # bound above
            if imp.kind == "reexport" and imp.names:
                # A barrel depends on what it re-exports (file level).
                by_definer: Dict[Path, List[ImportedName]] = {}
                for n in imp.names:
                    d_file, _d_name = find_definer(target, n.imported)
                    by_definer.setdefault(d_file, []).append(n)
                for d_file, names in by_definer.items():
                    if d_file != f:
                        edges.append(
                            DepEdge(
                                source=f,
                                target=d_file,
                                symbols=[n.imported for n in names],
                                type_only=imp.type_only or all(n.type_only for n in names),
                                via_barrel=d_file != target,
                                through=[target] if d_file != target else [],
                                line=imp.line,
                                spec=imp.source,
                            )
                        )
            else:
                edges.append(
                    DepEdge(source=f, target=target, symbols=[n.imported for n in imp.names], type_only=imp.type_only, line=imp.line, spec=imp.source, lazy=imp.lazy)
                )
        if bindings:
            edges.extend(emit_symbol_edges(f, bindings, usages, declared))
    return edges, infos


_USAGE_SKIP = {"import_statement"}
# Nodes whose whole subtree is a type: a name used only under one of them is erased from the output.
_TYPE_NODES = {
    "type_annotation",
    "type_arguments",
    "type_parameters",
    "type_query",
    "nested_type_identifier",
    "interface_declaration",
    "type_alias_declaration",
    "ambient_declaration",
    "implements_clause",
    "extends_type_clause",
    "type_predicate_annotation",
    "asserts_annotation",
    "opting_type_annotation",
    "omitting_type_annotation",
}


def collect_ts_usages(
    info: TsFileInfo, locals_: Set[str]
) -> Tuple[Dict[Optional[str], Set[Tuple[str, Optional[str]]]], Set[str]]:
    """
    Per top-level declaration, the imported locals (and `ns.attr` pairs) it references; and the locals
    referenced at least once outside a type position.
    """
    usages: Dict[Optional[str], Set[Tuple[str, Optional[str]]]] = {}
    value_used: Set[str] = set()
    decl_ids = {n.id: name for name, n in info.decl_nodes.items()}

    def walk(n: Node, user: Optional[str]) -> None:
        stack = [(n, user, False)]
        while stack:
            node, who, in_type = stack.pop()
            if node.id in decl_ids and node is not n:
                who = decl_ids[node.id]
            if node.type in _USAGE_SKIP:
                continue
            t = node.type
            # `export type { A }` and `export { type A }` name A as a type: TypeScript erases them.
            in_type = in_type or t in _TYPE_NODES or (t in ("export_statement", "export_specifier") and _has_type_keyword(node))
            if t in ("member_expression", "nested_type_identifier"):
                obj = node.child_by_field_name("object") if t == "member_expression" else node.child_by_field_name("module")
                prop = node.child_by_field_name("property") if t == "member_expression" else node.child_by_field_name("name")
                if obj is not None and obj.type == "identifier" and _text(obj) in locals_:
                    usages.setdefault(who, set()).add((_text(obj), _text(prop) or None))
                    if not in_type:
                        value_used.add(_text(obj))
                    if prop is not None:
                        continue
            elif t in ("identifier", "type_identifier", "shorthand_property_identifier"):
                name = _text(node)
                if name in locals_:
                    usages.setdefault(who, set()).add((name, None))
                    if not in_type and t != "type_identifier":
                        value_used.add(name)
                continue
            for c in node.children:
                stack.append((c, who, in_type))

    if info.tree_root is not None:
        for stmt in info.tree_root.children:
            if stmt.type == "import_statement":
                continue
            if stmt.type == "export_statement" and stmt.child_by_field_name("source") is not None:
                continue
            who = decl_ids.get(stmt.id)
            walk(stmt, who)
    return usages, value_used
