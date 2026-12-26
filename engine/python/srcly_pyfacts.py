#!/usr/bin/env python3
"""
Python evidence for srcly's data-flow engine.

Reads a Python source tree with ``ast``, checks it with mypy's build API, and
prints one JSON document on stdout:

- ``elements`` / ``relations``: ProgramElement and ProgramRelation facts in the
  engine's vocabulary (``engine/src/analysis/scope-seam.ts``). Relations point
  the way a value moves: ``from`` is the value, ``to`` is what it reaches.
- ``expressions``: per file, the expressions a selection may name, with their
  checked types (``ty``) and where each type came from (``ts``: ``mypy`` or
  ``annotation``).
- ``scopes``: per file, every function and class, for the frames the anchor graph draws.
- ``callSites``: per function, its first-party call sites and whether it also
  escapes as a value (R7: a cross-call is followed only with one call site).
- ``routes``: FastAPI and Flask handlers.

The engine loads it behind the same fact index the TypeScript collector fills
(``engine/src/srcly/python/``). Only the standard library is needed to parse;
mypy supplies the checked types and call targets. ``--probe`` reports the
interpreter and whether mypy imports, so the engine can name why it cannot run.

Exit codes: 0 ok, 2 usage, 3 mypy is not importable.
"""

from __future__ import annotations

import argparse
import ast
import builtins
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

SKIP_DIRS = {
    "node_modules", "__pycache__", "site-packages", "dist", "build", "venv", "env",
    ".venv", ".git", ".tox", ".nox", ".mypy_cache", ".pytest_cache", ".ruff_cache",
}
TEST_DIRS = {"tests", "test", "testing"}
# Framework classes a route-registering router is built from, or derives from.
ROUTER_CLASSES = ("APIRouter", "FastAPI", "Flask", "Blueprint")
HTTP_METHODS = {"get", "post", "put", "delete", "patch", "options", "head"}
EXPRESSION_KINDS = (ast.Name, ast.Attribute, ast.Call, ast.Subscript, ast.BoolOp, ast.IfExp, ast.Await, ast.arg)

# Recognised boundaries, by the checked fullname of the callee (or the import-resolved
# dotted name when the checker has none). Matched exactly, then by prefix ending in ".".
# The value is (element kind, label, attributes). The engine derives origin and terminal
# roles and the boundary from the kind (engine/src/analysis/evidence-slice-normalization.ts):
# environment-input, process-input (`name` stdin or argv), file-input, fetch-input and
# external-read are origins; stdout, exit-status, file-write, http-response and
# external-effect are terminals.
Recognition = tuple[str, str, dict[str, Any]]
# What library code does (an origin, a terminal) is data: the engine's library model rows
# (`engine/models/*.json`; docs/intent/dataflow-library-models/plan.md), read once with `--models`.
# A row names a mypy fullname by `module` and `name` or `Type.member` (a trailing `*` is a prefix);
# its `role` names the element it makes, its `note` the element's label.
ROLE_ELEMENTS: dict[str, tuple[str, dict[str, Any]]] = {
    "stdin": ("process-input", {"name": "stdin"}),
    "argument": ("process-input", {"name": "argv"}),
    "request": ("parameter", {"originRole": "request", "name": "request"}),
}


# A `passes-through` row's note, its key, and the arguments whose value reaches the result (None: every one).
PassesThrough = tuple[str, str, "set[int] | None"]


def passed_arguments(flows: list[str]) -> set[int] | None:
    """`Argument[0] -> ReturnValue`: only argument 0 reaches the result. `Argument[0..] -> ReturnValue`: every argument does."""
    named = [found.group(1) for flow in flows if (found := re.fullmatch(r"Argument\[(\d+(?:\.\.)?)\] -> ReturnValue", flow))]
    return None if not named or any(item.endswith("..") for item in named) else {int(item) for item in named}


class LibraryModels:
    """Python's library model rows, found by fullname: an exact row first, then the longest prefix."""

    def __init__(self) -> None:
        self.exact: dict[str, tuple[str, Recognition]] = {}
        self.prefixes: list[tuple[str, str, Recognition]] = []
        # `passes-through` rows: library code whose result derives from its receiver and arguments, by fullname (or prefix): its note, its row key and the arguments that reach the result.
        self.through: dict[str, PassesThrough] = {}
        self.through_prefixes: list[tuple[str, PassesThrough]] = []

    def load(self, files: list[Path]) -> None:
        for file in files:
            for row in json.loads(file.read_text(encoding="utf-8")).get("rows", []):
                if row.get("language") != "py":
                    continue
                path = row.get("name") or row.get("member")
                key = f"{row['module']}.{path}"
                if row.get("model") == "passes-through":
                    note = (row.get("note") or "its result derives from what it is given", f"{row['module']}#{path}", passed_arguments(row.get("flows", [])))
                    if key.endswith("*"):
                        self.through_prefixes.append((key[:-1], note))
                    else:
                        self.through[key] = note
                    continue
                if row.get("model") not in ("origin", "terminal"):
                    continue
                kind, attributes = ROLE_ELEMENTS.get(row["role"], (row["role"], {}))
                found = (row["model"], (kind, row.get("note") or kind, {**attributes, "libraryModel": f"{row['module']}#{path}"}))
                if key.endswith("*"):
                    self.prefixes.append((key[:-1], *found))
                else:
                    self.exact[key] = found
        self.prefixes.sort(key=lambda item: -len(item[0]))

    def find(self, name: str | None, models: tuple[str, ...]) -> Recognition | None:
        if not name:
            return None
        hit = self.exact.get(name)
        if hit is not None and hit[0] in models:
            return hit[1]
        return next((recognition for prefix, model, recognition in self.prefixes if model in models and name.startswith(prefix)), None)

    def call(self, name: str | None) -> Recognition | None:
        """A call that is an origin or a terminal: `os.getenv(...)`, `print(...)`."""
        return self.find(name, ("origin", "terminal"))

    def read(self, name: str | None) -> Recognition | None:
        """A read that is an origin: `os.environ`, `sys.argv`, Flask's `request`."""
        return self.find(name, ("origin",))

    def passes(self, name: str | None) -> PassesThrough | None:
        """The note, key and passed arguments of a `passes-through` row: `asyncio.gather`, Flask's `request.args.get`."""
        if not name:
            return None
        return self.through.get(name) or next((note for prefix, note in self.through_prefixes if name.startswith(prefix)), None)


MODELS = LibraryModels()


def builtin_model_files() -> list[Path]:
    """The engine's built-in row files when none are passed: `models/` beside this helper in a bundle, `engine/models/` in a checkout."""
    here = Path(__file__).resolve().parent
    folder = next((candidate for candidate in (here / "models", here.parent / "models") if candidate.is_dir()), None)
    return sorted(path for path in folder.glob("*.json") if not path.name.endswith(".schema.json")) if folder else []


FASTAPI_PARAM_FUNCS = {"Query": "query", "Path": "path", "Body": "body", "Header": "header", "Cookie": "cookie", "Form": "form", "File": "file", "Depends": "dependency", "Security": "dependency"}
# Origins whose call sends its arguments out first (a network request, a database query, a command): the arguments end there.
SENDING_ORIGINS = {"fetch-input", "external-read"}
FASTAPI_REQUEST_TYPES = {"Request", "WebSocket", "HTTPConnection"}
FASTAPI_RUNTIME_TYPES = {"Response", "BackgroundTasks"}
# Decorators that wrap a function without registering it anywhere: a function they decorate is not entered from outside.
WRAPPER_DECORATORS = {
    "builtins.staticmethod", "builtins.classmethod", "builtins.property", "functools.cache", "functools.lru_cache", "functools.wraps",
    "functools.cached_property", "functools.singledispatch", "abc.abstractmethod", "typing.overload", "typing.override", "typing_extensions.override",
    "contextlib.contextmanager", "contextlib.asynccontextmanager", "dataclasses.dataclass",
}
MODEL_BASES = {"BaseModel", "pydantic.BaseModel", "pydantic.main.BaseModel", "SQLModel", "TypedDict", "NamedTuple"}
# Methods of a built-in type or a standard container protocol, by mypy's names: the language's own.
LANGUAGE_OWN = ("builtins.", "typing.", "collections.abc.", "_collections_abc.")
# A settings model reads each of its fields from the environment (pydantic-settings).
LITERAL_TYPES = {"typing.Literal", "typing_extensions.Literal"}
SETTINGS_BASES = {"pydantic_settings.BaseSettings", "pydantic_settings.main.BaseSettings", "pydantic.BaseSettings", "pydantic.env_settings.BaseSettings"}
# Calls on a model class's manager that set its fields by keyword: `Article.objects.create(title=…)` (Django).
MODEL_KEYWORD_CALLS = {"objects.create", "objects.get_or_create"}
# Manager calls that return one instance of their model: `article = Article.objects.get(pk=pk)` names an Article.
MODEL_INSTANCE_CALLS = {"objects.get", "objects.create", "objects.first", "objects.last", "objects.latest", "objects.earliest"}
# A query result's methods (`.scalars()`, `.all()`) read the rows a database origin row returned, by the origin row's package.
QUERY_RESULT_PACKAGES = ("sqlalchemy", "sqlmodel", "sqlite3")
QUERY_RESULT_METHODS = {"scalars", "scalar", "scalar_one", "scalar_one_or_none", "all", "first", "one", "one_or_none",
                        "fetchall", "fetchone", "fetchmany", "unique", "mappings", "tuples", "partitions"}
# Terminal kinds that send what they are given (the receiver too): a field written on it before goes with it.
SENDING_TERMINALS = {"external-effect", "file-write", "stdout", "http-response"}

# Library calls that call a function they are given with the arguments after it, by mypy's name: the index of the
# function argument, and what the call returns. `partial` makes a callable that binds them first at each of its calls;
# `later` runs the function after the call (its result is never the function's return); `result` returns what the
# function returns, or a future that holds it.
FORWARDING_CALLS: dict[str, tuple[int, str]] = {
    "functools.partial": (0, "partial"),
    "fastapi.background.BackgroundTasks.add_task": (0, "later"),
    "starlette.background.BackgroundTasks.add_task": (0, "later"),
    # The future holds what the function returns; its `result()` is a `passes-through` row.
    "concurrent.futures._base.Executor.submit": (0, "result"),
    "asyncio.threads.to_thread": (0, "result"),
}


# --------------------------------------------------------------------------- sources


class Source:
    """One file: its text, and conversions from ``ast`` byte columns to the engine's spans."""

    def __init__(self, path: Path, rel: str, module: str, text: str):
        self.path = path
        self.rel = rel
        self.module = module
        self.text = text
        self.lines = text.splitlines(keepends=True) or [""]
        self.line_starts16: list[int] = []
        total = 0
        for line in self.lines:
            self.line_starts16.append(total)
            total += utf16_len(line)
        self.tree: ast.Module | None = None
        self.encoded: list[bytes] | None = None

    def col16(self, line: int, byte_col: int) -> int:
        """0-based UTF-16 column for a 0-based UTF-8 byte column on a 1-based line."""
        if line - 1 >= len(self.lines):
            return 0
        text = self.lines[line - 1]
        if text.isascii():
            return byte_col
        return utf16_len(text.encode("utf-8")[:byte_col].decode("utf-8", errors="ignore"))

    def span(self, node: ast.AST) -> dict[str, int]:
        sl, sc = node.lineno, self.col16(node.lineno, node.col_offset)  # type: ignore[attr-defined]
        el = getattr(node, "end_lineno", None) or sl
        ec = self.col16(el, getattr(node, "end_col_offset", None) or node.col_offset)  # type: ignore[attr-defined]
        return {"startLine": sl, "startColumn": sc + 1, "endLine": el, "endColumn": ec + 1}

    def name_span(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> dict[str, int]:
        """The span of a def's or class's name token."""
        line = self.lines[node.lineno - 1] if node.lineno - 1 < len(self.lines) else ""
        match = re.search(rf"\b(?:def|class)\s+({re.escape(node.name)})\b", line)
        start = utf16_len(line[: match.start(1)]) if match else self.col16(node.lineno, node.col_offset)
        return {"startLine": node.lineno, "startColumn": start + 1, "endLine": node.lineno, "endColumn": start + utf16_len(node.name) + 1}

    def offset(self, line: int, column: int) -> int:
        if line - 1 >= len(self.line_starts16):
            return self.line_starts16[-1] if self.line_starts16 else 0
        return self.line_starts16[line - 1] + column - 1

    def segment(self, node: ast.AST) -> str:
        """The node's source text (``ast.get_source_segment`` re-splits the whole file on every call)."""
        start, end = getattr(node, "lineno", None), getattr(node, "end_lineno", None)
        if start is None or end is None or start - 1 >= len(self.lines):
            return ""
        if self.encoded is None:
            self.encoded = [line.encode("utf-8") for line in self.lines]
        col, end_col = node.col_offset, node.end_col_offset  # type: ignore[attr-defined]
        if start == end:
            return self.encoded[start - 1][col:end_col].decode("utf-8", errors="replace")
        parts = [self.encoded[start - 1][col:], *self.encoded[start:end - 1], self.encoded[end - 1][:end_col]]
        return b"".join(parts).decode("utf-8", errors="replace")

    def location(self, span: dict[str, int]) -> dict[str, Any]:
        return {"file": self.rel, "line": span["startLine"], "column": span["startColumn"], "span": span}


def utf16_len(text: str) -> int:
    if text.isascii():
        return len(text)
    return len(text.encode("utf-16-le")) // 2


def span_key(span: dict[str, int]) -> str:
    return f"{span['startLine']}:{span['startColumn']}-{span['endLine']}:{span['endColumn']}"


def clip(text: str, limit: int = 120) -> str:
    one = " ".join(text.split())
    return one if len(one) <= limit else one[: limit - 1] + "…"


def parse_source(text: str, filename: str) -> tuple[ast.Module, str]:
    """
    Parse one file; when it uses syntax newer than this interpreter, rewrite that
    syntax to an older equivalent and parse again. Returns the tree and the text
    it was parsed from (mypy checks the same text). Raises the original
    ``SyntaxError`` when the rewrite does not help.
    """
    try:
        return ast.parse(text, filename=filename), text
    except SyntaxError as error:
        rewritten = parenthesize_except_groups(text)
        if rewritten is None:
            raise
        try:
            return ast.parse(rewritten, filename=filename), rewritten
        except SyntaxError:
            raise error from None


def parenthesize_except_groups(text: str) -> str | None:
    """
    Python 3.14 accepts ``except A, B:`` (PEP 758); older parsers need
    ``except (A, B):``. The space after ``except`` becomes ``(`` and ``)`` goes
    before the colon, so every expression on the line keeps its columns.
    None when nothing needed rewriting.
    """
    import io  # noqa: PLC0415
    import tokenize  # noqa: PLC0415

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError):
        return None
    edits: list[tuple[tuple[int, int], tuple[int, int], str]] = []  # (start, end) replaced by text
    previous: tokenize.TokenInfo | None = None
    for index, token in enumerate(tokens):
        if token.type in (tokenize.NL, tokenize.COMMENT):
            continue
        at_start = previous is None or previous.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)
        previous = token
        if not (at_start and token.type == tokenize.NAME and token.string == "except"):
            continue
        first = index + 1
        if first < len(tokens) and tokens[first].string == "*":
            first += 1
        depth, comma, named, colon = 0, False, False, None
        for position in range(first, len(tokens)):
            item = tokens[position]
            if item.type == tokenize.OP and item.string in "([{":
                depth += 1
            elif item.type == tokenize.OP and item.string in ")]}":
                depth -= 1
            elif depth == 0 and item.type == tokenize.OP and item.string == ",":
                comma = True
            elif depth == 0 and item.type == tokenize.NAME and item.string == "as":
                named = True
            elif depth == 0 and item.type == tokenize.OP and item.string == ":":
                colon = item
                break
            elif item.type == tokenize.NEWLINE:
                break
        if not comma or named or colon is None or first >= len(tokens):
            continue
        before, opening = tokens[first - 1], tokens[first]
        if opening.start[0] != before.end[0] or opening.start[1] <= before.end[1]:
            continue
        # The space just before the first type becomes the opening parenthesis.
        edits.append(((opening.start[0], opening.start[1] - 1), opening.start, "("))
        edits.append((colon.start, colon.start, ")"))
    if not edits:
        return None
    lines = text.splitlines(keepends=True)
    for (row, col), (_, end_col), replacement in sorted(edits, reverse=True):
        line = lines[row - 1]
        lines[row - 1] = line[:col] + replacement + line[end_col:]
    return "".join(lines)


def discover(root: Path, source: Path, include_tests: bool = False) -> list[tuple[Path, str]]:
    """
    ``.py`` files under ``source`` with their module names. A module's name is
    its path from the import root (``src/`` when the project has one, else the
    root), so namespace packages without ``__init__.py`` name the way imports do.
    A root that is itself a package (mealie's ``mealie/``) names from above its
    top package, so ``mealie.routes`` matches ``from mealie.routes import …``.
    Tests are left out unless asked for: they drive the app, they are not its data flow.
    """
    import_root = root / "src" if (root / "src").is_dir() and source.is_relative_to(root / "src") else root
    while (import_root / "__init__.py").is_file() and import_root.parent != import_root:
        import_root = import_root.parent
    found: list[tuple[Path, str]] = []
    for folder, dirs, files in os.walk(source):
        dirs[:] = sorted(
            d for d in dirs
            if d not in SKIP_DIRS and not d.startswith(".") and not d.endswith(".egg-info") and (include_tests or d not in TEST_DIRS)
        )
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            if not include_tests and (name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"):
                continue
            path = Path(folder) / name
            relative = path.relative_to(import_root) if path.is_relative_to(import_root) else path.relative_to(root)
            parts = list(relative.with_suffix("").parts)
            if parts and parts[-1] == "__init__":
                parts.pop()
            found.append((path, ".".join(parts) or path.parent.name))
    return found


# --------------------------------------------------------------------------- checker


@dataclass
class CheckedTypes:
    """What mypy proved: types by span, call targets by call span, model classes by fullname."""

    status: str = "missing"  # "ok" | "failed" | "missing"
    message: str | None = None
    version: str | None = None
    elapsed_ms: int = 0
    types: dict[str, dict[str, str]] = field(default_factory=dict)  # rel -> span key -> type text
    callees: dict[str, dict[str, str]] = field(default_factory=dict)  # rel -> call span key -> definition fullname
    receivers: dict[str, dict[str, str]] = field(default_factory=dict)  # rel -> expr span key -> type fullname
    models: set[str] = field(default_factory=set)  # fullnames of pydantic/dataclass/TypedDict classes


def mypy_available() -> str | None:
    try:
        import mypy.version  # noqa: PLC0415

        return mypy.version.__version__
    except Exception:  # noqa: BLE001
        return None


def run_mypy(sources: list[Source], types_python: str | None, files_root: Path) -> CheckedTypes:
    checked = CheckedTypes()
    version = mypy_available()
    if version is None:
        checked.message = "mypy is not importable in this interpreter"
        return checked
    checked.version = version
    started = time.perf_counter()
    try:
        from mypy import build  # noqa: PLC0415
        from mypy.messages import format_type_bare  # noqa: PLC0415
        from mypy.modulefinder import BuildSource  # noqa: PLC0415
        from mypy.nodes import CallExpr, IndexExpr, MemberExpr, NameExpr, OpExpr, RefExpr, TypeInfo  # noqa: PLC0415
        from mypy.options import Options  # noqa: PLC0415
        from mypy.server.subexpr import get_subexpressions  # noqa: PLC0415
        from mypy.types import AnyType, CallableType, Instance, Overloaded, TypeType, get_proper_type  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        checked.status = "failed"
        checked.message = f"mypy did not load: {exc}"
        return checked

    options = Options()
    options.export_types = True
    options.incremental = False
    options.preserve_asts = True
    options.check_untyped_defs = True
    options.follow_imports = "silent"
    options.ignore_missing_imports = True
    options.python_version = sys.version_info[:2]
    if types_python:
        options.python_executable = types_python
    seen: set[str] = set()
    build_sources = []
    by_module: dict[str, Source] = {}
    for source in sources:
        if source.module in seen or source.tree is None:
            continue
        seen.add(source.module)
        by_module[source.module] = source
        # The text the helper parsed, which may have newer syntax rewritten (`parse_source`).
        build_sources.append(BuildSource(str(source.path), source.module, source.text))
    try:
        result = build.build(build_sources, options)
    except Exception as exc:  # noqa: BLE001  (CompileError on a blocking error)
        checked.status = "failed"
        checked.message = f"mypy stopped: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}"
        checked.elapsed_ms = int((time.perf_counter() - started) * 1000)
        return checked

    def key_of(source: Source, expr: Any) -> str | None:
        if expr.line < 1 or expr.end_line is None or expr.end_column is None:
            return None
        sl, el = expr.line, expr.end_line
        return f"{sl}:{source.col16(sl, expr.column) + 1}-{el}:{source.col16(el, expr.end_column) + 1}"

    def definition_of(typ: Any) -> str | None:
        proper = get_proper_type(typ)
        if isinstance(proper, Overloaded) and proper.items:
            proper = proper.items[0]
        if isinstance(proper, CallableType):
            if proper.definition is not None:
                name = getattr(proper.definition, "fullname", None)
                # A class's constructor: name the class, not `__init__`.
                if name and name.endswith(".__init__"):
                    return name[: -len(".__init__")]
                return name
            ret = get_proper_type(proper.ret_type)
            if proper.is_type_obj() and isinstance(ret, Instance):
                return ret.type.fullname
        if isinstance(proper, TypeType) and isinstance(proper.item, Instance):
            return proper.item.type.fullname
        return None

    def record(source: Source, expr: Any) -> None:
        typ = result.types.get(expr)
        if typ is None or not isinstance(expr, (NameExpr, MemberExpr, CallExpr, IndexExpr, OpExpr)):
            return
        key = key_of(source, expr)
        if key is None:
            return
        if isinstance(expr, CallExpr):
            callee_type = result.types.get(expr.callee)
            target = definition_of(callee_type) if callee_type is not None else None
            if target is None and isinstance(expr.callee, RefExpr) and expr.callee.fullname:
                target = expr.callee.fullname
            if target:
                checked.callees.setdefault(source.rel, {})[key] = target
        proper = get_proper_type(typ)
        if isinstance(proper, AnyType):
            return
        try:
            text = format_type_bare(typ, options)
        except Exception:  # noqa: BLE001
            text = str(typ)
        checked.types.setdefault(source.rel, {})[key] = text
        if isinstance(proper, Instance):
            checked.receivers.setdefault(source.rel, {})[key] = proper.type.fullname

    for module, source in by_module.items():
        tree = result.files.get(module)
        if tree is not None:
            for expr in get_subexpressions(tree):
                record(source, expr)

    for module in by_module:
        tree = result.files.get(module)
        if tree is None:
            continue
        for name, symbol in tree.names.items():
            node = symbol.node
            if isinstance(node, TypeInfo) and node.fullname.startswith(module + "."):
                collect_models(node, checked.models)
    checked.status = "ok"
    checked.message = f"{len(result.errors)} mypy diagnostics" if result.errors else None
    checked.elapsed_ms = int((time.perf_counter() - started) * 1000)
    return checked


def collect_models(info: Any, out: set[str]) -> None:
    mro = [base.fullname for base in info.mro]
    if (
        "pydantic.main.BaseModel" in mro
        or info.is_named_tuple
        or info.typeddict_type is not None
        or "dataclass" in (info.metadata or {})
        or any(name.startswith("sqlmodel.") for name in mro)
    ):
        out.add(info.fullname)
    for symbol in info.names.values():
        inner = symbol.node
        if inner is not None and type(inner).__name__ == "TypeInfo" and inner is not info:
            collect_models(inner, out)


# --------------------------------------------------------------------------- program index


@dataclass
class FunctionInfo:
    source: Source
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda
    qualname: str
    fullname: str
    entry_id: str
    class_name: str | None = None
    is_method: bool = False
    params: list[ast.arg] = field(default_factory=list)
    returns: list[ast.Return] = field(default_factory=list)
    route: dict[str, Any] | None = None


@dataclass
class ClassInfo:
    source: Source
    node: ast.ClassDef
    fullname: str
    bases: list[str]
    qualname: str = ""
    entry_id: str = ""
    # `title: str` (annotated) or `title = models.CharField(...)` (an assigned field instance), by name.
    fields: dict[str, ast.AnnAssign | ast.Assign] = field(default_factory=dict)
    methods: dict[str, FunctionInfo] = field(default_factory=dict)
    is_model: bool = False


class Program:
    def __init__(self, root: Path, sources: list[Source], checked: CheckedTypes):
        self.root = root
        self.sources = sources
        self.checked = checked
        self.modules = {source.module: source for source in sources}
        # The program's own top-level packages: a callee resolved under none of them is outside it.
        self.packages = {module.split(".")[0] for module in self.modules}
        self.functions: dict[str, FunctionInfo] = {}  # fullname -> info
        self.functions_by_entry: dict[str, FunctionInfo] = {}  # entry id -> info, nested functions too
        self.functions_by_node: dict[int, FunctionInfo] = {}
        self.classes: dict[str, ClassInfo] = {}
        self.classes_by_node: dict[int, ClassInfo] = {}
        self.imports: dict[str, dict[str, str]] = {}  # module -> local name -> dotted target
        self.module_names: dict[str, dict[str, str]] = {}  # module -> top-level name -> kind
        self.routers: dict[str, dict[str, Any]] = {}  # "module.var" -> {prefix, framework}
        # `router = UserAPIRouter(...)` before the program's classes are known: settled once they are.
        self.pending_routers: list[tuple[Source, str, ast.Call, str]] = []
        self.elements: dict[str, dict[str, Any]] = {}
        self.relations: dict[str, dict[str, Any]] = {}
        self.gaps: list[dict[str, Any]] = []
        self.expressions: dict[str, dict[str, dict[str, Any]]] = {}
        self.scopes: dict[str, list[dict[str, Any]]] = {}
        self.calls: dict[str, dict[str, Any]] = {}  # entry id -> {calls, escapes}
        # entry id -> the first call outside the program that is handed the function (`Depends(get_user)`): it calls it.
        self.registrations: dict[str, tuple[Source, ast.Call]] = {}
        self.aliases: dict[str, tuple[Source, ast.expr]] = {}
        self.injected: set[str] = set()  # entry ids whose results a framework passes on (`Depends(get_db)`): their returns are not exits  # "module.Name" -> its module-level subscript value
        self.routes: list[dict[str, Any]] = []
        # entry id -> entry ids of the functions that return it as a value (`return apply`): a closure handed to their callers.
        self.returned_by: dict[str, set[str]] = {}
        self.decorators: set[str] = set()  # entry ids of first-party functions used as a decorator
        # entry ids of dependencies FastAPI calls for a route: `Depends(f)` on a handler, or on such a dependency.
        self.rooted: set[str] = set()
        # (entry id, parameter) -> the argument each first-party call binds to it, by the call's source (None: spread).
        self.param_args: dict[tuple[str, str], list[tuple[Source, ast.expr | None]]] = {}
        # Calls of a parameter (`fn(item)`), settled once every call site is known (`finish_callbacks`).
        self.callback_calls: list[tuple[BodyWalker, str, str, ast.Call, list[tuple[ast.expr, str | None]], list[tuple[ast.keyword, str | None]]]] = []

    # ---- index

    def index(self) -> None:
        for source in self.sources:
            if source.tree is None:
                continue
            imports: dict[str, str] = {}
            names: dict[str, str] = {}
            self.imports[source.module] = imports
            self.module_names[source.module] = names
            package = source.module.rsplit(".", 1)[0] if "." in source.module else ""
            if source.path.name == "__init__.py":
                package = source.module
            for stmt in ast.walk(source.tree):
                if isinstance(stmt, ast.Import):
                    for alias in stmt.names:
                        imports[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
                elif isinstance(stmt, ast.ImportFrom):
                    base = resolve_relative(package, stmt.module, stmt.level)
                    for alias in stmt.names:
                        if alias.name != "*":
                            imports[alias.asname or alias.name] = f"{base}.{alias.name}" if base else alias.name
            for stmt in source.tree.body:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    names[stmt.name] = "function"
                elif isinstance(stmt, ast.ClassDef):
                    names[stmt.name] = "class"
                elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                    for target in stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]:
                        if isinstance(target, ast.Name):
                            names[target.id] = "variable"
                            self.note_router(source, target.id, stmt.value)
                            if isinstance(stmt.value, ast.Subscript):
                                # `SessionDep = Annotated[Session, Depends(get_db)]`: a type alias a parameter may be annotated with.
                                self.aliases[f"{source.module}.{target.id}"] = (source, stmt.value)
            self.index_defs(source, source.tree.body, prefix="", class_info=None)
        for info in self.classes.values():
            info.is_model = self.is_model(info)
        for item in [*self.functions.values(), *self.classes.values()]:
            if isinstance(item.node, ast.Lambda):
                continue
            for decorator in item.node.decorator_list:
                used = self.resolve_function(self.dotted(item.source, decorator.func if isinstance(decorator, ast.Call) else decorator))
                if used is not None:
                    self.decorators.add(used.entry_id)
        for source, name, value, callee in self.pending_routers:
            kind = self.router_kind(self.resolve_class(callee))
            if kind:
                self.add_router(source, name, value, kind)

    def note_router(self, source: Source, name: str, value: ast.expr | None) -> None:
        if not isinstance(value, ast.Call):
            return
        callee = self.dotted(source, value.func) or ""
        last = callee.rsplit(".", 1)[-1]
        if last in ROUTER_CLASSES:
            self.add_router(source, name, value, last)
        else:
            self.pending_routers.append((source, name, value, callee))

    def router_kind(self, info: ClassInfo | None, depth: int = 0) -> str | None:
        """The framework router a first-party class derives from (`class UserAPIRouter(APIRouter)`), by its class name."""
        if info is None or depth > 8:
            return None
        for base in info.bases:
            if base.rsplit(".", 1)[-1] in ROUTER_CLASSES:
                return base.rsplit(".", 1)[-1]
            kind = self.router_kind(self.resolve_class(base), depth + 1)
            if kind:
                return kind
        return None

    def add_router(self, source: Source, name: str, value: ast.Call, kind: str) -> None:
        prefix = next((self.literal_str(source, k.value) or "" for k in value.keywords if k.arg in ("prefix", "url_prefix")), "")
        framework = "flask" if kind in ("Flask", "Blueprint") else "fastapi"
        self.routers[f"{source.module}.{name}"] = {"prefix": prefix, "framework": framework, "mounted": ""}

    def literal_str(self, source: Source, node: ast.expr) -> str | None:
        """
        A string a route prefix names: a literal, or a settings field with a literal default
        (`prefix=settings.API_V1_STR`, where `settings = Settings()` and `API_V1_STR: str = "/api/v1"`).
        """
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)):
            return None
        owner = self.dotted(source, node.value) or ""
        module, _, var = owner.rpartition(".")
        if not module and not var:
            return None
        assigned = next((s for s in self.sources if s.module == (module or source.module) and s.tree is not None), None)
        if assigned is None:
            return None
        for stmt in assigned.tree.body:
            if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == var for t in stmt.targets) and isinstance(stmt.value, ast.Call):
                info = self.resolve_class(self.dotted(assigned, stmt.value.func))
                declared = info.fields.get(node.attr) if info else None
                if isinstance(declared, ast.AnnAssign) and isinstance(declared.value, ast.Constant) and isinstance(declared.value.value, str):
                    return declared.value.value
        return None

    def index_defs(self, source: Source, body: list[ast.stmt], prefix: str, class_info: ClassInfo | None) -> None:
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualname = f"{prefix}{stmt.name}"
                info = FunctionInfo(
                    source=source,
                    node=stmt,
                    qualname=qualname,
                    fullname=f"{source.module}.{qualname}",
                    entry_id=element_id("function-entry", source.rel, source.span(stmt)),
                    class_name=class_info.fullname if class_info else None,
                    is_method=class_info is not None and not any(dotted_name(d) == "staticmethod" for d in stmt.decorator_list),
                    params=all_params(stmt.args),
                    returns=own_returns(stmt),
                )
                self.functions[info.fullname] = info
                self.functions_by_node[id(stmt)] = info
                self.functions_by_entry[info.entry_id] = info
                if class_info is not None:
                    class_info.methods[stmt.name] = info
                self.index_defs(source, stmt.body, prefix=f"{qualname}.<locals>.", class_info=None)
            elif isinstance(stmt, ast.ClassDef):
                fullname = f"{source.module}.{prefix}{stmt.name}"
                info = ClassInfo(source=source, node=stmt, fullname=fullname, bases=[self.dotted(source, b) or dotted_name(b) for b in stmt.bases],
                                 qualname=f"{prefix}{stmt.name}", entry_id=element_id("function-entry", source.rel, source.span(stmt)))
                for item in stmt.body:
                    if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                        info.fields[item.target.id] = item
                    elif isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name) and isinstance(item.value, ast.Call):
                        info.fields.setdefault(item.targets[0].id, item)
                info.is_model = any(dotted_name(d).split(".")[-1] in ("dataclass", "define", "frozen") for d in stmt.decorator_list)
                self.classes[fullname] = info
                self.classes_by_node[id(stmt)] = info
                self.index_defs(source, stmt.body, prefix=f"{prefix}{stmt.name}.", class_info=info)
            else:
                for block in block_bodies(stmt):
                    self.index_defs(source, block, prefix, class_info)

    def is_model(self, info: ClassInfo, depth: int = 0) -> bool:
        if info.fullname in self.checked.models or info.is_model:
            return True
        if depth > 8:
            return False
        for base in info.bases:
            if base in MODEL_BASES or base in SETTINGS_BASES or base.split(".")[-1] in ("BaseModel", "SQLModel", "TypedDict", "NamedTuple"):
                return True
            parent = self.classes.get(base)
            if parent is not None and self.is_model(parent, depth + 1):
                return True
        # Fields declared by assigning field instances (Django's `Model`, SQLAlchemy's declarative base), with the
        # constructor inherited from outside the program: it takes those fields as keyword arguments.
        return ("__init__" not in info.methods and any(isinstance(item, ast.Assign) for item in info.fields.values())
                and any(self.resolve_class(base) is None for base in info.bases))

    def derives_from(self, info: ClassInfo, names: set[str], depth: int = 0) -> bool:
        """Whether `info` or a first-party base names one of `names` (import-resolved) as a base."""
        if depth > 8:
            return False
        for base in info.bases:
            parent = self.resolve_class(base)
            if base in names or (parent is not None and self.derives_from(parent, names, depth + 1)):
                return True
        return False

    def dotted(self, source: Source, node: ast.AST) -> str | None:
        """The import-resolved dotted name of a name or attribute chain: `os.environ.get`."""
        parts: list[str] = []
        while isinstance(node, ast.Attribute):
            parts.insert(0, node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return None
        imports = self.imports.get(source.module, {})
        names = self.module_names.get(source.module, {})
        if node.id in imports:
            head = imports[node.id]
        elif node.id in names:
            head = f"{source.module}.{node.id}"
        elif hasattr(builtins, node.id):
            head = f"builtins.{node.id}"
        else:
            return None
        return ".".join([head, *parts])

    def outside(self, name: str | None) -> bool:
        """Whether a dotted name is code outside the program (a package, the stdlib)."""
        return bool(name) and name.split(".")[0] not in self.packages  # type: ignore[union-attr]

    def inherited_name(self, name: str | None, depth: int = 0) -> str | None:
        """
        `app.Article.objects.create`, where first-party `Article` does not declare
        `objects` and derives from `django.db.models.Model`: the name in that base,
        `django.db.models.Model.objects.create`. Null when no prefix is such a class.
        """
        if not name or depth > 8:
            return None
        parts = name.split(".")
        for cut in range(len(parts) - 1, 0, -1):
            klass = self.resolve_class(".".join(parts[:cut]))
            if klass is None:
                continue
            rest = parts[cut:]
            if rest[0] in klass.fields or rest[0] in klass.methods:
                return None
            for base in klass.bases:
                if self.outside(base):
                    return ".".join([base, *rest])
                found = self.inherited_name(".".join([base, *rest]), depth + 1)
                if found:
                    return found
            return None
        return None

    def resolve_function(self, name: str | None) -> FunctionInfo | None:
        if not name:
            return None
        if name in self.functions:
            return self.functions[name]
        # A re-export: `from app.x import f` in a package __init__.
        module, _, attr = name.rpartition(".")
        target = self.imports.get(module, {}).get(attr)
        return self.functions.get(target) if target and target != name else None

    def all_fields(self, info: ClassInfo, depth: int = 0) -> dict[str, ClassInfo]:
        """Every annotated field of `info` and its first-party bases, by name, with the class that declares it (the nearest wins)."""
        found: dict[str, ClassInfo] = {}
        if depth <= 8:
            for base in reversed(info.bases):
                parent = self.resolve_class(base)
                if parent is not None:
                    found.update(self.all_fields(parent, depth + 1))
        found.update({name: info for name in info.fields})
        return found

    def field_owner(self, info: ClassInfo, name: str, depth: int = 0) -> ClassInfo | None:
        """The class (`info` or a first-party base) that declares the annotated field `name`."""
        if name in info.fields:
            return info
        if depth > 8:
            return None
        for base in info.bases:
            parent = self.resolve_class(base)
            found = self.field_owner(parent, name, depth + 1) if parent is not None else None
            if found is not None:
                return found
        return None

    def resolve_class(self, name: str | None) -> ClassInfo | None:
        if not name:
            return None
        if name in self.classes:
            return self.classes[name]
        module, _, attr = name.rpartition(".")
        target = self.imports.get(module, {}).get(attr)
        return self.classes.get(target) if target and target != name else None

    # ---- facts

    def add_element(self, element: dict[str, Any]) -> str:
        self.elements.setdefault(element["id"], element)
        return element["id"]

    def relate(self, source: Source, origin: str | None, target: str | None, kind: str, detail: str, at: dict[str, int], status: str = "proven", proof_kind: str = "syntax") -> None:
        if not origin or not target or origin == target:
            return
        relation_id = f"{kind}:{origin}->{target}"
        if relation_id in self.relations:
            return
        self.relations[relation_id] = {
            "id": relation_id,
            "from": origin,
            "to": target,
            "kind": kind,
            "status": status,
            "proof": {"kind": proof_kind, "detail": detail, "locations": [source.location(at)], "status": status},
        }

    def record_call(self, callee: FunctionInfo | ClassInfo, source: Source, line: int) -> None:
        sites = self.calls.setdefault(callee.entry_id, {"calls": [], "escapes": False, "name": callee.qualname})
        sites["calls"].append(f"{source.rel}:{line}")

    def record_escape(self, callee: FunctionInfo, returned_from: FunctionInfo | None = None) -> None:
        sites = self.calls.setdefault(callee.entry_id, {"calls": [], "escapes": False, "name": callee.qualname})
        if returned_from is not None:
            self.returned_by.setdefault(callee.entry_id, set()).add(returned_from.entry_id)
        else:
            sites["escapes"] = True

    def finish_callbacks(self) -> None:
        """
        `fn(item)` inside `apply_each(items, fn)`: when every call of `apply_each` in the program passes the same
        function for `fn` (`apply_each(items, print)`), and nothing else holds `apply_each`, the call is a call of that
        function. A library function with a terminal row makes the call that terminal; a first-party one binds its
        parameters. Any other call of a parameter stays code the walk cannot see.
        """
        for walker, name, element, node, positional, keywords in self.callback_calls:
            fn = walker.function
            assert fn is not None
            sites = self.calls.get(fn.entry_id, {"calls": [], "escapes": False})
            args = self.param_args.get((fn.entry_id, name), [])
            if not sites["calls"] or sites["escapes"] or len(args) != len(sites["calls"]) or fn.entry_id in self.registrations or fn.entry_id in self.decorators:
                continue
            names = {self.dotted(site, arg) if isinstance(arg, (ast.Name, ast.Attribute)) else None for site, arg in args}
            if len(names) != 1 or None in names:
                continue
            handed = names.pop()
            assert handed is not None
            where = ", ".join(sites["calls"][:3])
            detail = f"every call of {fn.qualname} ({where}) passes {handed} as {name}"
            target = self.resolve_function(handed)
            if target is not None:
                call = self.elements[element]
                call["attributes"] = {"callee": target.entry_id, "calleeName": target.qualname}
                call["proof"] = {"kind": "syntax", "detail": detail, "locations": [target.source.location(target.source.span(target.node))]}
                for key in [key for key, relation in self.relations.items() if relation["to"] == element and relation["proof"]["kind"] == "external-call"]:
                    del self.relations[key]
                self.relate(walker.source, element, target.entry_id, "definition", detail, walker.span(node.func))
                self.record_call(target, walker.source, node.lineno)
                walker.bind_arguments(target, None, node, positional, keywords, call=element)
                for ret in target.returns:
                    if ret.value is not None:
                        self.relate(walker.source, element_id("return", target.source.rel, target.source.span(ret)), element, "return-value",
                                    f"{target.qualname} returns {clip(target.source.segment(ret.value), 40)} to this call", walker.span(node))
                continue
            recognized = MODELS.call(handed)
            if recognized is None or recognized[0] not in SENDING_TERMINALS:
                continue
            kind, label, attributes = recognized
            call = self.elements[element]
            call.update({"kind": kind, "label": clip(f"{label}: {walker.source.segment(node)}")})
            call["attributes"] = {**attributes, "callee": handed}
            call["proof"] = {"kind": "syntax", "detail": detail, "locations": [walker.source.location(walker.span(node))]}
            for relation in self.relations.values():
                if relation["to"] == element and relation["proof"]["kind"] == "external-call":
                    relation["status"] = "proven"
                    relation["proof"] = {**relation["proof"], "kind": "syntax", "status": "proven", "detail": f"handed to {handed}: {detail}"}

    def finish_closures(self) -> None:
        """
        A function returned as a value (`return apply`) goes to whoever calls the function that returns it. When
        that function is an entry (no call in the program names it, nothing else holds it, no decorator wraps or
        registers it), its caller is outside the program, and so is the closure's: the closure's returns leave the
        program as the entry's do (`finish_returns`). Returned by any other function, it escapes.
        """
        def leaves(entry: str) -> bool:
            info = self.functions_by_entry.get(entry)
            sites = self.calls.get(entry, {"calls": [], "escapes": False})
            return (info is not None and not isinstance(info.node, ast.Lambda) and not info.node.decorator_list and info.route is None
                    and not sites["calls"] and not sites["escapes"] and entry not in self.injected and entry not in self.decorators
                    and entry not in self.returned_by and entry not in self.registrations)
        for entry, owners in self.returned_by.items():
            if not all(leaves(owner) for owner in owners):
                self.calls[entry]["escapes"] = True

    def checked_type(self, source: Source, span: dict[str, int]) -> str | None:
        return self.checked.types.get(source.rel, {}).get(span_key(span))

    def note_expression(self, source: Source, node: ast.AST, kind: str, text: str, type_text: str | None, type_source: str | None, **extra: Any) -> None:
        span = source.span(node) if "span" not in extra else extra.pop("span")
        table = self.expressions.setdefault(source.rel, {})
        key = span_key(span)
        if key in table and table[key].get("ty") and not type_text:
            return
        entry = {"s": [span["startLine"], span["startColumn"], span["endLine"], span["endColumn"]], "k": kind, "t": clip(text, 240), "ty": type_text, "ts": type_source}
        entry.update({k: v for k, v in extra.items() if v is not None})
        table[key] = entry

    def run(self) -> None:
        self.index()
        self.mount_routers()
        for source in self.sources:
            if source.tree is None:
                continue
            ModuleWalker(self, source).run()
        self.finish_callbacks()
        # A dependency found while entering one function registers another: repeat until none is new, then enter each.
        seen: tuple[int, int] = (-1, -1)
        while seen != (len(self.registrations), len(self.rooted)):
            seen = (len(self.registrations), len(self.rooted))
            self.finish_entries(emit=False)
        self.finish_entries(emit=True)
        self.finish_closures()
        self.finish_returns()

    def mount_routers(self) -> None:
        """
        `app.include_router(items.router, prefix="/v1")` adds the mount prefix to that router's routes,
        and so does every router above it: `api_router` mounted at `/api/v1` gives `items.router` its `/api/v1`.
        """
        mounts: dict[str, tuple[str | None, str]] = {}  # router -> (the router that includes it, the include's prefix)
        for source in self.sources:
            if source.tree is None:
                continue
            for node in ast.walk(source.tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("include_router", "register_blueprint") and node.args):
                    continue
                target = self.dotted(source, node.args[0])
                router = self.routers.get(target or "")
                if router is None:
                    continue
                parent = self.dotted(source, node.func.value)
                prefix = next((self.literal_str(source, k.value) or "" for k in node.keywords if k.arg in ("prefix", "url_prefix")), "")
                mounts[target or ""] = (parent if parent in self.routers else None, prefix)

        def outer(key: str, depth: int = 0) -> str:
            parent, prefix = mounts.get(key, (None, ""))
            if parent is None or depth > 8:
                return prefix
            return outer(parent, depth + 1) + self.routers[parent]["prefix"] + prefix

        for key, router in self.routers.items():
            router["mounted"] = outer(key)

    def framework_decorator(self, source: Source, decorator: ast.expr) -> bool:
        """
        A decorator that registers a function with code outside the program: its name resolves
        outside the program's own packages (`@click.command()`, `@receiver(...)`), or it is a
        method of an object whose checked type is outside them (`@cli.command()` on a `typer.Typer`),
        or of a web app or router the program builds (`@app.cli.command()` on a `Flask`).
        """
        func = decorator.func if isinstance(decorator, ast.Call) else decorator
        dotted = self.dotted(source, func)
        if dotted in WRAPPER_DECORATORS:
            return False
        if dotted and dotted.split(".")[0] not in self.packages:
            return True
        if isinstance(func, ast.Attribute):
            owner = func.value
            receiver = self.checked.receivers.get(source.rel, {}).get(span_key(source.span(owner)))
            if receiver and receiver not in WRAPPER_DECORATORS and receiver.split(".")[0] not in self.packages:
                return True
            while isinstance(owner, ast.Attribute):
                owner = owner.value
            return (self.dotted(source, owner) or "") in self.routers
        return False

    def finish_entries(self, emit: bool) -> None:
        """
        A function nothing in the program calls, registered with a framework by a decorator
        (a CLI command, a signal receiver, a hook) or handed to code outside the program
        (`Depends(get_user)`, `signal.connect(handler)`), is entered from there: each of its
        parameters is an origin (`originRole: event`), "enters from @…" or "enters from Depends(…)".
        Route handlers already bind theirs from the request.
        """
        for info in self.functions.values():
            node = info.node
            if isinstance(node, ast.Lambda) or info.route is not None or self.calls.get(info.entry_id, {}).get("calls"):
                continue
            source = info.source
            decorator = next((item for item in node.decorator_list if self.framework_decorator(source, item)), None)
            if decorator is not None:
                site, words = source, "@" + clip(source.segment(decorator.func if isinstance(decorator, ast.Call) else decorator), 60)
                at, assumed = source.span(decorator), False
            elif info.entry_id in self.registrations:
                site, call = self.registrations[info.entry_id]
                words, at = f"{clip(site.segment(call.func), 60)}(…)", site.span(call)
                # Handed to code with no source to read, as TypeScript's library callbacks (#184): that it calls the function is assumed.
                assumed = True
            else:
                continue
            for param in info.params:
                if info.is_method and param is info.params[0]:
                    continue
                target = element_id("parameter", source.rel, source.span(param))
                if target not in self.elements or self.dependency_results(info, param, info.qualname, rooted=info.entry_id in self.rooted) or not emit:
                    continue
                if info.entry_id in self.rooted and self.dependency_origin(info, param, target):
                    continue
                detail = (f"Assumed: {words} has no source to read, so it is taken to call {info.qualname}, passing {param.arg}" if assumed
                          else f"{words} calls {info.qualname} from outside the program, passing {param.arg}")
                origin = self.add_element({
                    "id": element_id("entry", site.rel, at, f"#{info.qualname}#{param.arg}"),
                    "kind": "parameter",
                    "operationKind": None,
                    "label": clip(f"enters from {words} → {param.arg}"),
                    "location": site.location(at),
                    "ownerId": info.entry_id,
                    "attributes": {"originRole": "event", "name": param.arg, "binding": "framework"},
                    "proof": {"kind": "syntax", "detail": detail, "locations": [site.location(at)]},
                })
                self.relate(source, origin, target, "request-binding", detail, source.span(param),
                            status="partial" if assumed else "proven", proof_kind="external-call" if assumed else "syntax")

    def dependency_origin(self, info: FunctionInfo, param: ast.arg, target: str) -> bool:
        """
        A dependency FastAPI calls for a route fills its own parameters from the request, as a handler's: an explicit
        marker (`authorization: str = Header()`) or a `Request` annotation says which part. False for any other parameter.
        """
        source = info.source
        kind, _ = fastapi_binding(self, source, param, info, {"framework": "fastapi", "parameters": [], "key": f"Depends({info.qualname})"})
        if kind not in ("path", "query", "body", "header", "cookie", "form", "file", "request") or (kind in ("path", "query", "body") and not self.explicit_marker(info, param)):
            return False
        detail = f"FastAPI calls {info.qualname} as a dependency of a route and fills {param.arg} from the request ({kind})"
        at = source.span(param)
        origin = self.add_element({
            "id": element_id("request", source.rel, at, f"#{info.qualname}"),
            "kind": "parameter",
            "operationKind": None,
            "label": clip(f"Depends({info.qualname}) {kind} {param.arg}" if kind != "request" else f"Depends({info.qualname}) the request"),
            "location": source.location(at),
            "ownerId": info.entry_id,
            "attributes": {"binding": kind, "name": param.arg, "originRole": "request"},
            "proof": {"kind": "fastapi", "detail": detail, "locations": [source.location(at)]},
        })
        self.relate(source, origin, target, "request-binding", detail, at, proof_kind="fastapi")
        return True

    def explicit_marker(self, info: FunctionInfo, param: ast.arg) -> bool:
        """Whether a FastAPI marker (`Query()`, `Body()`, …) declares how the parameter is filled."""
        node = info.node
        assert not isinstance(node, ast.Lambda)
        return any(isinstance(marker, ast.Call) and dotted_name(marker.func).split(".")[-1] in FASTAPI_PARAM_FUNCS
                   for _, marker in fastapi_markers(self, info.source, param_default(node.args, param), param.annotation))

    def dependency_results(self, info: FunctionInfo, param: ast.arg, why: str, rooted: bool) -> bool:
        """
        `Depends(get_db)` on a parameter of a function FastAPI calls: FastAPI calls `get_db` (which it
        thereby registers) and passes what it returns or yields to the parameter. False when the
        parameter names no first-party dependency.
        """
        node = info.node
        if isinstance(node, ast.Lambda):
            return False
        for site, marker in fastapi_markers(self, info.source, param_default(node.args, param), param.annotation):
            if not isinstance(marker, ast.Call) or dotted_name(marker.func).split(".")[-1] not in ("Depends", "Security"):
                continue
            named = marker.args[0] if marker.args else next((kw.value for kw in marker.keywords if kw.arg == "dependency"), None)
            target = self.resolve_function(self.dotted(site, named)) if named is not None else None
            if target is None:
                return False
            self.injected.add(target.entry_id)
            if rooted:
                self.rooted.add(target.entry_id)
            self.registrations.setdefault(target.entry_id, (site, marker))
            detail = f"FastAPI calls {target.qualname} for {why} and passes its result to {param.arg}"
            parameter = element_id("parameter", info.source.rel, info.source.span(param))
            for result in own_nodes(target.node, (ast.Return, ast.Yield)):
                if getattr(result, "value", None) is not None:
                    self.relate(info.source, element_id("return", target.source.rel, target.source.span(result)), parameter, "return-value", detail, info.source.span(param), proof_kind="fastapi")
            return True
        return False

    def finish_returns(self) -> None:
        """
        A function nobody in the program calls is an entry: its returns leave the
        program (`return`, or an HTTP response for a route handler). A helper's
        returns stay `return-expression`, carried to its call sites by `return-value`.
        """
        for info in self.functions.values():
            sites = self.calls.get(info.entry_id)
            entry = (sites is None or not sites["calls"]) and info.entry_id not in self.injected
            for ret in info.returns:
                if ret.value is None:
                    continue
                element = self.elements.get(element_id("return", info.source.rel, info.source.span(ret)))
                if element is None:
                    continue
                if info.route is not None:
                    element["kind"] = "return"
                    element["attributes"]["terminalRole"] = "http-response"
                    element["label"] = clip(f"{info.source.segment(ret)} → {info.route['pathPattern']}")
                elif entry:
                    element["kind"] = "return"
                    element["attributes"]["terminalRole"] = "return"

    def to_json(self) -> dict[str, Any]:
        """
        The wire format is compact; ``engine/src/srcly/python/facts.ts`` expands
        it. Files are indexes into ``files``; an element's id is rebuilt from its
        id kind, file, span and suffix; relations name their endpoints by element index.
        """
        files = [source.rel for source in self.sources]
        file_index = {rel: i for i, rel in enumerate(files)}

        def span4(span: dict[str, int]) -> list[int]:
            return [span["startLine"], span["startColumn"], span["endLine"], span["endColumn"]]

        def proof(item: dict[str, Any]) -> dict[str, Any]:
            out: dict[str, Any] = {"k": item["kind"], "d": item["detail"]}
            if item["locations"]:
                location = item["locations"][0]
                out["f"] = file_index.get(location["file"], -1)
                out["s"] = span4(location["span"])
            return out

        index = {element_id: i for i, element_id in enumerate(self.elements)}
        elements = []
        for element in self.elements.values():
            location = element["location"]
            span = location["span"]
            id_kind = element["id"].split(":", 2)[1]
            prefix = f"py:{id_kind}:{location['file']}:{span_key(span)}"
            out: dict[str, Any] = {"k": element["kind"], "f": file_index[location["file"]], "s": span4(span), "l": element["label"], "p": proof(element["proof"])}
            if id_kind != element["kind"]:
                out["ik"] = id_kind
            if element["id"] != prefix:
                out["x"] = element["id"][len(prefix):]
            if element["operationKind"]:
                out["op"] = element["operationKind"]
            if element["ownerId"] in index:
                out["w"] = index[element["ownerId"]]
            if element["attributes"]:
                out["a"] = element["attributes"]
            elements.append(out)
        relations = []
        for relation in self.relations.values():
            source, target = index.get(relation["from"]), index.get(relation["to"])
            if source is None or target is None:
                continue
            out = {"k": relation["kind"], "a": source, "b": target, "p": proof(relation["proof"])}
            if relation["status"] != "proven":
                out["st"] = relation["status"]
            relations.append(out)
        return {
            "files": files,
            "elements": elements,
            "relations": relations,
            "expressions": {rel: list(table.values()) for rel, table in self.expressions.items()},
            "scopes": self.scopes,
            "callSites": self.calls,
            "routes": sorted(self.routes, key=lambda route: route["key"]),
        }


def resolve_relative(package: str, module: str | None, level: int) -> str:
    if level == 0:
        return module or ""
    parts = package.split(".") if package else []
    if level > 1:
        parts = parts[: len(parts) - (level - 1)]
    if module:
        parts.append(module)
    return ".".join(parts)


def dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        return dotted_name(node.func)
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{dotted_name(node.value)}.{node.attr}"
    return ""


def all_params(args: ast.arguments) -> list[ast.arg]:
    return [*args.posonlyargs, *args.args, *([args.vararg] if args.vararg else []), *args.kwonlyargs, *([args.kwarg] if args.kwarg else [])]


def own_returns(fn: ast.AST) -> list[ast.Return]:
    """
    Return statements of `fn` itself, not of functions nested in it, and its
    `yield` and `yield from` expressions: a generator's caller receives what it
    yields, and a `@contextmanager` binds the yielded value to `with … as`.
    """
    return own_nodes(fn, (ast.Return, ast.Yield, ast.YieldFrom))  # type: ignore[return-value]


def own_nodes(fn: ast.AST, kinds: type | tuple[type, ...]) -> list[ast.AST]:
    """Nodes of these kinds in `fn` itself (its returns, its yields), not in functions nested in it."""
    out: list[ast.AST] = []
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        node = stack.pop()
        if isinstance(node, kinds):
            out.append(node)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        stack.extend(ast.iter_child_nodes(node))
    return sorted(out, key=lambda r: (r.lineno, r.col_offset))


def block_bodies(stmt: ast.stmt) -> Iterable[list[ast.stmt]]:
    """The statement blocks of a compound statement that does not open a scope: `if`, `for`, `while`, `with`, `try`, `match`."""
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return
    for name in ("body", "orelse", "finalbody"):
        block = getattr(stmt, name, None)
        if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
            yield block
    for handler in getattr(stmt, "handlers", []) or []:
        yield handler.body
    for case in getattr(stmt, "cases", []) or []:
        yield case.body


def is_constructor(info: FunctionInfo) -> bool:
    return info.class_name is not None and info.qualname.rsplit(".", 1)[-1] == "__init__"


def field_id(klass: ClassInfo, name: str) -> str:
    """A model field's parameter element: the target of its annotated declaration."""
    declaration = klass.fields[name]
    return element_id("parameter", klass.source.rel, klass.source.span(field_target(declaration)))


def field_target(declaration: ast.AnnAssign | ast.Assign) -> ast.expr:
    return declaration.target if isinstance(declaration, ast.AnnAssign) else declaration.targets[0]


def annotated_fields(klass: ClassInfo) -> list[str]:
    """The fields a positional constructor argument binds, in declared order: only annotated ones (a dataclass's)."""
    return [name for name, declaration in klass.fields.items() if isinstance(declaration, ast.AnnAssign)]


def element_id(kind: str, rel: str, span: dict[str, int], suffix: str = "") -> str:
    return f"py:{kind}:{rel}:{span_key(span)}{suffix}"


# --------------------------------------------------------------------------- walkers


class Scope:
    """Name bindings in one function (or module, or comprehension), flow-insensitive with source order."""

    def __init__(self, parent: Scope | None, kind: str):
        self.parent = parent
        self.kind = kind
        self.defs: dict[str, list[tuple[tuple[int, int], str]]] = {}
        self.loads: list[tuple[str, tuple[int, int], str, dict[str, int]]] = []
        # Names a `global` or `nonlocal` statement hands to an outer scope: bound and read there.
        self.outer: dict[str, Scope] = {}

    def root(self) -> Scope:
        scope = self
        while scope.parent is not None:
            scope = scope.parent
        return scope

    def bind(self, name: str, position: tuple[int, int], element: str) -> None:
        self.outer.get(name, self).defs.setdefault(name, []).append((position, element))

    def owner_of(self, name: str) -> Scope | None:
        scope: Scope | None = self
        while scope is not None:
            if name in scope.outer:
                return scope.outer[name]
            if name in scope.defs:
                return scope
            # Class bodies do not enclose their methods.
            scope = scope.parent
        return None


class ModuleWalker:
    def __init__(self, program: Program, source: Source):
        self.program = program
        self.source = source

    def run(self) -> None:
        source = self.source
        assert source.tree is not None
        module_scope = Scope(None, "module")
        links: list[tuple[BodyWalker, Scope]] = []
        walker = BodyWalker(self.program, source, module_scope, function=None, links=links)
        walker.walk_body(source.tree.body)
        walker.close()
        # Loads join their bindings once every body is walked: a function's `global` write binds a module name another function reads.
        for owner, scope in links:
            owner.link_loads(scope)
        walker.link_containers()


class BodyWalker:
    """Facts for one body. Nested functions are walked after this body, with this scope as their parent."""

    def __init__(self, program: Program, source: Source, scope: Scope, function: FunctionInfo | None, class_info: ClassInfo | None = None,
                 links: list[tuple[BodyWalker, Scope]] | None = None, containers: dict[tuple[int, str, str], tuple[list[str], list[str]]] | None = None):
        self.program = program
        self.links = links if links is not None else []
        # A module name's constant key or attribute (`CURRENT["theme"]`), by its scope, name and key: the writes to it and the reads of it.
        self.containers = containers if containers is not None else {}
        self.source = source
        self.scope = scope
        self.function = function
        self.class_info = class_info
        self.pending: list[tuple[ast.AST, Scope, ClassInfo | None]] = []
        self.inner_scopes: list[Scope] = []
        self.straight: dict[str, bool] = {}
        self.owner = function.entry_id if function else None
        # Names bound to an instance of a class by import, where the checker has no type: `session = Session(engine)`, `frame: pd.DataFrame`.
        self.instances: dict[str, str] = {}
        # The value of the `return` being walked: a function named there is returned, not otherwise handed on.
        self.returning: ast.expr | None = None
        # `to_ops = functools.partial(send, "ops")`: the name, the function and the arguments it binds first.
        self.partials: dict[str, tuple[FunctionInfo, list[tuple[ast.expr, str | None]], list[tuple[ast.keyword, str | None]]]] = {}
        self.made_partials: dict[int, tuple[FunctionInfo, list[tuple[ast.expr, str | None]], list[tuple[ast.keyword, str | None]]]] = {}
        # `task = asyncio.create_task(…)`: a name bound once to a call outside the program, and that call's name.
        self.outside_calls: dict[str, str] = {}
        # `article.title = …`: each write to a field or key of a local name, by the name, with where it is.
        self.field_writes: dict[str, list[tuple[tuple[int, int], str]]] = {}

    # ---- helpers

    def span(self, node: ast.AST) -> dict[str, int]:
        return self.source.span(node)

    def type_of(self, node: ast.AST, span: dict[str, int] | None = None) -> tuple[str | None, str | None]:
        found = self.program.checked_type(self.source, span or self.span(node))
        return (found, "mypy") if found else (None, None)

    def element(self, kind: str, node: ast.AST | None, label: str, *, span: dict[str, int] | None = None, suffix: str = "", id_kind: str | None = None,
                operation: str | None = None, proof: dict[str, Any] | None = None, type_text: str | None = None, type_source: str | None = None,
                attributes: dict[str, Any] | None = None) -> str:
        """
        One ProgramElement in the collector's raw shape (``engine/src/analysis/program-evidence.ts``):
        one proof, a kind the engine maps to roles and boundaries, and attributes for the rest.
        """
        at = span or self.span(node)  # type: ignore[arg-type]
        if type_text is None and node is not None:
            type_text, type_source = self.type_of(node, at)
        attrs: dict[str, Any] = {}
        if type_text:
            attrs["typeText"] = type_text
            attrs["typeSource"] = type_source
        if attributes:
            attrs.update(attributes)
        if proof is None:
            what = type(node).__name__ if node is not None else "statement"
            proof = {"kind": "ast-node", "detail": f"Python's ast has a {what} here", "locations": [self.source.location(at)]}
        element = {
            "id": element_id(id_kind or kind, self.source.rel, at, suffix),
            "kind": kind,
            "operationKind": operation,
            "label": clip(label),
            "location": self.source.location(at),
            "ownerId": self.owner,
            "attributes": attrs,
            "proof": proof,
        }
        return self.program.add_element(element)

    def relate(self, origin: str | None, target: str | None, kind: str, detail: str, node: ast.AST | dict[str, int], status: str = "proven", proof_kind: str = "syntax") -> None:
        at = node if isinstance(node, dict) else self.span(node)
        self.program.relate(self.source, origin, target, kind, detail, at, status, proof_kind)

    def note(self, node: ast.AST, kind: str, **extra: Any) -> None:
        type_text, type_source = self.type_of(node)
        if "ty" in extra:
            type_text, type_source = extra.pop("ty"), extra.pop("tsrc", "annotation")
        self.program.note_expression(self.source, node, kind, self.source.segment(node), type_text, type_source, **extra)

    # ---- bodies

    def walk_body(self, body: list[ast.stmt]) -> None:
        for stmt in body:
            self.stmt(stmt)

    def close(self) -> None:
        """Queue every load to join the bindings it can see, then walk nested functions."""
        self.links.append((self, self.scope))
        for scope in self.inner_scopes:
            self.links.append((self, scope))
        while self.pending:
            node, parent, class_info = self.pending.pop(0)
            if isinstance(node, ast.ClassDef):
                scope = Scope(parent, "class")
                walker = BodyWalker(self.program, self.source, scope, self.function, class_info=self.program.classes_by_node.get(id(node)), links=self.links, containers=self.containers)
                walker.walk_body(node.body)
                walker.close()
                continue
            info = self.program.functions_by_node.get(id(node))
            walker = BodyWalker(self.program, self.source, Scope(parent, "function"), info, class_info, links=self.links, containers=self.containers)
            walker.walk_function(node)  # type: ignore[arg-type]
            walker.close()

    def link_loads(self, scope: Scope) -> None:
        for name, position, element, at in scope.loads:
            owner = scope.owner_of(name)
            if owner is None:
                continue
            defs = owner.defs[name]
            before = [d for d in defs if d[0] <= position] if owner is scope else defs
            # A loop can carry a later binding back to this load; when nothing precedes it, every binding can.
            reaching = before or defs
            # The nearest preceding binding wins when bindings are in straight-line order.
            if owner is scope and before and len(before) > 1 and self.straight_line(name):
                reaching = [max(before)]
            status = "proven" if len(reaching) == 1 else "partial"
            for _, origin in reaching:
                detail = f"`{name}` read here sees this binding" + ("" if status == "proven" else f" (one of {len(reaching)} that can reach it)")
                self.relate(origin, element, "references", detail, at, status)

    def straight_line(self, name: str) -> bool:
        if name not in self.straight:
            self.straight[name] = self.compute_straight_line(name)
        return self.straight[name]

    def compute_straight_line(self, name: str) -> bool:
        """Every binding of `name` sits directly in the function body (no branch or loop), so the last one before a read is the one it sees."""
        body = self.function.node.body if self.function and not isinstance(self.function.node, ast.Lambda) else []
        direct: set[int] = set()
        for stmt in body:
            for target in assigned_names(stmt):
                if target.id == name:
                    direct.add(id(target))
        total = 0
        for node in ast.walk(self.function.node) if self.function else []:
            if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store):
                total += 1
                if id(node) not in direct:
                    return False
        return total > 0

    def walk_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> None:
        info = self.function
        source = self.source
        if info is not None and not isinstance(node, ast.Lambda):
            route = self.program_route(info)
            kind = "handler-entry" if route else "function-entry"
            span = self.span(node)
            self.element(kind, node, route["key"] if route else info.qualname, span=span, type_text=self.signature(info), type_source="annotation",
                                 attributes={"qualname": info.qualname})
            # `function-entry` is the id every call-site lookup uses; a handler keeps both.
            if kind != "function-entry":
                self.element("function-entry", node, info.qualname, span=span, type_text=self.signature(info), type_source="annotation", attributes={"qualname": info.qualname})
            # A constructor's parameters are its class's inputs: its scope is its body, so they sit in the class's own scope.
            scope_span = span
            if is_constructor(info) and node.body:
                first = node.body[0]
                scope_span = {**span, "startLine": first.lineno, "startColumn": source.col16(first.lineno, first.col_offset) + 1}
            self.program.scopes.setdefault(source.rel, []).append({"s": list(scope_span.values()), "name": info.qualname, "id": info.entry_id, "kind": "function"})
            self.program.note_expression(source, node, "FunctionDef", info.qualname, self.signature(info), "annotation", span=source.name_span(node), n=node.name, d=1, f=[list(span.values())])
        for param in all_params(node.args):
            self.parameter(param, info, node)
        for default in [*node.args.defaults, *[d for d in node.args.kw_defaults if d is not None]]:
            if info is None or info.route is None:
                self.expr(default)
        if isinstance(node, ast.Lambda):
            self.expr(node.body)
            return
        for statement in own_nodes(node, (ast.Global, ast.Nonlocal)):
            for name in statement.names:  # type: ignore[attr-defined]
                # `global X` binds and reads the module's X; `nonlocal X` the nearest enclosing function's.
                outer = self.scope.root() if isinstance(statement, ast.Global) else (self.scope.parent.owner_of(name) if self.scope.parent else None)
                if outer is not None:
                    self.scope.outer[name] = outer
        self.walk_body(node.body)

    def class_entry(self, node: ast.ClassDef) -> None:
        """
        A class is recorded the way a function is: an entry element over the whole
        class (the kind the anchor op treats as a declaration), a scope, its name in
        the expression table, and its name bound in the enclosing scope. Each
        constructor call relates to it by `definition` (`expr_Call`).
        """
        info = self.program.classes_by_node.get(id(node))
        if info is None:
            return
        source = self.source
        span = self.span(node)
        name = info.qualname.rsplit(".", 1)[-1]
        type_text = f"type[{name}]"
        self.element("function-entry", node, info.qualname, span=span, type_text=type_text, type_source="annotation",
                     attributes={"qualname": info.qualname, "class": info.fullname})
        self.program.scopes.setdefault(source.rel, []).append({"s": list(span.values()), "name": info.qualname, "id": info.entry_id, "kind": "class"})
        self.program.note_expression(source, node, "ClassDef", info.qualname, type_text, "annotation", span=source.name_span(node), n=node.name, d=1, f=[list(span.values())])
        self.scope.bind(node.name, (node.lineno, node.col_offset), info.entry_id)

    def signature(self, info: FunctionInfo) -> str | None:
        node = info.node
        if isinstance(node, ast.Lambda):
            return None
        params = []
        for param in all_params(node.args):
            if param.arg in ("self", "cls") and info.is_method:
                continue
            params.append(f"{param.arg}: {ast.unparse(param.annotation)}" if param.annotation else param.arg)
        returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
        return clip(f"({', '.join(params)}){returns}", 160)

    def program_route(self, info: FunctionInfo) -> dict[str, Any] | None:
        if info.route is not None:
            return info.route
        node = info.node
        if isinstance(node, ast.Lambda):
            return None
        for decorator in node.decorator_list:
            route = route_of(self.program, self.source, decorator, info)
            if route is not None:
                info.route = route
                self.program.routes.append({key: value for key, value in route.items() if not key.startswith("_")})
                return route
        return None

    def parameter(self, param: ast.arg, info: FunctionInfo | None, fn: ast.AST) -> None:
        annotation_text = ast.unparse(param.annotation) if param.annotation else None
        type_text, type_source = self.type_of(param)
        if type_text is None and annotation_text:
            type_text, type_source = annotation_text, "annotation"
        proof = None
        if param.annotation is not None:
            proof = {"kind": "annotation", "detail": f"{param.arg}: {annotation_text}", "locations": [self.source.location(self.span(param.annotation))]}
        first = info is not None and bool(info.params) and info.params[0] is param
        receiver = first and is_constructor(info)
        # A method's `self` or `cls`: the object it is called on, not an input its caller chooses.
        attributes = {"name": param.arg, **({"receiver": True} if first and info.is_method else {})}
        element = self.element("alias" if receiver else "parameter", param, param.arg, id_kind="parameter", type_text=type_text, type_source=type_source, proof=proof,
                               attributes=attributes)
        self.note(param, "arg", ty=type_text, tsrc=type_source, n=param.arg, d=1)
        self.scope.bind(param.arg, (param.lineno, param.col_offset), element)
        if param.annotation is not None:
            self.note_instance(ast.Name(id=param.arg), param.annotation)
        self.annotated_use(param, element)
        if info is not None and info.route is not None:
            self.request_origin(param, element, info)

    def returned_use(self, ret: str, node: ast.Return) -> None:
        """
        A return from a function annotated `-> Item`, or from a handler whose route names a
        `response_model`, is a use of that first-party class: `definition`, structural.
        """
        fn = self.function
        if fn is None or isinstance(fn.node, ast.Lambda):
            return
        declared = [fn.node.returns] if fn.node.returns is not None else []
        if fn.route is not None and fn.route.get("_response_model") is not None:
            declared.append(fn.route["_response_model"])
        for annotation in declared:
            klass = self.program.resolve_class(self.program.dotted(self.source, strip_optional(annotation)))
            if klass is not None:
                self.relate(ret, klass.entry_id, "definition", f"{fn.qualname} returns {klass.qualname}", node, proof_kind="annotation")

    def annotated_use(self, param: ast.arg, element: str) -> None:
        """
        A parameter annotated with a first-party class (`item: ItemCreate`, `Optional[...]`,
        `Annotated[...]`) is a use of that class: `definition`, structural, never a value
        moving. A collection of the class (`list[Item]`) is not an instance of it.
        """
        if param.annotation is None or param.arg in ("self", "cls"):
            return
        klass = self.program.resolve_class(self.program.dotted(self.source, strip_optional(param.annotation)))
        if klass is not None:
            self.relate(element, klass.entry_id, "definition", f"{param.arg} is annotated {klass.qualname}", param.annotation, proof_kind="annotation")

    def request_origin(self, param: ast.arg, element: str, info: FunctionInfo) -> None:
        """FastAPI binds a handler's parameters from the request: path, query, body, header, or a dependency."""
        route = info.route
        assert route is not None
        if param.arg in ("self", "cls"):
            return
        kind, detail = fastapi_binding(self.program, self.source, param, info, route)
        if kind is None or (kind == "dependency" and self.program.dependency_results(info, param, route["key"], rooted=route["framework"] == "fastapi")):
            return
        labels = {
            "path": f"path {{{param.arg}}}",
            "query": f"query ?{param.arg}",
            "body": f"request body → {param.arg}",
            "header": f"header {param.arg}",
            "cookie": f"cookie {param.arg}",
            "form": f"form field {param.arg}",
            "file": f"uploaded file {param.arg}",
            "dependency": f"dependency → {param.arg}",
            "request": "the request",
        }
        decorator_span = route["_decorator"]
        # A `parameter` with `originRole: request` is the engine's request origin; a dependency outside the program (`Depends(oauth2_scheme)`) reads the request too.
        origin = self.element(
            "parameter",
            None,
            f"{route['key']} {labels.get(kind, kind)}",
            span=decorator_span,
            id_kind="request",
            suffix=f"#{param.arg}",
            type_text=self.program.elements[element]["attributes"].get("typeText"),
            type_source=self.program.elements[element]["attributes"].get("typeSource"),
            attributes={"binding": kind, "route": route["key"], "name": param.arg, "originRole": "request"},
            proof={"kind": "fastapi", "detail": detail, "locations": [self.source.location(decorator_span)]},
        )
        self.relate(origin, element, "request-binding", detail, param, proof_kind="fastapi")
        if kind == "body" and param.annotation is not None:
            model = self.program.resolve_class(self.program.dotted(self.source, strip_optional(param.annotation)))
            if model is not None and model.is_model:
                model_name = model.qualname.rsplit(".", 1)[-1]
                for field_name, declaring in self.program.all_fields(model).items():
                    self.relate(origin, field_id(declaring, field_name), "request-binding",
                                f"FastAPI parses the JSON body of {route['key']} into {model_name}.{field_name}", param, proof_kind="fastapi")

    # ---- statements

    def stmt(self, node: ast.stmt) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.scope.bind(node.name, (node.lineno, node.col_offset), element_id("function-entry", self.source.rel, self.span(node)))
            # A method's enclosing scope is outside its class body; a `def` inside a method closes over the method's own names.
            self.pending.append((node, (self.scope.parent or self.scope) if self.scope.kind == "class" else self.scope, self.class_info))
            return
        if isinstance(node, ast.ClassDef):
            self.class_entry(node)
            self.pending.append((node, self.scope, None))
            for decorator in node.decorator_list:
                self.expr(decorator)
            for base in node.bases:
                self.expr(base)
            return
        if isinstance(node, ast.Assign):
            value = self.expr(node.value)
            if self.scope.kind == "class" and self.class_info is not None and self.class_info.is_model and node in self.class_info.fields.values():
                # `title = models.CharField(...)` declares the field; the field instance, code outside the program, supplies its stored value.
                self.settings_origin(node.targets[0], self.bind(node.targets[0], value, node.value, "carrier", alias_kind="parameter"))
                return
            for target in node.targets:
                self.bind(target, value, node.value, "carrier")
                self.note_instance(target, node.value)
            made = self.made_partials.get(id(node.value))
            if made is not None and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and self.single_store(node.targets[0].id):
                self.partials[node.targets[0].id] = made
            for target in node.targets:
                self.note_outside_call(target, node.value, value)
            return
        if isinstance(node, ast.AnnAssign):
            value = self.expr(node.value) if node.value is not None else None
            if node.value is not None or self.class_info is not None:
                # A dataclass, pydantic or SQLModel class takes its annotated fields as keyword arguments: they are its parameters.
                field = self.scope.kind == "class" and self.class_info is not None and self.class_info.is_model
                if field and value is None and node.value is not None:
                    value = self.literal(node.value)
                alias = self.bind(node.target, value, node.value or node.target, "carrier", annotation=node.annotation, alias_kind="parameter" if field else "alias")
                if field:
                    self.settings_origin(node.target, alias)
                if node.value is not None:
                    self.note_outside_call(node.target, node.value, value)
            return
        if isinstance(node, ast.AugAssign):
            value = self.expr(node.value)
            if isinstance(node.target, ast.Name):
                current = self.load_name(node.target)
                alias = self.bind(node.target, value, node.value, "carrier")
                self.relate(current, alias, "carrier", f"`{node.target.id}` keeps its earlier value", node)
            else:
                self.bind(node.target, value, node.value, "carrier")
            return
        if isinstance(node, ast.Return):
            if node.value is None:
                return
            self.returning = node.value
            try:
                value = self.expr(node.value)
            finally:
                self.returning = None
            span = self.span(node)
            type_text, type_source = self.type_of(node.value)
            if type_text is None and self.function and not isinstance(self.function.node, ast.Lambda) and self.function.node.returns is not None:
                type_text, type_source = ast.unparse(self.function.node.returns), "annotation"
            # The kind (`return` for an entry, `return-expression` for a helper) is settled in `finish_returns`; the id is not.
            ret = self.element("return-expression", None, self.source.segment(node), span=span, id_kind="return", type_text=type_text, type_source=type_source)
            self.relate(value, ret, "return-expression", f"returned from {self.function.qualname if self.function else 'the module'}", node.value)
            self.returned_use(ret, node)
            return
        if isinstance(node, ast.Expr):
            if isinstance(node.value, ast.Constant):
                return  # a docstring
            value = self.program.elements.get(self.expr(node.value) or "")
            if value is not None and not isinstance(node.value, (ast.Yield, ast.YieldFrom)) and "externalCallee" not in value["attributes"]:
                # A statement drops its expression's result: `init_db(session)`. Code outside the program that took it is named as such instead.
                value["attributes"].setdefault("endsInPlace", "discard")
            return
        if isinstance(node, (ast.If, ast.While)):
            self.test(node.test)
            self.walk_body(node.body)
            self.walk_body(node.orelse)
            return
        if isinstance(node, (ast.For, ast.AsyncFor)):
            iterable = self.expr(node.iter)
            self.bind(node.target, iterable, node.iter, "for-element", alias_kind="for-binding")
            self.walk_body(node.body)
            self.walk_body(node.orelse)
            return
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                value = self.expr(item.context_expr)
                if item.optional_vars is not None:
                    self.bind(item.optional_vars, value, item.context_expr, "carrier")
                    # `with Session(engine) as session`: the class's `__enter__` gives the instance, as these classes do.
                    self.note_instance(item.optional_vars, item.context_expr)
            self.walk_body(node.body)
            return
        if isinstance(node, (ast.Try, getattr(ast, "TryStar", ast.Try))):
            self.walk_body(node.body)
            for handler in node.handlers:
                if handler.type is not None:
                    self.expr(handler.type)
                if handler.name:
                    self.scope.bind(handler.name, (handler.lineno, handler.col_offset), element_id("value", self.source.rel, self.span(handler)))
                self.walk_body(handler.body)
            self.walk_body(node.orelse)
            self.walk_body(node.finalbody)
            return
        if isinstance(node, ast.Raise):
            if node.exc is not None:
                # A raised value leaves the code it is in: it ends at the `raise`, wherever its exception class comes from.
                raised = self.program.elements.get(self.expr(node.exc) or "")
                if raised is not None:
                    raised["attributes"]["endsInPlace"] = "throw"
            return
        if isinstance(node, ast.Assert):
            self.test(node.test)
            return
        if isinstance(node, ast.Match):
            subject = self.expr(node.subject)
            for case in node.cases:
                self.bind_pattern(case.pattern, subject, node.subject, nested=False)
                if case.guard is not None:
                    self.test(case.guard)
                self.walk_body(case.body)
            return
        if isinstance(node, ast.Delete):
            return
        # Import, Global, Nonlocal, Pass, Break, Continue: no values move.

    def bind_pattern(self, pattern: ast.pattern, subject: str | None, subject_node: ast.expr, nested: bool) -> None:
        """
        A `case` pattern's captures bind parts of the subject: `case x` or `case P() as x` the subject itself, a
        capture inside a sequence, mapping or class pattern (`case ("say", text)`) an element of it, as unpacking does.
        """
        name = getattr(pattern, "name", None)
        if isinstance(pattern, (ast.MatchAs, ast.MatchStar)) and name:
            # The name is the pattern's last word: `text`, `*rest`, `Point() as p`.
            end_line, end_col = pattern.end_lineno or pattern.lineno, pattern.end_col_offset or 0
            target = ast.Name(id=name, ctx=ast.Store(), lineno=end_line, col_offset=end_col - len(name.encode("utf-8")), end_lineno=end_line, end_col_offset=end_col)
            kind = "collection-element" if nested or isinstance(pattern, ast.MatchStar) else "carrier"
            self.bind(target, subject, subject_node, kind)
        if isinstance(pattern, ast.MatchAs) and pattern.pattern is not None:
            self.bind_pattern(pattern.pattern, subject, subject_node, nested)
        for child in [*getattr(pattern, "patterns", []), *getattr(pattern, "kwd_patterns", [])]:
            self.bind_pattern(child, subject, subject_node, nested=True)

    def sent_writes(self, node: ast.Call, children: list[ast.expr], element: str, callee_text: str) -> None:
        """
        `article.title = …` then `article.save()`, or `row["k"] = …` then `print(row)`: a local object handed to a call
        that sends it carries what was written into it before. Proven when the name has one binding, else partial.
        """
        here = (node.lineno, node.col_offset)
        for child in children:
            if not isinstance(child, ast.Name) or child.id not in self.field_writes or self.scope.owner_of(child.id) is not self.scope:
                continue
            status = "proven" if self.single_store(child.id) else "partial"
            for position, write in self.field_writes[child.id]:
                if position < here:
                    self.relate(write, element, "call-input", f"written into {child.id}, which {callee_text} sends", child, status=status)

    def note_outside_call(self, target: ast.expr, call: ast.expr, value: str | None) -> None:
        """`task = asyncio.create_task(…)`, with `task` bound once: awaiting the name awaits that call."""
        attributes = self.program.elements.get(value or "", {}).get("attributes", {})
        callee = attributes.get("externalCallee")
        # `task = self.tasks.get(key)` finds a task that other code made: awaiting it does not await the lookup.
        if (attributes.get("callee") or "").startswith(LANGUAGE_OWN):
            return
        # A parameter of that name is a binding too.
        if callee and isinstance(call, ast.Call) and isinstance(target, ast.Name) and self.single_store(target.id) and len(self.scope.defs.get(target.id, [])) == 1:
            self.outside_calls[target.id] = callee

    def single_store(self, name: str) -> bool:
        """Whether this body binds `name` exactly once, so a read of it here sees that binding."""
        body = self.function.node if self.function else self.source.tree
        nodes = own_nodes(body, ast.Name) if body is not None else []
        return sum(1 for item in nodes if isinstance(item, ast.Name) and item.id == name and isinstance(item.ctx, ast.Store)) == 1

    def local_function(self, func: ast.expr) -> FunctionInfo | None:
        """`twice(text)`, where `twice` is a `def` in this function or one enclosing it: the checker names it only by its bare name."""
        if not isinstance(func, ast.Name):
            return None
        owner = self.scope.owner_of(func.id)
        bound = owner.defs.get(func.id, []) if owner is not None else []
        if len(bound) != 1 or not bound[0][1].startswith("py:function-entry:"):
            return None
        return self.program.functions_by_entry.get(bound[0][1])

    def handed_function(self, node: ast.expr | None) -> FunctionInfo | None:
        """The first-party function an argument names (`write_audit`, `module.task`, a local `def`)."""
        if not isinstance(node, (ast.Name, ast.Attribute)):
            return None
        return self.local_function(node) or self.program.resolve_function(self.program.dotted(self.source, node))

    def forward_call(self, node: ast.Call, name: str, index: int, mode: str, function: FunctionInfo) -> str:
        """
        A library call that calls the first-party function it is given with the arguments after it
        (`FORWARDING_CALLS`): they bind its parameters as a call's would. A `partial` binds them at each call of
        the callable it makes (`expr_Call`); `later` runs the function after the call; `result` returns what it returns.
        """
        source = self.source
        callee_text = source.segment(node.func)
        if not isinstance(node.func, ast.Name) and isinstance(node.func, ast.Attribute) and not self.is_module_ref(node.func.value):
            self.expr(node.func.value)
        rest = [arg for i, arg in enumerate(node.args) if i != index]
        positional = [(arg, self.expr(arg) or self.literal(arg)) for arg in rest]
        keywords = [(kw, self.expr(kw.value) or self.literal(kw.value)) for kw in node.keywords]
        detail = f"{callee_text} ({name}) calls {function.qualname} with the arguments after it"
        attributes: dict[str, Any] = {"calleeName": function.qualname, "callee": name}
        if mode == "later":
            attributes["queues"] = function.entry_id
        element = self.element("call-result", node, f"{callee_text}(…)", attributes=attributes,
                               proof={"kind": "syntax", "detail": detail, "locations": [function.source.location(function.source.span(function.node))]})
        self.note(node, "Call")
        if mode == "partial":
            # Whoever holds the callable can call the function: it escapes, as a function read as a value does.
            self.program.record_escape(function)
            self.made_partials[id(node)] = (function, positional, keywords)
            return element
        self.program.record_call(function, source, node.lineno)
        self.bind_arguments(function, None, node, positional, keywords, call=element if mode == "result" else None)
        if mode == "result":
            for ret in function.returns:
                if ret.value is not None:
                    ret_id = element_id("return", function.source.rel, function.source.span(ret))
                    self.program.relate(source, ret_id, element, "return-value", f"{function.qualname} returns {clip(function.source.segment(ret.value), 40)} to this call", self.span(node))
        return element

    def note_instance(self, target: ast.expr, made_by: ast.AST | None) -> None:
        """
        Remember that `target` names an instance of an imported class when `made_by`
        constructs one (`Session(engine)`) or annotates one (`pd.DataFrame`): a class
        name by convention starts with a capital. Any other binding forgets it.
        """
        if not isinstance(target, ast.Name):
            return
        node = made_by.func if isinstance(made_by, ast.Call) else made_by
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute) and f"{node.value.attr}.{node.attr}" in MODEL_INSTANCE_CALLS:
            # `Article.objects.get(pk=pk)` returns an Article.
            node = node.value.value
        name = self.program.dotted(self.source, strip_optional(node)) if isinstance(node, (ast.Name, ast.Attribute, ast.Subscript)) else None
        if name and name.rsplit(".", 1)[-1][:1].isupper() and (self.program.outside(name) or self.program.resolve_class(name) is not None):
            self.instances[target.id] = name
        else:
            self.instances.pop(target.id, None)

    def instance_method(self, node: ast.Call) -> str | None:
        """`session.add(…)` on a name `note_instance` saw constructed or annotated: the method's name on that class."""
        func = node.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in self.instances:
            return f"{self.instances[func.value.id]}.{func.attr}"
        return None

    def bind(self, target: ast.expr, value: str | None, value_node: ast.AST, kind: str, *, alias_kind: str = "alias", annotation: ast.expr | None = None) -> str | None:
        if isinstance(target, ast.Name):
            type_text, type_source = self.type_of(target)
            proof = None
            if annotation is not None:
                type_text, type_source = type_text or ast.unparse(annotation), type_source or "annotation"
                proof = {"kind": "annotation", "detail": f"{target.id}: {ast.unparse(annotation)}", "locations": [self.source.location(self.span(annotation))]}
            alias = self.element(alias_kind, target, target.id, type_text=type_text, type_source=type_source, proof=proof, operation="alias" if alias_kind == "alias" else None,
                                 attributes={"name": target.id} if alias_kind == "parameter" else None)
            self.note(target, "Name", ty=type_text, tsrc=type_source, n=target.id, d=1, f=[list(self.span(value_node).values())] if value_node is not target else None)
            # The binding takes effect after its value is read: in `frame = frame.dropna()`, the read sees the earlier `frame`.
            position = (target.lineno, target.col_offset)
            end = (getattr(value_node, "end_lineno", None), getattr(value_node, "end_col_offset", None))
            if value_node is not target and end[0] is not None and end[1] is not None:
                position = max(position, (end[0], end[1]))
            self.scope.bind(target.id, position, alias)
            words = {"carrier": f"assigned to `{target.id}`", "for-element": f"each item of {clip(self.source.segment(value_node), 40)} becomes `{target.id}`"}
            self.relate(value, alias, kind, words.get(kind, kind), target)
            return alias
        if isinstance(target, (ast.Tuple, ast.List)):
            for item in target.elts:
                self.bind(item.value if isinstance(item, ast.Starred) else item, value, value_node, "collection-element" if kind == "carrier" else kind, alias_kind=alias_kind)
            return None
        if isinstance(target, ast.Starred):
            return self.bind(target.value, value, value_node, kind, alias_kind=alias_kind)
        if isinstance(target, (ast.Attribute, ast.Subscript)):
            base = self.expr(target.value)
            field_name = target.attr if isinstance(target, ast.Attribute) else constant_key(target.slice)
            write = self.element("value", target, self.source.segment(target), id_kind="field-write",
                                 attributes={"property": field_name, "write": True, "endsInPlace": "write"} if field_name else {"write": True, "endsInPlace": "write"})
            self.relate(value, write, "pack-field", f"stored in {clip(self.source.segment(target), 60)}", target)
            self.relate(base, write, "carrier", "the object written to", target.value, status="partial")
            self.note_container(target, field_name, write, written=True)
            if isinstance(target.value, ast.Name) and self.scope.owner_of(target.value.id) is self.scope:
                self.field_writes.setdefault(target.value.id, []).append(((target.lineno, target.col_offset), write))
            if isinstance(target, ast.Subscript):
                self.expr(target.slice)
            return write
        return None

    def note_container(self, node: ast.Attribute | ast.Subscript, key: str | None, element: str, written: bool) -> None:
        """A write to or a read of a module name's constant key or attribute (`CURRENT["theme"]`, `STATE.theme`), from any function of the module."""
        if key is None or not isinstance(node.value, ast.Name):
            return
        owner = self.scope.owner_of(node.value.id)
        if owner is None or owner.kind != "module":
            return
        slot = (id(owner), node.value.id, f"{'.' if isinstance(node, ast.Attribute) else '[]'}{key}")
        writes, reads = self.containers.setdefault(slot, ([], []))
        (writes if written else reads).append(element)

    def link_containers(self) -> None:
        """
        Module state is shared by every function of the module: a write to `CURRENT["theme"]` can be what any
        read of `CURRENT["theme"]` sees. Flow-insensitive, as a field read of any instance is: partial.
        """
        for (_, name, key), (writes, reads) in self.containers.items():
            shown = f"{name}{key}" if key.startswith(".") else f"{name}[{key[2:]!r}]"
            for write in writes:
                for read in reads:
                    at = self.program.elements[read]["location"]["span"]
                    self.relate(write, read, "carrier", f"module state {shown}: the value written there can be the one read here", at, status="partial")

    def settings_origin(self, target: ast.expr, field_element: str | None) -> None:
        """A settings model's field (`SECRET_KEY: str` on a `BaseSettings`) is read from the environment variable of its name."""
        klass = self.class_info
        if klass is None or not isinstance(target, ast.Name) or not self.program.derives_from(klass, SETTINGS_BASES):
            return
        name = klass.qualname.rsplit(".", 1)[-1]
        detail = f"{name} is a pydantic BaseSettings: {target.id} is read from the environment"
        origin = self.element("environment-input", target, f"environment {target.id}", suffix="#settings", type_text=None, attributes={"name": target.id},
                              proof={"kind": "import", "detail": detail, "locations": [self.source.location(self.span(target))]})
        self.relate(origin, field_element, "carrier", detail, target)

    def load_name(self, node: ast.Name) -> str:
        span = self.span(node)
        element = element_id("value", self.source.rel, span)
        self.scope.loads.append((node.id, (node.lineno, node.col_offset), element, span))
        return element

    # ---- expressions

    def literal(self, node: ast.expr) -> str | None:
        """A constant (`"bearer"`, `1`, `True`, `None`) as a `literal` element: where a value naturally begins."""
        if not isinstance(node, ast.Constant) or node.value is Ellipsis:
            return None
        if type(node.value) in (int, float, complex):
            # Selectable: a cursor in `10.0` means the number. One in the key of `row.get("name")` means the read.
            self.note(node, "Constant")
        return self.element("literal", node, self.source.segment(node))

    def test(self, node: ast.expr) -> str | None:
        """A branch test (`if`, `while`, `assert`, a guard, a conditional, a comprehension filter): the value ends there, deciding the branch."""
        value = self.expr(node)
        element = self.program.elements.get(value or "")
        if element is not None:
            element["attributes"]["endsInPlace"] = "branch"
        return value

    def expr(self, node: ast.expr | None) -> str | None:
        if node is None:
            return None
        method = getattr(self, f"expr_{type(node).__name__}", None)
        if method is not None:
            return method(node)
        # Operators, f-strings, comparisons: a new value made from its operands.
        children = [child for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr)]
        operands = [self.expr(child) for child in children]
        if not any(operands):
            return None
        kind = "predicate-result" if isinstance(node, (ast.Compare,)) or (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not)) else "value"
        element = self.element(kind, node, self.source.segment(node))
        for child, operand in zip(children, operands):
            self.relate(operand, element, "carrier", f"{clip(self.source.segment(child), 40)} is part of {clip(self.source.segment(node), 60)}", child)
        return element

    def expr_Constant(self, node: ast.Constant) -> str | None:
        return self.literal(node)

    def expr_Name(self, node: ast.Name) -> str | None:
        if not isinstance(node.ctx, ast.Load):
            return None
        owner = self.scope.owner_of(node.id)
        if owner is None:
            dotted = self.program.dotted(self.source, node)
            read = MODELS.read(dotted)
            if read is not None:
                # An imported origin read by name (Flask's `request`): `request.json`, `request.args` are field reads of it.
                kind, label, attributes = read
                element = self.element(kind, node, label, attributes=attributes,
                                       proof={"kind": "import", "detail": f"{node.id} resolves to {dotted}", "locations": [self.source.location(self.span(node))]})
                self.note(node, "Name")
                return element
            # A module global from another module, a builtin, or an import: a function used as a value escapes.
            target = self.program.resolve_function(dotted)
            if target is not None:
                self.program.record_escape(target)
            return None
        bound = owner.defs[node.id]
        if all(element.startswith("py:function-entry:") for _, element in bound):
            # A function read as a value (passed, stored): its callers are not all visible. By entry id, so a nested `def` counts too.
            for _, entry in bound:
                target = self.program.functions_by_entry.get(entry)
                if target is not None:
                    self.program.record_escape(target, returned_from=self.function if node is self.returning else None)
            return None
        element = self.load_name(node)
        # A plain read of a name repeats its binding: the anchor graph walks through it without a box of its own.
        self.element("value", node, node.id, attributes={"transparent": True})
        self.note(node, "Name")
        return element

    def expr_Attribute(self, node: ast.Attribute) -> str | None:
        if not isinstance(node.ctx, ast.Load):
            return None
        dotted = self.program.dotted(self.source, node)
        read = MODELS.read(dotted)
        if read is not None:
            kind, label, attributes = read
            element = self.element(kind, node, f"{label} ({self.source.segment(node)})", attributes=attributes,
                                   proof={"kind": "import", "detail": f"{self.source.segment(node)} resolves to {dotted}", "locations": [self.source.location(self.span(node))]})
            self.note(node, "Attribute")
            return element
        if self.is_module_ref(node.value):
            # `module.function` used as a value, not a field read.
            target = self.program.resolve_function(dotted)
            if target is not None:
                self.program.record_escape(target)
            if dotted and not self.program.resolve_class(dotted):
                # A module outside the program (`os.path`, `django.conf.settings`) is where the value begins, as an external import is.
                outside = dotted.split(".")[0] not in self.program.packages
                element = self.element("value", node, self.source.segment(node), attributes={"naturalStart": True} if outside else None)
                self.note(node, "Attribute")
                return element
            return None
        base = self.expr(node.value)
        type_text, type_source = self.type_of(node)
        proof, field_type = self.field_declaration(node)
        if type_text is None and field_type is not None:
            type_text, type_source = field_type, "annotation"
        element = self.element("field-read", node, self.source.segment(node), operation="field-read", type_text=type_text, type_source=type_source, proof=proof,
                               attributes={"property": node.attr})
        self.note(node, "Attribute", ty=type_text, tsrc=type_source)
        self.relate(base, element, "field-input", f"reads .{node.attr} from {clip(self.source.segment(node.value), 60)}", node)
        self.note_container(node, node.attr, element, written=False)
        declaring = self.field_class(node)
        if declaring is not None:
            # Flow-insensitive across instances, like a name read seeing every binding that can reach it: partial.
            self.relate(field_id(declaring, node.attr), element, "carrier",
                        f"any {declaring.qualname.rsplit('.', 1)[-1]}'s {node.attr} can be the one read here", node, status="partial")
        return element

    def field_class(self, node: ast.Attribute) -> ClassInfo | None:
        """The model class declaring the field `node` reads, by its receiver's checked type (or its annotation when the checker had none)."""
        receiver = self.program.checked.receivers.get(self.source.rel, {}).get(span_key(self.span(node.value)))
        info = self.program.resolve_class(receiver) if receiver else self.annotated_class(node.value)
        declaring = self.program.field_owner(info, node.attr) if info is not None else None
        return declaring if declaring is not None and declaring.is_model else None

    def field_declaration(self, node: ast.Attribute) -> tuple[dict[str, Any] | None, str | None]:
        """A pydantic / dataclass field read: cite the field's declaration."""
        receiver = self.program.checked.receivers.get(self.source.rel, {}).get(span_key(self.span(node.value)))
        info = self.program.resolve_class(receiver) if receiver else None
        if info is None:
            info = self.annotated_class(node.value)
        seen = 0
        while info is not None and seen < 8:
            seen += 1
            declaration = info.fields.get(node.attr)
            if declaration is not None:
                annotated = isinstance(declaration, ast.AnnAssign)
                text = ast.unparse(declaration.annotation) if annotated else clip(ast.unparse(declaration.value), 60)
                kind = ("pydantic field" if annotated else "field") if info.is_model else "class attribute"
                return ({
                    "kind": "annotation",
                    "detail": f"{info.fullname.rsplit('.', 1)[-1]}.{node.attr}{': ' if annotated else ' = '}{text} ({kind}, {info.source.rel}:{declaration.lineno})",
                    "locations": [info.source.location(info.source.span(declaration))],
                }, text if annotated else None)
            parent = next((self.program.resolve_class(base) for base in info.bases if self.program.resolve_class(base)), None)
            info = parent
        return (None, None)

    def annotated_class(self, node: ast.expr) -> ClassInfo | None:
        """The first-party class a name is annotated with, when the checker had nothing to say."""
        if not isinstance(node, ast.Name) or self.function is None or isinstance(self.function.node, ast.Lambda):
            return None
        for param in all_params(self.function.node.args):
            if param.arg == node.id and param.annotation is not None:
                return self.program.resolve_class(self.program.dotted(self.function.source, strip_optional(param.annotation)))
        return None

    def is_module_ref(self, node: ast.expr) -> bool:
        if not isinstance(node, ast.Name) or self.scope.owner_of(node.id) is not None:
            return isinstance(node, ast.Attribute) and self.is_module_ref(node.value) and (self.program.dotted(self.source, node) or "") in self.program.modules
        target = self.program.imports.get(self.source.module, {}).get(node.id)
        if target is None:
            return False
        if target in self.program.modules:
            return True
        # `import os`, `import json`: stdlib or third-party modules are not first-party classes or functions.
        return target not in self.program.functions and target not in self.program.classes and "." not in target

    def expr_Subscript(self, node: ast.Subscript) -> str | None:
        if not isinstance(node.ctx, ast.Load):
            return None
        dotted = self.program.dotted(self.source, node.value)
        key = constant_key(node.slice)
        read = MODELS.read(dotted)
        if read is not None and dotted == "os.environ":
            kind, label, attributes = read
            element = self.element(kind, node, f"environment {key or self.source.segment(node.slice)}", attributes={**attributes, "name": key or "environ"},
                                   proof={"kind": "import", "detail": f"{self.source.segment(node.value)} resolves to os.environ", "locations": [self.source.location(self.span(node))]})
            self.note(node, "Subscript")
            return element
        base = self.expr(node.value)
        # A constant key picks what is read; it is not part of the value.
        # `Literal["a", "b"]` and `Literal["a"]` read nothing: the type is made of its constants.
        picks = only_constants(node.slice) and dotted not in LITERAL_TYPES
        index = None if picks else self.expr(node.slice)
        if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, (str, int)):
            metadata = {"indexKind": "string-literal" if isinstance(node.slice.value, str) else "numeric-literal", "indexValue": str(node.slice.value)}
        else:
            metadata = {"indexKind": "dynamic", "indexValue": None}
        element = self.element("index-read", node, self.source.segment(node), operation="index-read", attributes={"operation": "index-read", **metadata})
        self.note(node, "Subscript")
        self.note_container(node, constant_key(node.slice), element, written=False)
        self.relate(base, element, "field-input", f"reads [{clip(self.source.segment(node.slice), 30)}] from {clip(self.source.segment(node.value), 60)}", node)
        self.relate(index, element, "carrier", "the index chooses what is read", node.slice, status="partial")
        return element

    def expr_Await(self, node: ast.Await) -> str | None:
        inner = self.expr(node.value)
        if inner is None:
            return None
        # An awaited call is named by the call: when that is code outside the program, the value left through it.
        if isinstance(node.value, ast.Name):
            callee = self.outside_calls.get(node.value.id) if self.scope.owner_of(node.value.id) is self.scope else None
        else:
            callee = self.program.elements[inner]["attributes"].get("externalCallee") if inner in self.program.elements else None
        element = self.element("value", node, self.source.segment(node), attributes={"externalCallee": callee} if callee else None)
        self.note(node, "Await")
        self.relate(inner, element, "carrier", "awaited", node)
        return element

    def expr_NamedExpr(self, node: ast.NamedExpr) -> str | None:
        value = self.expr(node.value)
        return self.bind(node.target, value, node.value, "carrier")

    def expr_Yield(self, node: ast.Yield | ast.YieldFrom) -> str | None:
        """
        A yielded value leaves the generator as a return does (`own_returns`). The
        `yield` expression itself evaluates to what the caller sends, which this
        code does not see: it carries nothing.
        """
        if node.value is None:
            return None
        value = self.expr(node.value)
        if isinstance(node, ast.YieldFrom):
            # `yield from inner()` yields each item of `inner()`, whose items are its own yields.
            detail = f"yields each item of {clip(self.source.segment(node.value), 40)}"
        else:
            detail = f"yielded from {self.function.qualname if self.function else 'the module'}"
        ret = self.element("return-expression", None, self.source.segment(node), span=self.span(node), id_kind="return")
        self.relate(value, ret, "return-expression", detail, node.value)
        return None

    expr_YieldFrom = expr_Yield

    def expr_Starred(self, node: ast.Starred) -> str | None:
        return self.expr(node.value)

    def expr_BoolOp(self, node: ast.BoolOp) -> str | None:
        operands = [(child, self.expr(child)) for child in node.values]
        element = self.element("value", node, self.source.segment(node))
        self.note(node, "BoolOp", op="or" if isinstance(node.op, ast.Or) else "and")
        for child, operand in operands:
            self.relate(operand, element, "carrier", f"{'or' if isinstance(node.op, ast.Or) else 'and'} can yield {clip(self.source.segment(child), 40)}", child)
        return element

    def expr_IfExp(self, node: ast.IfExp) -> str | None:
        self.test(node.test)
        body, orelse = self.expr(node.body), self.expr(node.orelse)
        element = self.element("value", node, self.source.segment(node))
        self.note(node, "IfExp")
        self.relate(body, element, "carrier", f"when {clip(self.source.segment(node.test), 40)}", node.body)
        self.relate(orelse, element, "carrier", f"unless {clip(self.source.segment(node.test), 40)}", node.orelse)
        return element

    def expr_Dict(self, node: ast.Dict) -> str | None:
        if not node.keys:
            return self.element("literal", node, self.source.segment(node))  # `{}`: a value begins here
        element = self.element("object-pack", node, clip(self.source.segment(node), 60))
        for key, value in zip(node.keys, node.values):
            name = constant_key(key) if key is not None else None
            if key is not None:
                self.expr(key)
            carried = self.expr(value)
            self.relate(carried, element, "pack-field", f"packed as {name!r}" if name else "packed into the dict", value)
        return element

    def expr_List(self, node: ast.List | ast.Tuple | ast.Set) -> str | None:
        if not isinstance(getattr(node, "ctx", ast.Load()), ast.Load):
            return None
        if not node.elts:
            return self.element("literal", node, self.source.segment(node))  # `[]`, `()`: a value begins here
        items = [(child, self.expr(child)) for child in node.elts]
        if not any(item for _, item in items):
            return None
        element = self.element("object-pack", node, clip(self.source.segment(node), 60))
        for child, item in items:
            self.relate(item, element, "collection-element", "an element of the collection", child)
        return element

    expr_Tuple = expr_List
    expr_Set = expr_List

    def expr_ListComp(self, node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp) -> str | None:
        outer = self.scope
        self.scope = Scope(outer, "comprehension")
        try:
            for generator in node.generators:
                iterable = self.expr(generator.iter)
                self.bind(generator.target, iterable, generator.iter, "for-element", alias_kind="for-binding")
                for condition in generator.ifs:
                    self.test(condition)
            produced = [self.expr(node.key), self.expr(node.value)] if isinstance(node, ast.DictComp) else [self.expr(node.elt)]
            element = self.element("collection-element", node, clip(self.source.segment(node), 60))
            for item in produced:
                self.relate(item, element, "map-result", "each produced item", node)
            self.inner_scopes.append(self.scope)
        finally:
            self.scope = outer
        return element

    expr_SetComp = expr_ListComp
    expr_GeneratorExp = expr_ListComp
    expr_DictComp = expr_ListComp

    def expr_Lambda(self, node: ast.Lambda) -> str | None:
        self.pending.append((node, self.scope, None))
        return None

    def expr_JoinedStr(self, node: ast.JoinedStr) -> str | None:
        parts = [(value.value, self.expr(value.value)) for value in node.values if isinstance(value, ast.FormattedValue)]
        if not any(part for _, part in parts):
            return None
        element = self.element("value", node, self.source.segment(node))
        for child, part in parts:
            self.relate(part, element, "carrier", f"formatted into {clip(self.source.segment(node), 40)}", child)
        return element

    # ---- calls

    def celery_task(self, node: ast.Call) -> FunctionInfo | None:
        """The first-party Celery task a `task.delay(…)`, `task.apply_async(…)` or signature (`task.s(…)`) call queues, or None."""
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr in ("delay", "apply_async", "s", "si", "signature")):
            return None
        task = self.program.resolve_function(self.program.dotted(self.source, func.value))
        if task is None or isinstance(task.node, ast.Lambda):
            return None
        names = [dotted_name(d.func if isinstance(d, ast.Call) else d).rsplit(".", 1)[-1] for d in task.node.decorator_list]
        return task if any(name in ("shared_task", "task") for name in names) else None

    def queue_task(self, task: FunctionInfo, node: ast.Call) -> str:
        """
        A queued Celery task: `delay(*args, **kwargs)` and `apply_async(args=(…), kwargs={…})`
        bind the task's parameters like a call. The call's result is the queued task's handle,
        never what the task returns, so nothing relates the task's return to it.
        """
        func = node.func
        assert isinstance(func, ast.Attribute)
        if func.attr in ("delay", "s", "si"):
            args, kws = list(node.args), list(node.keywords)
        else:
            named = {kw.arg: kw.value for kw in node.keywords}
            packed, mapping = named.get("args"), named.get("kwargs")
            args = list(packed.elts) if isinstance(packed, (ast.Tuple, ast.List)) else []
            kws = [ast.keyword(arg=key.value, value=value) for key, value in zip(mapping.keys, mapping.values) if isinstance(key, ast.Constant) and isinstance(key.value, str)] if isinstance(mapping, ast.Dict) else []
            for kw in node.keywords:
                if kw.arg not in ("args", "kwargs"):
                    self.expr(kw.value)
        positional = [(arg, self.expr(arg) or self.literal(arg)) for arg in args]
        keywords = [(kw, self.expr(kw.value) or self.literal(kw.value)) for kw in kws]
        callee_text = self.source.segment(func)
        element = self.element("call-result", node, f"{callee_text}(…)", attributes={"queues": task.entry_id, "calleeName": task.qualname},
                               proof={"kind": "syntax", "detail": f"{callee_text} queues the Celery task {task.qualname}", "locations": [task.source.location(task.source.span(task.node))]})
        self.note(node, "Call")
        self.program.record_call(task, self.source, node.lineno)
        self.bind_arguments(task, None, node, positional, keywords)
        return element

    def expr_Call(self, node: ast.Call) -> str | None:
        source = self.source
        span = self.span(node)
        task = self.celery_task(node)
        if task is not None:
            return self.queue_task(task, node)
        callee_text = source.segment(node.func)
        checked = self.program.checked.callees.get(source.rel, {}).get(span_key(span))
        dotted = self.program.dotted(source, node.func) or (None if checked else self.instance_method(node))
        target_name = checked or dotted
        forwarding = FORWARDING_CALLS.get(target_name or "") or FORWARDING_CALLS.get(dotted or "")
        if forwarding is not None:
            index, mode = forwarding
            handed = self.handed_function(node.args[index]) if len(node.args) > index else None
            if handed is not None:
                return self.forward_call(node, target_name or dotted or "", index, mode, handed)
        bound_first: tuple[list[tuple[ast.expr, str | None]], list[tuple[ast.keyword, str | None]]] = ([], [])
        function = self.program.resolve_function(target_name) or self.method_target(node) or self.local_function(node.func)
        if function is None and isinstance(node.func, ast.Name) and node.func.id in self.partials and self.scope.owner_of(node.func.id) is self.scope:
            # `to_ops(message)`, where `to_ops = functools.partial(send, "ops")`: a call of `send` with "ops" first.
            function, *bound = self.partials[node.func.id]
            bound_first = (bound[0], bound[1])
            proof_partial = f"{callee_text} is functools.partial({function.qualname}, …)"
        klass = None if function else self.program.resolve_class(target_name)
        receiver = None
        origin_receiver = isinstance(node.func, ast.Attribute) and MODELS.read(self.program.dotted(source, node.func.value)) is not None
        early = MODELS.call(target_name)
        if early is not None and origin_receiver:
            pass  # `os.environ.get(…)`: the call is the origin, not the mapping it is called on.
        elif isinstance(node.func, ast.Attribute) and not self.is_module_ref(node.func.value) and not (dotted and (self.program.resolve_class(dotted) or self.program.resolve_function(dotted))):
            receiver = self.expr(node.func.value)
        elif not isinstance(node.func, (ast.Name, ast.Attribute)):
            receiver = self.expr(node.func)
        positional = [(arg, self.expr(arg)) for arg in node.args]
        keywords = [(kw, self.expr(kw.value)) for kw in node.keywords]
        inputs = ([(node.func, receiver)] if receiver else []) + positional + [(kw.value, value) for kw, value in keywords]
        positional, keywords = bound_first[0] + positional, bound_first[1] + keywords
        proof_name = f"mypy resolves {callee_text} to {checked}" if checked else (f"{callee_text} resolves to {dotted} through its imports" if dotted else None)
        if bound_first[0] or bound_first[1]:
            proof_name = proof_partial
        proof_kind = "mypy" if checked else "import"

        # mypy's name first; the import's name when mypy has none (a package that is not installed) or names no row.
        by_import = MODELS.call(dotted) if dotted and dotted != target_name else None
        if by_import is None and not checked and self.program.inherited_name(dotted):
            # A method or manager the first-party class inherits from a library base: `Article.objects.create`.
            by_import = MODELS.call(self.program.inherited_name(dotted))
        if by_import is None and isinstance(node.func, ast.Attribute):
            # The row of the receiver's own class, where mypy names the base that declares the method: `handle.write`
            # on a `TextIOWrapper` is `_io._TextIOBase.write`, which a `StringIO` shares.
            own_class = self.program.checked.receivers.get(source.rel, {}).get(span_key(self.span(node.func.value)))
            by_import = MODELS.call(f"{own_class}.{node.func.attr}") if own_class else None
        recognized = MODELS.call(target_name) or by_import
        if recognized is not None and by_import is not None and by_import is not recognized:
            # The row the import's name also matches, kept so a test can see that every row resolves somewhere.
            recognized = (recognized[0], recognized[1], {**recognized[2], "importModel": by_import[2]["libraryModel"]})
        if recognized is not None and recognized[0] == "file-input" and (target_name or "").endswith(".open") and opens_for_writing(node):
            recognized = ("file-write", "file write", {})
        if recognized is not None and function is None:
            kind, label, attributes = recognized
            element = self.element(kind, node, f"{label}: {clip(source.segment(node), 80)}",
                                   proof={"kind": proof_kind, "detail": proof_name or callee_text, "locations": [source.location(span)]},
                                   attributes={**attributes, "callee": target_name or callee_text})
            self.note(node, "Call")
            sent = None
            if kind in SENDING_ORIGINS:
                # A request, a query or a command takes its arguments out of the program: they end in that effect,
                # and the call's result is the other side's answer, an origin of its own.
                sent = self.element("external-effect", node, f"sent: {clip(source.segment(node), 80)}", suffix="sent",
                                    proof={"kind": proof_kind, "detail": proof_name or callee_text, "locations": [source.location(span)]},
                                    attributes={"libraryModel": attributes.get("libraryModel"), "callee": target_name or callee_text})
            for child, value in inputs:
                if sent is not None and child is not node.func:
                    self.relate(value, sent, "call-input", f"sent by {callee_text}", child)
                else:
                    self.relate(value, element, "call-input", f"handed to {callee_text}", child)
            if kind in SENDING_TERMINALS:
                self.sent_writes(node, [child.value if isinstance(child, ast.Attribute) and child is node.func else child for child, _ in inputs], element, callee_text)
            self.keyword_fields(node, callee_text, element, keywords)
            return element

        if function is not None or klass is not None:
            # A literal bound to a first-party parameter or a model's field is where that value begins.
            positional = [(child, value or self.literal(child)) for child, value in positional]
            keywords = [(kw, value or self.literal(kw.value)) for kw, value in keywords]

        if function is not None:
            element = self.element("call-result", node, f"{callee_text}(…)", attributes={"callee": function.entry_id, "calleeName": function.qualname},
                                   proof={"kind": proof_kind, "detail": proof_name or f"{callee_text} is {function.fullname}", "locations": [function.source.location(function.source.span(function.node))]})
            self.note(node, "Call", callee=function.entry_id)
            self.relate(element, function.entry_id, "definition", f"{callee_text} calls {function.qualname}", node.func, proof_kind=proof_kind)
            self.program.record_call(function, source, node.lineno)
            self.bind_arguments(function, receiver, node, positional, keywords, call=element)
            for ret in function.returns:
                if ret.value is not None:
                    ret_id = element_id("return", function.source.rel, function.source.span(ret))
                    self.program.relate(source, ret_id, element, "return-value", f"{function.qualname} returns {clip(function.source.segment(ret.value), 40)} to this call", span)
            return element

        if klass is not None:
            name = klass.fullname.rsplit(".", 1)[-1]
            kind = "object-pack" if klass.is_model else "call-result"
            type_text, type_source = self.type_of(node)
            element = self.element(kind, node, f"{name}(…)", type_text=type_text or name, type_source=type_source or "annotation", attributes={"class": klass.fullname},
                                   operation="object-pack" if klass.is_model else None,
                                   proof={"kind": proof_kind, "detail": proof_name or f"{callee_text} is {klass.fullname}", "locations": [klass.source.location(klass.source.span(klass.node))]})
            self.note(node, "Call", ty=type_text or name, tsrc=type_source or "annotation")
            self.relate(element, klass.entry_id, "definition", f"{callee_text} constructs {klass.qualname}", node.func, proof_kind=proof_kind)
            self.program.record_call(klass, source, node.lineno)
            fields = annotated_fields(klass)
            init = klass.methods.get("__init__")
            if init is not None and not klass.is_model:
                self.program.record_call(init, source, node.lineno)
                self.bind_arguments(init, None, node, positional, keywords)
            for index, (child, value) in enumerate(positional):
                label = fields[index] if index < len(fields) else None
                self.relate(value, element, "pack-field", f"{name}.{label}" if label else f"argument {index + 1} of {name}", child, status="proven" if klass.is_model else "partial")
            for kw, value in keywords:
                declared = klass.fields.get(kw.arg or "")
                detail = f"{name}.{kw.arg}" + (f": {ast.unparse(declared.annotation)}" if isinstance(declared, ast.AnnAssign) else "")
                self.relate(value, element, "pack-field", detail, kw.value, status="proven" if klass.is_model else "partial")
            if klass.is_model:
                self.bind_fields(klass, positional, keywords)
            return element

        # Library code: the value goes in, and the result is assumed to carry it.
        type_text, type_source = self.type_of(node)
        attributes: dict[str, Any] = {"callee": target_name, "external": True} if target_name else {"external": True}
        # Resolved outside the program (site-packages, typeshed, the stdlib): code the walk cannot enter, named as such.
        # Where the name was imported from decides it: mypy names an unresolvable import after the module that imports it (`app.deps.Session`).
        outside = [name for name in (target_name, dotted) if name and name.split(".")[0] not in self.program.packages]
        if outside:
            attributes["externalCallee"] = callee_text
            # A first-party function handed to that code (`Depends(get_user)`) is called by it.
            for child in [*node.args, *(kw.value for kw in node.keywords)]:
                handed = self.program.resolve_function(self.program.dotted(source, child)) if isinstance(child, (ast.Name, ast.Attribute)) else None
                if handed is not None:
                    self.program.registrations.setdefault(handed.entry_id, (source, node))
        element = self.element("call-result", node, f"{callee_text}(…)", attributes=attributes,
                               proof={"kind": proof_kind, "detail": proof_name, "locations": [source.location(span)]} if proof_name else None)
        self.note(node, "Call")
        # A built-in type's method (`name.strip()`, `items.copy()`), or a standard container protocol's
        # (`typing.Mapping.get` on a `Mapping`-annotated value), is the language's own: its result derives from
        # its receiver and arguments by definition (modelled). Any other library code is assumed to carry the
        # value, so a trace that lands only through it is partial, not ok.
        builtin = bool(target_name and target_name.startswith(LANGUAGE_OWN))
        # A `passes-through` row, by mypy's name, the import's, a library base's, or the receiver's class: the same, modelled by the row.
        own_class = self.program.checked.receivers.get(source.rel, {}).get(span_key(self.span(node.func.value))) if isinstance(node.func, ast.Attribute) else None
        row = next((hit for name in (target_name, dotted, self.program.inherited_name(dotted), f"{own_class}.{node.func.attr}" if own_class else None)  # type: ignore[union-attr]
                    if (hit := MODELS.passes(name))), None)
        through = row[0] if row else None
        if row:
            self.program.elements[element]["attributes"]["libraryModel"] = row[1]
        result_of = self.query_result(node, receiver)
        if through is None and result_of is not None:
            through = f"reads the rows of a {result_of} query result"
            self.program.elements[element]["attributes"]["resultOf"] = result_of
        # A row can say that only some arguments reach the result (`asyncio.wait_for(job, 5)` returns what `job` does): the
        # others leave through the call and are no part of its value. A row counts by position, so it says nothing of a
        # call that passes such an argument by name or unpacks a list.
        passed = row[2] if row else None
        kept_out: list[ast.expr] = []
        if passed is not None and max(passed) < len(node.args) and not any(isinstance(arg, ast.Starred) for arg in node.args):
            kept_out = [arg for index, arg in enumerate(node.args) if index not in passed] + [kw.value for kw in node.keywords]
        if kept_out:
            taken = self.element("call-result", node, f"{callee_text}(…)", suffix="taken", attributes=attributes)
            for child, value in inputs:
                if child in kept_out:
                    self.relate(value, taken, "call-input", f"handed to {callee_text}, whose result does not carry it", child, status="partial", proof_kind="host-api")
            inputs = [(child, value) for child, value in inputs if child not in kept_out]
        for child, value in inputs:
            if builtin:
                self.relate(value, element, "call-input", f"handed to the built-in {callee_text}; its result derives from it", child, status="partial", proof_kind="host-api")
            elif through is not None:
                self.relate(value, element, "call-input", f"handed to {callee_text}, which {through}", child, status="partial", proof_kind="host-api")
            else:
                self.relate(value, element, "call-input", f"handed to {callee_text}, outside the program; its result is assumed to carry it", child, status="partial", proof_kind="external-call")
        self.keyword_fields(node, callee_text, element, keywords)
        if isinstance(node.func, ast.Name) and self.function is not None and self.scope.owner_of(node.func.id) is self.scope:
            bound = self.scope.defs.get(node.func.id, [])
            if len(bound) == 1 and bound[0][1].startswith("py:parameter:"):
                self.program.callback_calls.append((self, node.func.id, element, node, positional, keywords))
        return element

    def query_result(self, node: ast.Call, receiver: str | None) -> str | None:
        """`session.execute(…).scalars().all()`: a result method called on what a database origin row (or such a method) returned; its package."""
        if not (isinstance(node.func, ast.Attribute) and node.func.attr in QUERY_RESULT_METHODS and isinstance(node.func.value, ast.Call) and receiver):
            return None
        attributes = self.program.elements.get(receiver, {}).get("attributes", {})
        package = attributes.get("resultOf") or str(attributes.get("libraryModel") or "").split(".")[0].split("#")[0]
        return package if package in QUERY_RESULT_PACKAGES else None

    def keyword_fields(self, node: ast.Call, callee_text: str, element: str, keywords: list[tuple[ast.keyword, str | None]]) -> None:
        model = self.keyword_model(node)
        if model is not None:
            # `Article.objects.create(title=…)` builds an Article: a use of the class, and each keyword sets its field.
            self.relate(element, model.entry_id, "definition", f"{callee_text} creates {model.qualname}", node.func, proof_kind="syntax")
            self.bind_fields(model, [], [(kw, value or self.literal(kw.value)) for kw, value in keywords])

    def keyword_model(self, node: ast.Call) -> ClassInfo | None:
        """The first-party model a manager call (`Model.objects.create(…)`, `MODEL_KEYWORD_CALLS`) builds from keyword arguments."""
        func = node.func
        if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Attribute) or f"{func.value.attr}.{func.attr}" not in MODEL_KEYWORD_CALLS:
            return None
        klass = self.program.resolve_class(self.program.dotted(self.source, func.value.value))
        return klass if klass is not None and klass.is_model else None

    def bind_fields(self, klass: ClassInfo, positional: list[tuple[ast.expr, str | None]], keywords: list[tuple[ast.keyword, str | None]]) -> None:
        """A model's constructor binds each keyword argument to the field of that name (declared on it or a base), and positional ones in declared order."""
        name = klass.qualname.rsplit(".", 1)[-1]
        own = annotated_fields(klass)
        for index, (child, value) in enumerate(positional):
            if index < len(own) and not isinstance(child, ast.Starred):
                self.relate(value, field_id(klass, own[index]), "argument-binding", f"argument {index + 1} sets {name}.{own[index]}", child, status="partial")
        for kw, value in keywords:
            declaring = self.program.field_owner(klass, kw.arg or "")
            if declaring is not None:
                self.relate(value, field_id(declaring, kw.arg or ""), "argument-binding", f"{kw.arg}= sets {name}.{kw.arg}", kw.value)

    def method_target(self, node: ast.Call) -> FunctionInfo | None:
        """`self.helper(x)` inside a class, when the checker had no answer."""
        func = node.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "self" and self.function and self.function.class_name:
            klass = self.program.classes.get(self.function.class_name)
            return klass.methods.get(func.attr) if klass else None
        return None

    def bind_arguments(self, function: FunctionInfo, receiver: str | None, node: ast.Call, positional: list[tuple[ast.expr, str | None]], keywords: list[tuple[ast.keyword, str | None]],
                       call: str | None = None) -> None:
        """
        Each argument binds its parameter (`argument-binding`). When the callee
        returns a value to `call`, each bound argument is also an `argument` of that
        call, as the TypeScript collector records it: the slice's invocation stack
        (T13) reads it to pair the callee's return with the call it entered by. The
        slice never follows `argument` where a binding exists, and a callee that
        returns nothing has no result for its arguments to reach.
        """
        params = function.params
        source = function.source
        returns_value = call is not None and any(ret.value is not None for ret in function.returns)

        def bind(value: str | None, param: ast.arg, detail: str, at: ast.AST, status: str = "proven") -> None:
            self.program.param_args.setdefault((function.entry_id, param.arg), []).append((self.source, at if status == "proven" else None))  # type: ignore[arg-type]
            self.relate(value, element_id("parameter", source.rel, source.span(param)), "argument-binding", detail, at, status=status)
            if returns_value:
                self.relate(value, call, "argument", f"passed to {function.qualname} at this call", at)

        offset = 0
        if function.is_method and params and params[0].arg in ("self", "cls"):
            if receiver is not None:
                bind(receiver, params[0], f"{clip(self.source.segment(node.func), 40)} binds {params[0].arg}", node.func)
            offset = 1
        named = {param.arg: param for param in params}
        fn = function.node
        positional_params = [*fn.args.posonlyargs, *fn.args.args][offset:]
        for index, (child, value) in enumerate(positional):
            if isinstance(child, ast.Starred):
                continue
            param = positional_params[index] if index < len(positional_params) else fn.args.vararg
            if param is not None:
                status = "proven" if index < len(positional_params) else "partial"
                bind(value, param, f"argument {index + 1} binds {function.qualname}({param.arg})", child, status)
        bound: set[str] = set()
        for index, (child, _) in enumerate(positional):
            if not isinstance(child, ast.Starred) and index < len(positional_params):
                bound.add(positional_params[index].arg)
        for kw, value in keywords:
            param = named.get(kw.arg or "")
            if param is not None:
                bound.add(param.arg)
                bind(value, param, f"{kw.arg}= binds {function.qualname}({param.arg})", kw.value)
        # `f(*items)` and `f(**options)` fill the parameters nothing else binds. A parameter with no default must
        # come from them (the call fails otherwise): proven. One with a default, or one both could fill, may: partial.
        spread = [(child.value, value, "*") for child, value in positional if isinstance(child, ast.Starred)]
        spread += [(kw.value, value, "**") for kw, value in keywords if kw.arg is None]
        if spread:
            keyword_params = [*fn.args.args[offset:], *fn.args.kwonlyargs]
            defaults = {param.arg for param in params if param_default(fn.args, param) is not None}
            for child, value, stars in spread:
                fills = positional_params if stars == "*" else keyword_params
                for param in [*fills, *([fn.args.vararg] if stars == "*" and fn.args.vararg else []), *([fn.args.kwarg] if stars == "**" and fn.args.kwarg else [])]:
                    if param is None or param.arg in bound:
                        continue
                    sure = len(spread) == 1 and param.arg not in defaults and param is not fn.args.vararg and param is not fn.args.kwarg
                    bind(value, param, f"{stars}{clip(self.source.segment(child), 30)} fills {function.qualname}({param.arg})", child, "proven" if sure else "partial")


def assigned_names(stmt: ast.stmt) -> list[ast.Name]:
    targets: list[ast.expr] = []
    if isinstance(stmt, ast.Assign):
        targets = list(stmt.targets)
    elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)):
        targets = [stmt.target]
    out: list[ast.Name] = []
    for target in targets:
        out.extend(node for node in ast.walk(target) if isinstance(node, ast.Name))
    return out


def opens_for_writing(node: ast.Call) -> bool:
    """`open(path, "w")`, `path.open(mode="a")`: a write, not a read."""
    modes = [kw.value for kw in node.keywords if kw.arg == "mode"] + [arg for arg in node.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and len(arg.value) <= 3]
    return any(isinstance(mode, ast.Constant) and isinstance(mode.value, str) and any(flag in mode.value for flag in "wax+") for mode in modes)


def constant_key(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int)):
        return str(node.value)
    return None


def only_constants(key: ast.expr) -> bool:
    """A key with nothing but constants in it: `1`, `-1`, `1:3`, `::2`, `0, "a"`, `["a", "b"]`."""
    return all(isinstance(node, (ast.Constant, ast.UnaryOp, ast.BinOp, ast.Slice, ast.Tuple, ast.List)) for node in ast.walk(key) if isinstance(node, ast.expr))


def strip_optional(node: ast.expr) -> ast.expr:
    """`Item | None`, `Optional[Item]`, `Annotated[Item, ...]` → `Item`."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        left, right = node.left, node.right
        return strip_optional(right if isinstance(left, ast.Constant) and left.value is None else left)
    if isinstance(node, ast.Subscript) and dotted_name(node.value).split(".")[-1] in ("Optional", "Annotated"):
        inner = node.slice.elts[0] if isinstance(node.slice, ast.Tuple) else node.slice
        return strip_optional(inner)
    return node


# --------------------------------------------------------------------------- frameworks


def route_of(program: Program, source: Source, decorator: ast.expr, info: FunctionInfo) -> dict[str, Any] | None:
    """`@router.get("/items/{id}")`, `@app.post(...)`, `@app.route("/x", methods=["POST"])`, `@bp.get(...)`."""
    if not (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)):
        return None
    verb = decorator.func.attr
    owner = program.dotted(source, decorator.func.value)
    router = program.routers.get(owner or "")
    if router is None:
        checked = program.checked.receivers.get(source.rel, {}).get(span_key(source.span(decorator.func.value)), "")
        if checked.startswith(("fastapi.", "flask.")):
            router = {"prefix": "", "framework": "flask" if checked.startswith("flask.") else "fastapi", "mounted": ""}
    if router is None:
        return None
    if verb in HTTP_METHODS:
        methods = [verb.upper()]
    elif verb in ("route", "api_route"):
        methods = ["GET"]
        for keyword in decorator.keywords:
            if keyword.arg == "methods" and isinstance(keyword.value, (ast.List, ast.Tuple)):
                methods = [str(item.value).upper() for item in keyword.value.elts if isinstance(item, ast.Constant)]
    elif verb == "websocket":
        methods = ["WS"]
    else:
        return None
    path = ""
    if decorator.args and isinstance(decorator.args[0], ast.Constant) and isinstance(decorator.args[0].value, str):
        path = decorator.args[0].value
    for keyword in decorator.keywords:
        if keyword.arg in ("path", "rule") and isinstance(keyword.value, ast.Constant):
            path = str(keyword.value.value)
    full = f"{router['mounted']}{router['prefix']}{path}" or "/"
    pattern = f"{'|'.join(methods)} {full}"
    parameters = []
    for match in re.finditer(r"[{<]([^}>]+)[}>]", full):
        raw = match.group(1)
        name = raw.split(":")[-1] if router["framework"] == "flask" else raw.split(":")[0]
        catch_all = raw.endswith(":path") or raw.startswith("path:")
        parameters.append({"name": name, "kind": "catch-all" if catch_all else "dynamic"})
    response_model = None
    response_node = None
    for keyword in decorator.keywords:
        if keyword.arg == "response_model":
            response_model = ast.unparse(keyword.value)
            response_node = keyword.value
    node = info.node
    return {
        "key": pattern,
        "pathPattern": pattern,
        "file": source.rel,
        "framework": router["framework"],
        "methods": methods,
        "handler": {"name": info.qualname.rsplit(".", 1)[-1], "qualname": info.qualname, "line": node.lineno, "entryId": info.entry_id},
        "responseModel": response_model,
        "_response_model": response_node,
        "parameters": parameters,
        "_decorator": source.span(decorator),
    }


def fastapi_binding(program: Program, source: Source, param: ast.arg, info: FunctionInfo, route: dict[str, Any]) -> tuple[str | None, str]:
    """How FastAPI fills one handler parameter, by its rules: path template, explicit Query/Body/…, model type, else query."""
    if route["framework"] == "flask":
        names = {p["name"] for p in route["parameters"]}
        return ("path", f"Flask binds {param.arg} from the URL rule {route['pathPattern']}") if param.arg in names else (None, "")
    node = info.node
    assert not isinstance(node, ast.Lambda)
    path_names = {p["name"] for p in route["parameters"]}
    default = param_default(node.args, param)
    annotation = param.annotation
    explicit = None
    for _, marker in fastapi_markers(program, source, default, annotation):
        if isinstance(marker, ast.Call):
            name = dotted_name(marker.func).split(".")[-1]
            if name in FASTAPI_PARAM_FUNCS:
                explicit = FASTAPI_PARAM_FUNCS[name]
                break
    type_name = dotted_name(strip_optional(annotation)).split(".")[-1] if annotation is not None else ""
    if explicit:
        return explicit, f"FastAPI fills {param.arg} with {explicit} input of {route['key']} (declared with {explicit.title() if explicit != 'dependency' else 'Depends'}())"
    if param.arg in path_names:
        return "path", f"FastAPI binds {param.arg} from the path template {route['key']}"
    if type_name in FASTAPI_REQUEST_TYPES:
        return "request", f"FastAPI passes the incoming request to {param.arg}: {type_name}"
    if type_name in FASTAPI_RUNTIME_TYPES:
        return None, ""
    target = strip_optional(annotation) if annotation is not None else None
    model = None
    if target is not None:
        inner = target
        if isinstance(inner, ast.Subscript) and dotted_name(inner.value).split(".")[-1] in ("list", "List", "Sequence"):
            inner = inner.slice
        model = program.resolve_class(program.dotted(source, inner))
    if model is not None and model.is_model:
        return "body", f"FastAPI parses the JSON body of {route['key']} into {param.arg}: {ast.unparse(annotation)} (a {model.fullname.rsplit('.', 1)[-1]} model)"  # type: ignore[arg-type]
    return "query", f"FastAPI reads {param.arg} from the query string of {route['key']} (a scalar parameter outside the path)"


def param_default(args: ast.arguments, param: ast.arg) -> ast.expr | None:
    positional = [*args.posonlyargs, *args.args]
    if param in positional:
        index = positional.index(param) - (len(positional) - len(args.defaults))
        return args.defaults[index] if index >= 0 else None
    if param in args.kwonlyargs:
        return args.kw_defaults[args.kwonlyargs.index(param)]
    return None


def fastapi_markers(program: Program, source: Source, default: ast.expr | None, annotation: ast.expr | None) -> list[tuple[Source, ast.expr]]:
    """What declares how FastAPI fills a parameter: its default, and the extras of its `Annotated[...]`, written inline or through a module-level alias (`SessionDep`)."""
    found = [(source, default)] if default is not None else []
    found += [(source, extra) for extra in annotated_extras(annotation)]
    alias = program.aliases.get(program.dotted(source, annotation) or "") if isinstance(annotation, (ast.Name, ast.Attribute)) else None
    if alias is None and isinstance(annotation, (ast.Name, ast.Attribute)):
        # Imported from another module: `from app.api.deps import SessionDep`.
        module, _, name = (program.dotted(source, annotation) or "").rpartition(".")
        target = program.imports.get(module, {}).get(name)
        alias = program.aliases.get(target or "")
    if alias is not None:
        found += [(alias[0], extra) for extra in annotated_extras(alias[1])]
    return found


def annotated_extras(annotation: ast.expr | None) -> list[ast.expr]:
    if isinstance(annotation, ast.Subscript) and dotted_name(annotation.value).split(".")[-1] == "Annotated" and isinstance(annotation.slice, ast.Tuple):
        return list(annotation.slice.elts[1:])
    return []


# --------------------------------------------------------------------------- main


def find_types_python(root: Path) -> str | None:
    """The project's own interpreter, so mypy sees its installed packages: `.venv` or `venv` at or above the root, else VIRTUAL_ENV."""
    for folder in [root, *list(root.parents)[:2]]:
        for name in (".venv", "venv"):
            for candidate in (folder / name / "bin" / "python", folder / name / "Scripts" / "python.exe"):
                if candidate.is_file():
                    return str(candidate)
    env = os.environ.get("VIRTUAL_ENV")
    if env:
        candidate = Path(env) / "bin" / "python"
        if candidate.is_file():
            return str(candidate)
    return None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--root", required=False)
    parser.add_argument("--source")
    parser.add_argument("--types-python", help="interpreter whose site-packages mypy reads (default: the project's .venv)")
    parser.add_argument("--include-tests", action="store_true", help="also read tests/, test_*.py and conftest.py")
    parser.add_argument("--probe", action="store_true", help="report the interpreter and mypy, then exit")
    parser.add_argument("--models", nargs="*", help="library model row files (default: the engine's built-in ones)")
    args = parser.parse_args(argv)
    python = ".".join(str(part) for part in sys.version_info[:3])
    mypy_version = mypy_available()
    if args.probe:
        print(json.dumps({"python": python, "executable": sys.executable, "mypy": mypy_version}))
        return 0 if mypy_version else 3
    if not args.root:
        parser.error("--root is required")
    if mypy_version is None:
        print(json.dumps({"python": python, "executable": sys.executable, "mypy": None, "error": "mypy is not importable in this interpreter"}))
        return 3
    MODELS.load([Path(file) for file in args.models] if args.models is not None else builtin_model_files())
    root = Path(args.root).resolve()
    source_dir = Path(args.source).resolve() if args.source else root
    started = time.perf_counter()
    sources: list[Source] = []
    gaps: list[dict[str, Any]] = []
    for path, module in discover(root, source_dir, args.include_tests):
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            gaps.append({"file": rel, "reason": "unsupported-syntax", "message": f"unreadable: {exc}"})
            continue
        try:
            tree, text = parse_source(text, str(path))
        except SyntaxError as exc:
            tree = None
            gaps.append({"file": rel, "reason": "unsupported-syntax", "message": f"syntax error on line {exc.lineno}: {exc.msg}"})
        source = Source(path, rel, module, text)
        source.tree = tree
        sources.append(source)
    parsed_ms = int((time.perf_counter() - started) * 1000)
    types_python = args.types_python or find_types_python(root)
    checked = run_mypy(sources, types_python, root)
    facts_started = time.perf_counter()
    program = Program(root, sources, checked)
    program.run()
    output = program.to_json()
    output["fileGaps"] = gaps
    output["modules"] = [source.module for source in sources]
    output["python"] = python
    output["executable"] = sys.executable
    output["checker"] = {"name": "mypy", "version": checked.version, "status": checked.status, "message": checked.message, "typesPython": types_python, "elapsedMs": checked.elapsed_ms}
    output["timings"] = {"parseMs": parsed_ms, "checkMs": checked.elapsed_ms, "factsMs": int((time.perf_counter() - facts_started) * 1000)}
    # `json.dumps` uses the C encoder; `json.dump` to a stream does not.
    sys.stdout.write(json.dumps(output, separators=(",", ":"), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
