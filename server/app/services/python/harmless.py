"""
Whether a printed property test may call a Python function: only when srcly can account for everything the call does.

``untested-property-target`` asks "is there a sign of an effect?", which suits a list of places worth a test. It is the
wrong question before running code, where an effect it does not know about deletes a file. Here the question is turned
round: every name, attribute and call must be on a short list, and anything else means no.

The argument: the drawn inputs are plain data, and the list only makes plain data from plain data (text, numbers, lists,
dicts, sets, tuples, regex objects). So no value in the call can be a path, file, socket or object of the project, and a
method call on any of them cannot write, delete, send or start anything. A hang or a lot of memory is still possible.

Which file an import means depends on how the tests are run, which srcly does not know (``pythonpath``, a second source
folder, a sibling package). So an import counts as an installed package or the standard library only when nothing in the
repository could answer to its name, and as a project file only when just one thing could.

Importing the module runs code too. The same list, plus what a module body usually does, is applied to the top level of
the module and of the project modules it imports. Installed packages are imported as they are.
"""

from __future__ import annotations

import ast
import builtins
import configparser
import os
import tomllib
from pathlib import Path

_BUILTINS = frozenset(
    "abs all any ascii bin bool bytearray bytes chr dict divmod enumerate filter float format frozenset hash int isinstance "
    "issubclass iter len list map max min next oct ord pow range repr reversed round set slice sorted str sum tuple zip".split()
)
_EXCEPTIONS = frozenset(n for n, v in vars(builtins).items() if isinstance(v, type) and issubclass(v, BaseException))
_TYPES = frozenset("bool bytes dict float frozenset int list set str tuple".split())
# Methods of the plain data types and of regex objects. None of them writes outside the value it is called on.
_METHODS = frozenset(
    "add append appendleft as_integer_ratio bit_count bit_length capitalize casefold center clear copy count decode difference "
    "difference_update discard elements encode end endswith expand expandtabs extend extendleft find findall finditer format "
    "format_map from_bytes fromhex fromkeys fullmatch get group groupdict groups hex index insert intersection "
    "intersection_update is_integer isalnum isalpha isascii isdecimal isdigit isdisjoint isidentifier islower isnumeric "
    "isprintable isspace issubset issuperset istitle isupper items join keys ljust lower lstrip maketrans match most_common "
    "partition pop popitem popleft remove removeprefix removesuffix replace reverse rfind rindex rjust rotate rpartition "
    "rsplit rstrip search setdefault sort span split splitlines start startswith strip sub subn subtract swapcase "
    "symmetric_difference symmetric_difference_update title to_bytes total translate union update upper values zfill".split()
)
_CALLS = {
    "re": "compile escape findall finditer fullmatch match search split sub subn",
    "math": " ".join(n for n in dir(__import__("math")) if not n.startswith("_")),
    "string": "capwords",
    "itertools": "accumulate batched chain combinations count cycle dropwhile filterfalse groupby islice pairwise permutations product repeat starmap takewhile zip_longest",
    "functools": "cmp_to_key reduce",
    "collections": "Counter OrderedDict defaultdict deque",
    "heapq": "heapify heappop heappush heappushpop heapreplace merge nlargest nsmallest",
    "bisect": "bisect bisect_left bisect_right insort insort_left insort_right",
    "unicodedata": "bidirectional category combining east_asian_width lookup name normalize",
    "textwrap": "dedent fill indent shorten wrap",
    "json": "dumps loads",
    "shlex": "join quote split",
    "html": "escape unescape",
    "fnmatch": "filter fnmatch fnmatchcase translate",
}
_ALLOWED = frozenset(f"{m}.{n}" for m, names in _CALLS.items() for n in names.split()) | {"itertools.chain.from_iterable"}
_CONSTANTS = frozenset(
    ["math.pi", "math.e", "math.inf", "math.nan", "math.tau"]
    + [f"string.{n}" for n in "ascii_letters ascii_lowercase ascii_uppercase digits hexdigits octdigits printable punctuation whitespace".split()]
    + [f"re.{n}" for n in "A ASCII DOTALL I IGNORECASE M MULTILINE S U UNICODE VERBOSE X".split()]
)
_DECORATORS = frozenset({"functools.cache", "functools.lru_cache", "staticmethod"})
# Listed calls that run a function handed to them. Module level code may not use them: names are not followed there.
_RUNS_ARGUMENT = frozenset(
    "re.sub re.subn itertools.accumulate itertools.dropwhile itertools.filterfalse itertools.groupby itertools.starmap "
    "itertools.takewhile functools.cmp_to_key functools.reduce heapq.merge heapq.nlargest heapq.nsmallest textwrap.indent".split()
)
_CALLBACKS = frozenset("key default object_hook object_pairs_hook parse_float parse_int parse_constant cls".split())
# What a module or class body may also call while it is imported.
_TOP_CALLS = (_ALLOWED - _RUNS_ARGUMENT) | (_BUILTINS - {"map", "filter", "next", "iter"}) | {
    "collections.namedtuple", "contextvars.ContextVar", "dataclasses.field", "enum.auto", "logging.getLogger", "object", "os.environ.get", "os.getenv", "threading.Event", "threading.Lock", "threading.RLock",
    "os.path.abspath", "os.path.dirname", "os.path.join", "pathlib.Path", "pathlib.PurePath", "typing.NamedTuple", "typing.NewType",
    "typing.ParamSpec", "typing.TypeVar",
}
_TOP_DECORATORS = _DECORATORS | {
    "abc.abstractmethod", "classmethod", "contextlib.contextmanager", "dataclasses.dataclass", "enum.unique", "functools.cached_property",
    "functools.total_ordering", "functools.wraps", "property", "typing.final", "typing.overload", "typing.runtime_checkable",
}
# Methods that run while a class is made, subscripted or imported from, without a call anyone can see.
_HOOKS = frozenset({"__class_getitem__", "__init_subclass__", "__mro_entries__", "__set_name__"})
# Methods an enum runs for each of its values while the class is made.
_VALUE_HOOKS = frozenset({"__init__", "__new__", "_generate_next_value_"})


class _No(Exception):
    pass


# Folders whose files no import of the project's tests reaches by name.
_NOT_SOURCE = frozenset({"node_modules", "__pycache__"})
_MOST_FILES = 50_000
_PROJECT_FILES = ("pyproject.toml", "setup.py", "setup.cfg")


def _project(folder: Path) -> bool:
    return any((folder / name).is_file() for name in _PROJECT_FILES)


def _repositories(root: Path) -> list[Path]:
    """
    The repositories ``root`` is in, nearest first: a sibling package of a submodule or nested repository is in an outer
    one. A linked worktree is a whole checkout by itself, so nothing outside it counts. Home is never one.
    """
    found = []
    for folder in (root, *root.parents):
        if folder == Path.home():
            break
        if (folder / ".git").exists():
            found.append(folder)
            mark = folder / ".git"
            if mark.is_file() and "/worktrees/" in mark.read_text(errors="replace").replace("\\", "/"):
                break
    return found


def _providers(tops: list[Path]) -> tuple[dict[str, set[Path]], list[Path]]:
    """
    Every name a folder under ``tops`` could answer an import with (a Python file, or a folder with one below it), and
    the project files there.
    """
    found: dict[str, set[Path]] = {}
    projects: list[Path] = []
    done: dict[Path, bool] = {}
    seen = 0

    def walk(folder: Path) -> bool:
        nonlocal seen
        if folder in done:
            return done[folder]
        has = False
        try:
            entries = list(os.scandir(folder))
        except OSError:
            raise _No(f"srcly could not list {folder.name}, to tell where imports come from") from None
        for entry in entries:
            seen += 1
            if seen > _MOST_FILES:
                raise _No("the repository has too many files to tell where imports come from")
            if entry.name.startswith(".") or entry.name in _NOT_SOURCE:
                continue
            path = Path(entry.path)
            if entry.is_dir():
                # A linked folder is not walked, so its name counts whatever it holds.
                if not (path / "pyvenv.cfg").is_file() and (entry.is_symlink() or walk(path)):
                    found.setdefault(entry.name, set()).add(path)
                    has = True
                continue
            if entry.name in _PROJECT_FILES:
                projects.append(path)
            if entry.name.endswith((".py", ".pyc", ".so", ".pyd")):
                found.setdefault(entry.name.split(".")[0], set()).add(path)
                has = True
        done[folder] = has
        return has

    for top in tops:
        walk(top)
    return found, projects


def _beside(root: Path) -> tuple[dict[str, set[Path]], list[Path]]:
    """
    The same for the folder next to a scan root that is in no repository, which one step up on the path would import.
    It is listed and no more: that folder can be a home folder.
    """
    found: dict[str, set[Path]] = {}
    projects: list[Path] = []
    if root.parent == root:
        return found, projects
    try:
        entries = list(os.scandir(root.parent))
    except OSError:
        raise _No("srcly could not list the folder beside the scan root, to tell where imports come from") from None
    for entry in entries:
        path = Path(entry.path)
        if path == root or entry.name.startswith(".") or entry.name in _NOT_SOURCE:
            continue
        if entry.name in _PROJECT_FILES:
            projects.append(path)
        if entry.is_dir() or entry.name.endswith((".py", ".pyc", ".so", ".pyd")):
            found.setdefault(entry.name.split(".")[0], set()).add(path)
    return found, projects


def _renamed(project: Path) -> set[str]:
    """The import names a project file gives to folders of another name, as ``package_dir`` does."""
    unread = _No(f"srcly could not tell which names {project.parent.name}/{project.name} gives to folders")
    try:
        text = project.read_text(encoding="utf-8")
        if not any(mark in text for mark in ("package_dir", "package-dir", "sources")):
            return set()
        if project.name == "pyproject.toml":
            tool = tomllib.loads(text).get("tool", {})
            hatch = tool.get("hatch", {}).get("build", {})
            names = [*tool.get("setuptools", {}).get("package-dir", {})]
            for sources in (hatch.get("sources"), hatch.get("targets", {}).get("wheel", {}).get("sources")):
                names += sources.values() if isinstance(sources, dict) else []
        elif project.name == "setup.cfg":
            config = configparser.ConfigParser(interpolation=None, strict=False)
            config.read_string(text)
            lines = config.get("options", "package_dir", fallback="").replace(",", "\n").splitlines()
            names = [line.partition("=")[0].strip() for line in lines]
        else:
            maps = [k.value for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Call) for k in n.keywords if k.arg == "package_dir"]
            if "package_dir" in text and not (maps and all(
                    isinstance(m, ast.Dict) and all(isinstance(k, ast.Constant) for k in m.keys) for m in maps)):
                raise unread
            names = [k.value for m in maps for k in m.keys]
        return {str(name).replace("/", ".").split(".")[0] for name in names} - {""}
    except (OSError, ValueError, SyntaxError, AttributeError, TypeError, configparser.Error):
        raise unread from None


def _dotted(node: ast.AST) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def _immutable(node: ast.AST | None) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.UnaryOp):
        return _immutable(node.operand)
    return isinstance(node, ast.Tuple) and all(_immutable(e) for e in node.elts)


def _top(body: list[ast.stmt], types: frozenset[str] = frozenset()):
    """
    The statements a module runs when imported, ``if``/``try`` blocks opened. A script block is left out, and so is a
    block under a name in ``types``, the ones this module has for ``typing.TYPE_CHECKING``.
    """
    for node in body:
        if isinstance(node, ast.If):
            test = ast.unparse(node.test)
            if test in types or test == "__name__ == '__main__'":
                yield from _top(node.orelse, types)
                continue
            yield ast.Expr(value=node.test)
            yield from _top(node.body + node.orelse, types)
        elif isinstance(node, ast.Try):
            yield from _top(node.body + [s for h in node.handlers for s in h.body] + node.orelse + node.finalbody, types)
        else:
            yield node


def _stored(body: list[ast.stmt]) -> set[str]:
    """Every name the module gives a value to itself while imported, in class bodies and comprehensions too."""
    names: set[str] = set()
    queue: list[ast.AST] = list(body)
    while queue:
        node = queue.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            queue.extend(ast.iter_child_nodes(node))
    return names


def _loaded(body: list[ast.stmt]) -> set[str]:
    """Every name read while the module is imported: outside function bodies."""
    names: set[str] = set()
    queue: list[ast.AST] = list(body)
    while queue:
        node = queue.pop()
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            names.add(node.id)
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            queue.extend(ast.iter_child_nodes(node))
    return names


def _typing_names(tree: ast.Module) -> frozenset[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(f"{a.asname or a.name}.TYPE_CHECKING" for a in node.names if a.name == "typing")
        elif isinstance(node, ast.ImportFrom) and node.module == "typing" and not node.level:
            names.update(a.asname or a.name for a in node.names if a.name == "TYPE_CHECKING")
    elsewhere = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module != "typing" for a in n.names}
    elsewhere |= {a.asname or a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names if a.name != "typing"}
    taken = _stored(tree.body) | elsewhere
    return frozenset(n for n in names if n.split(".")[0] not in taken)


class _Module:
    def __init__(self, path: Path, tree: ast.Module, shadowed):
        self.path, self.tree = path, tree
        self.functions: dict[str, ast.FunctionDef] = {}
        self.frozen: set[str] = set()  # constants nothing can change
        self.tables: set[str] = set()  # dicts, lists and sets of immutable values: only read
        self.aliases: dict[str, str] = {}  # a name bound by an import of a listed module → its dotted name
        self.errors: set[str] = set()  # exception classes with an empty body
        self.types = _typing_names(tree)
        self.stored = _stored(tree.body)
        bound: dict[str, int] = {}
        bases: dict[str, set[str]] = {}  # the bases of each class in ``errors``
        for node in _top(tree.body, self.types):
            names = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names = [node.name]
                if isinstance(node, ast.FunctionDef):
                    self.functions[node.name] = node
                elif (isinstance(node, ast.ClassDef) and node.bases and all(_dotted(b) in _EXCEPTIONS for b in node.bases)
                      and not node.keywords and not node.decorator_list
                      and all(isinstance(s, ast.Pass) or isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) for s in node.body)):
                    self.errors.add(node.name)
                    bases[node.name] = {_dotted(b) for b in node.bases}
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if alias.name == "*":
                        raise _No("the module has a `*` import, so its names are not known")
                    name = alias.asname or alias.name.split(".")[0]
                    names.append(name)
                    source = node.module if isinstance(node, ast.ImportFrom) else ""
                    if isinstance(node, ast.ImportFrom) and (node.level or source not in _CALLS) or shadowed(source or alias.name.split(".")[0]):
                        continue
                    if source or alias.name in _CALLS:
                        self.aliases[name] = f"{source}.{alias.name}" if source else alias.name
            else:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else []
                names = [n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)]
                if len(targets) == 1 and isinstance(targets[0], ast.Name) and not isinstance(node, ast.AugAssign):
                    self._constant(targets[0].id, node.value)
            for name in names:
                bound[name] = bound.get(name, 0) + 1
        declared = {n for g in ast.walk(tree) if isinstance(g, ast.Global) for n in g.names}
        self.bound = set(bound) | declared
        # A base named like a built-in exception may be the module's own class.
        self.errors -= {name for name, named in bases.items() if named & self.bound}
        again = {n for n, count in bound.items() if count > 1} | declared
        if path.name == "__init__.py":  # importing a submodule gives the package's name to the module
            again |= {p.stem for p in path.parent.iterdir() if p.is_dir() or p.suffix == ".py"}
        self.again = again
        for kind in (self.functions, self.aliases):
            for name in again:
                kind.pop(name, None)
        self.frozen -= again
        self.tables -= again
        self.errors -= again
        if _TYPES & self.bound:
            raise _No("the module gives a built-in type's name to something else")

    def _constant(self, name: str, value: ast.AST | None) -> None:
        if _immutable(value):
            self.frozen.add(name)
        elif isinstance(value, ast.Call) and _dotted(value.func) in ("re.compile", "frozenset") and all(_immutable(a) for a in value.args):
            self.frozen.add(name)
        elif isinstance(value, ast.Call) and _dotted(value.func) in ("frozenset", "set") and len(value.args) == 1 and (
                isinstance(value.args[0], (ast.Set, ast.List, ast.Tuple)) and all(_immutable(e) for e in value.args[0].elts)):
            (self.frozen if _dotted(value.func) == "frozenset" else self.tables).add(name)
        elif isinstance(value, (ast.List, ast.Set)) and all(_immutable(e) for e in value.elts):
            self.tables.add(name)
        elif isinstance(value, ast.Dict) and all(k is not None and _immutable(k) for k in value.keys) and all(_immutable(v) for v in value.values):
            self.tables.add(name)


class _Gate:
    def __init__(self, base: Path, root: Path):
        self.bases = [base, root] if base != root else [base]
        self.modules: dict[Path, _Module] = {}
        self.checked: set[tuple[Path, str]] = set()
        self.imported: set[Path] = set()
        self.root = root
        self.repositories = _repositories(root)
        self.top = self.repositories[-1] if self.repositories else root
        self._names: dict[str, set[Path]] | None = None

    # ---- which file an import means ------------------------------------

    def find(self, dotted: str, folders: list[Path]) -> Path | None:
        for folder in folders:
            stem = folder.joinpath(*dotted.split(".")) if dotted else folder
            for path in [stem / "__init__.py"] + ([stem.with_suffix(".py")] if dotted else []):
                if path.is_file():
                    return path
        return None

    def module(self, path: Path) -> _Module:
        if path not in self.modules:
            try:
                tree = ast.parse(path.read_bytes())
            except (OSError, SyntaxError, ValueError):
                raise _No(f"srcly could not read {path.name}") from None
            self.modules[path] = _Module(path, tree, lambda name: self.find(name.split(".")[0], [*self.bases, path.parent]) is not None)
        return self.modules[path]

    def answers(self, name: str, folders: list[Path]) -> None:
        """Say no unless the file srcly would read for ``import name`` is the only thing that could answer it."""
        if self._names is None:
            if self.repositories:
                # Also the nearest repository and the root: a hidden folder may lie between them and the outermost.
                names, projects = _providers([self.top, self.repositories[0], self.root])
            else:
                names, projects = _providers([self.root])
                beside, more = _beside(self.root)
                for found, paths in beside.items():
                    names.setdefault(found, set()).update(paths)
                projects += more
            for project in projects:
                for renamed in _renamed(project):
                    names.setdefault(renamed, set()).add(project)
            self._names = names
        read = next((p for folder in folders for p in (folder / name, folder / f"{name}.py") if p.exists()), None)
        others = {p for p in self._names.get(name, set()) - {read} if not (p.parent / "__init__.py").is_file()}
        if read is None:
            # The folder the scan starts in, and the packages around it, can be imported from above it.
            own, folder = {self.root.name}, self.root
            while (folder / "__init__.py").is_file():
                own.add(folder.name)
                folder = folder.parent
            if others or name in own:
                raise _No(f"`import {name}` may be the project's own code, in a folder srcly cannot tell the tests use")
            return
        # A file inside a package, or a built copy, is not what a plain import of the name reaches. Nor is a folder with no
        # ``__init__.py`` when what was read is a module or a real package: Python takes those first, wherever they are.
        real = read.is_file() or (read / "__init__.py").is_file()
        # Read from the target's own project folder, the name is not taken from another project in the repository.
        base = self.bases[0]
        own = read.parent == base and (_project(base) or base.name == "src" and _project(base.parent))
        if any(not self.built(p) and not (real and p.is_dir() and not (p / "__init__.py").is_file()) and not (own and self.another_project(p))
               for p in others):
            raise _No(f"more than one file or folder could answer `import {name}`")

    def built(self, path: Path) -> bool:
        """Whether ``path`` is a built copy: in the ``build`` or ``dist`` folder of a project."""
        return any(folder.name in ("build", "dist") and _project(folder.parent) for folder in path.parents)

    def another_project(self, path: Path) -> bool:
        """Whether ``path`` is in a Python project that the target's folder is not part of."""
        for folder in path.parents:
            if _project(folder):
                return not self.bases[0].is_relative_to(folder)
            if folder == self.top:
                break
        return False

    # ---- what importing runs -------------------------------------------

    def importing(self, path: Path) -> None:
        """Every file imported on the way to ``path``, and the project files those import."""
        if path in self.imported:
            return
        self.imported.add(path)
        name = path.parent.name if path.name == "__init__.py" else path.stem
        beside = path.parent.parent if path.name == "__init__.py" else path.parent
        if any(p.suffix in (".so", ".pyd") for p in beside.glob(f"{name}.*")):
            raise _No(f"a compiled `{name}` is beside {path.name}, and Python imports that one")
        for base in self.bases:
            if path.is_relative_to(base):
                for folder in path.relative_to(base).parents:
                    if str(folder) != "." and (base / folder / "__init__.py").is_file():
                        self.importing(base / folder / "__init__.py")
                break
        tree = self.module(path).tree
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in _HOOKS:
                raise _No(f"{path.name} defines `{node.name}`, which runs without being called")
        if "__getattr__" in self.module(path).stored:
            raise _No(f"{path.name} defines a module `__getattr__`, which runs without being called")
        self.statements(path, tree.body)

    def statements(self, path: Path, body: list[ast.stmt]) -> None:
        def no(node: ast.AST, what: str):
            raise _No(f"importing {path.name} {what} at line {getattr(node, 'lineno', '?')}")

        for node in _top(body, self.module(path).types):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                self.follow(path, node)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.decorators(path, node)
                args = node.args
                annotations = [a.annotation for a in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg) if a]
                for value in (*args.defaults, *args.kw_defaults, *annotations, node.returns):
                    if value is not None:
                        self.inert(path, value)
            elif isinstance(node, ast.ClassDef):
                self.decorators(path, node)
                if node.keywords:
                    no(node, "makes a class with a metaclass or keyword")
                for base in node.bases:
                    self.inert(path, base)
                enum = any(_dotted(b).endswith(("Enum", "Flag")) for b in node.bases)
                values = any(isinstance(s, (ast.Assign, ast.AnnAssign)) and s.value is not None for s in node.body)
                if node.bases and (enum or values) and any(isinstance(s, ast.FunctionDef) and s.name in _VALUE_HOOKS for s in node.body):
                    no(node, "makes a class whose own method may run for its values")
                if enum and any(_dotted(b) not in _TYPES and not _dotted(b).endswith(("Enum", "Flag")) for b in node.bases):
                    no(node, "makes an enum with a class that may run for its values")
                if enum and any(isinstance(s, ast.FunctionDef) for s in node.body) and node.name in _loaded(self.module(path).tree.body):
                    no(node, "uses an enum with methods")
                self.statements(path, node.body)
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if not all(isinstance(t, (ast.Name, ast.Tuple, ast.List, ast.Starred)) for t in ast.walk(target) if not isinstance(t, ast.expr_context)):
                        no(node, "writes into a value")
                    if any(isinstance(t, ast.Name) and t.id in _HOOKS | {"__name__", "__builtins__", "__path__"} for t in ast.walk(target)):
                        no(node, "gives a value to a name Python itself reads")
                if isinstance(node, ast.AnnAssign):
                    self.inert(path, node.annotation)
                if node.value is not None:
                    self.inert(path, node.value)
            elif isinstance(node, ast.Expr):
                self.inert(path, node.value)
            elif not isinstance(node, ast.Pass):
                no(node, f"runs a `{type(node).__name__.lower()}`")

    def meant(self, path: Path, node: ast.AST) -> str:
        """``contextlib.contextmanager`` for the name at module level; a project's own module is never a listed one."""
        head, _, rest = _dotted(node).partition(".")
        module = self.module(path)
        means = head  # the last import of the name wins, and what it names is not looked up again
        for statement in _top(module.tree.body, module.types):
            if not isinstance(statement, (ast.Import, ast.ImportFrom)):
                continue
            for alias in statement.names:
                if (alias.asname or alias.name.split(".")[0]) != head:
                    continue
                if isinstance(statement, ast.Import):
                    means = alias.name if alias.asname else head
                elif statement.level:
                    means = f".{alias.name}"
                else:
                    means = f"{statement.module}.{alias.name}"
        if means.split(".")[0] and self.find(means.split(".")[0], [*self.bases, path.parent]):
            means = f".{means}"
        return f"{means}.{rest}".rstrip(".")

    def decorators(self, path: Path, node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        module = self.module(path)
        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            head, _, rest = _dotted(target).partition(".")
            # ``@total.setter``: ``total`` is the property made just above in the class, not a module's name.
            own_property = rest in ("setter", "deleter") and head not in module.bound
            if not own_property and (head in module.stored or self.meant(path, target) not in _TOP_DECORATORS):
                raise _No(f"importing {path.name} runs the decorator `{_dotted(target) or '?'}` at line {decorator.lineno}")
            if isinstance(decorator, ast.Call):
                for value in (*decorator.args, *(k.value for k in decorator.keywords)):
                    self.inert(path, value)

    def inert(self, path: Path, node: ast.AST) -> None:
        """An expression in a module or class body: its calls must be listed."""
        if isinstance(node, ast.Lambda):
            for default in (*node.args.defaults, *(d for d in node.args.kw_defaults if d is not None)):
                self.inert(path, default)
            return
        if isinstance(node, ast.NamedExpr):
            raise _No(f"importing {path.name} binds a name inside an expression at line {node.lineno}")
        if isinstance(node, ast.Call):
            func = node.func
            method = isinstance(func, ast.Attribute) and (
                isinstance(func.value, ast.Constant) and func.attr in _METHODS
                or isinstance(func.value, ast.Name) and func.value.id in self.module(path).frozen and func.attr in _METHODS - {"sub", "subn"}
                or isinstance(func.value, ast.Call) and _dotted(func.value.func).rsplit(".", 1)[-1] == "Path" and func.attr in ("resolve", "absolute"))
            if not method:
                name = self.meant(path, func)
                if name not in _TOP_CALLS or _dotted(func).split(".")[0] in self.module(path).stored:
                    raise _No(f"importing {path.name} calls `{_dotted(func) or '?'}` at line {node.lineno}")
                if name == "collections.defaultdict" and node.args and _dotted(node.args[0]) not in _TYPES:
                    raise _No(f"importing {path.name} hands `defaultdict` a function at line {node.lineno}")
            else:
                self.inert(path, func.value)
            if any(k.arg is None or k.arg in _CALLBACKS and not _immutable(k.value) for k in node.keywords):
                raise _No(f"importing {path.name} hands a function to a call at line {node.lineno}")
            for value in (*node.args, *(k.value for k in node.keywords)):
                self.inert(path, value)
            return
        for child in ast.iter_child_nodes(node):
            self.inert(path, child)

    def follow(self, path: Path, node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.Import):
            wanted = [(a.name, [*self.bases, path.parent]) for a in node.names]
        elif node.level:
            folder = path.parents[node.level - 1]
            wanted = [(".".join(p for p in (node.module, a.name) if p), [folder]) for a in node.names] + [(node.module or "", [folder])]
        else:
            folders = [*self.bases, path.parent]
            wanted = [(f"{node.module}.{a.name}", folders) for a in node.names] + [(node.module or "", folders)]
        for dotted, folders in wanted:
            parts = dotted.split(".")
            if parts[0] in ("antigravity", "this"):
                raise _No(f"importing {path.name} imports `{dotted}`, which does something on import")
            if parts[0] and not (isinstance(node, ast.ImportFrom) and node.level):
                self.answers(parts[0], folders)
            # Python imports each package on the way, also one that holds the rest without an ``__init__.py``.
            for end in range(1 if dotted else 0, len(parts) + 1):
                if found := self.find(".".join(parts[:end]), folders):
                    self.importing(found)

    # ---- what the call runs --------------------------------------------

    def function(self, path: Path, node: ast.FunctionDef) -> None:
        if (path, node.name + str(node.lineno)) in self.checked:
            return
        self.checked.add((path, node.name + str(node.lineno)))
        module = self.module(path)

        def no(at: ast.AST, what: str):
            raise _No(f"`{node.name}` {what} at line {getattr(at, 'lineno', node.lineno)}")

        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            if module.aliases.get(_dotted(target).split(".")[0], _dotted(target).split(".")[0]) + _dotted(target)[len(_dotted(target).split(".")[0]):] not in _DECORATORS:
                no(decorator, f"is wrapped by `{_dotted(target) or '?'}`")

        # Names bound in the function itself, and those bound only inside a comprehension, lambda or nested function.
        outer, inner = set(), set()
        local_functions: set[str] = set()
        rebound: set[str] = set()

        def collect(at: ast.AST, names: set[str]) -> None:
            for child in ast.iter_child_nodes(at):
                scoped = isinstance(child, (ast.Lambda, ast.FunctionDef, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp))
                if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
                    names.add(child.id)
                    rebound.add(child.id)
                elif isinstance(child, ast.arg):
                    names.add(child.arg)
                elif isinstance(child, ast.FunctionDef):
                    names.add(child.name)
                    local_functions.add(child.name)
                elif isinstance(child, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and child.name:
                    names.add(child.name)
                elif isinstance(child, ast.MatchMapping) and child.rest:
                    names.add(child.rest)
                if isinstance(child, ast.Assign) and isinstance(child.value, ast.Lambda):
                    local_functions.update(t.id for t in child.targets if isinstance(t, ast.Name))
                collect(child, inner if scoped else names)

        collect(node, outer)
        known = module.bound | module.again | set(dir(builtins))
        if clash := sorted(inner & known):
            no(node, f"reuses the name `{clash[0]}` inside a comprehension or nested function")
        local = outer | inner
        # A name that holds a function must never hold anything else.
        assigned: dict[str, int] = {}
        for at in ast.walk(node):
            if isinstance(at, ast.Name) and isinstance(at.ctx, ast.Store):
                assigned[at.id] = assigned.get(at.id, 0) + 1
        local_functions = {n for n in local_functions if assigned.get(n, 0) <= 1}

        parents = {child: at for at in ast.walk(node) for child in ast.iter_child_nodes(at)}

        def called(at: ast.AST) -> bool:
            return isinstance(parents.get(at), ast.Call) and parents[at].func is at

        def read_only(at: ast.Name) -> bool:
            """A use of a module's dict, list or set that cannot change it or hand it on."""
            up = parents.get(at)
            if isinstance(up, ast.Subscript) and up.value is at:
                return isinstance(up.ctx, ast.Load)
            if isinstance(up, ast.Compare):
                return True
            if isinstance(up, ast.Attribute):
                return up.attr in ("get", "keys", "values", "items", "count", "index") and called(up)
            if isinstance(up, (ast.For, ast.comprehension)):
                return up.iter is at
            return isinstance(up, ast.Call) and _dotted(up.func) in ("all", "any", "dict", "enumerate", "frozenset", "len", "list", "max", "min", "set", "sorted", "sum", "tuple") and up.func.id not in local | module.bound

        def dotted_alias(at: ast.AST) -> str:
            """``re.sub`` for ``r.sub`` after ``import re as r``; empty when the chain does not start at a listed import."""
            head, _, rest = _dotted(at).partition(".")
            if head in local or head not in module.aliases:
                return ""
            return f"{module.aliases[head]}.{rest}".rstrip(".")

        defaults = [*node.args.defaults, *(d for d in node.args.kw_defaults if d is not None)]
        if not all(_immutable(d) for d in defaults):
            no(node, "has a default that is not a plain constant")

        def visit(at: ast.AST) -> None:
            if isinstance(at, (ast.Global, ast.Nonlocal, ast.ClassDef, ast.Await, ast.Yield, ast.YieldFrom, ast.AsyncFor, ast.AsyncWith, ast.AsyncFunctionDef, ast.Import, ast.ImportFrom)):
                no(at, f"has a `{type(at).__name__.lower()}`")
            if isinstance(at, ast.With) and not all(isinstance(i.context_expr, ast.Call) and dotted_alias(i.context_expr.func) == "contextlib.suppress" for i in at.items):
                no(at, "has a `with` block")
            if isinstance(at, ast.FunctionDef) and at is not node and at.decorator_list:
                no(at, "decorates a nested function")
            if isinstance(at, ast.Name) and at.id.startswith("__") and at.id != "__name__":
                no(at, f"uses `{at.id}`")
            if isinstance(at, ast.Attribute) and at.attr.startswith("__"):
                no(at, f"reads `{at.attr}`")
            if isinstance(at, (ast.Attribute, ast.Subscript)) and isinstance(at.ctx, (ast.Store, ast.Del)):
                root = at
                while isinstance(root, (ast.Attribute, ast.Subscript)):
                    root = root.value
                if isinstance(at, ast.Attribute) or not isinstance(root, ast.Name) or root.id not in local:
                    no(at, "writes into a value it did not make")
            if isinstance(at, ast.Call):
                call(at)
                if isinstance(at.func, ast.Attribute) and dotted_alias(at.func) in _ALLOWED:
                    for child in (*at.args, *(k.value for k in at.keywords)):
                        visit(child)
                    return
            elif isinstance(at, ast.Name) and isinstance(at.ctx, ast.Load) and not called(at):
                name(at)
            elif isinstance(at, ast.Attribute) and isinstance(at.ctx, ast.Load) and not called(at):
                attribute(at)
                return
            # A local variable's annotation is not run; a nested function's are, when it is made.
            for field, value in ast.iter_fields(at):
                if field == "decorator_list" or field == "annotation" and isinstance(at, ast.AnnAssign):
                    continue
                for child in value if isinstance(value, list) else [value]:
                    if isinstance(child, ast.AST):
                        visit(child)

        def call(at: ast.Call) -> None:
            func = at.func
            if isinstance(func, ast.Name):
                if func.id in local:
                    if func.id not in local_functions:
                        no(at, f"calls `{func.id}`, which srcly cannot name,")
                elif func.id in module.functions:
                    self.function(path, module.functions[func.id])
                elif func.id in module.errors:
                    return
                elif func.id in module.aliases:
                    if module.aliases[func.id] not in _ALLOWED:
                        no(at, f"calls `{func.id}`")
                elif func.id in module.bound or func.id not in _BUILTINS | _EXCEPTIONS:
                    no(at, f"calls `{func.id}`")
            elif isinstance(func, ast.Attribute):
                head = _dotted(func).split(".")[0]
                if head and head not in local and head in module.bound and head not in module.frozen | module.tables:
                    if dotted_alias(func) not in _ALLOWED:
                        no(at, f"calls `{_dotted(func)}`")
                elif func.attr not in _METHODS:
                    no(at, f"calls `.{func.attr}()`")
            elif not isinstance(func, ast.Lambda):
                no(at, "calls the result of an expression")

        def name(at: ast.Name) -> None:
            if at.id in local or at.id in module.frozen or at.id in module.errors:
                return
            if at.id in module.tables:
                if not read_only(at):
                    no(at, f"hands on or changes the module's `{at.id}`")
            elif at.id in module.functions:
                self.function(path, module.functions[at.id])
            elif at.id in module.aliases and module.aliases[at.id] in _ALLOWED | _CONSTANTS:
                return
            elif at.id in module.bound or at.id not in _BUILTINS | _EXCEPTIONS | {"__name__", "None", "True", "False"}:
                no(at, f"reads `{at.id}`")

        def attribute(at: ast.Attribute) -> None:
            # ``str.strip`` passed to ``map``; ``math.pi``; ``re.I``. Any other attribute may be a property.
            if isinstance(at.value, ast.Name) and at.value.id in _TYPES and at.value.id not in local and at.attr in _METHODS:
                return
            if dotted_alias(at) not in _CONSTANTS:
                no(at, f"reads `{_dotted(at) or '.' + at.attr}`")

        for statement in node.body:
            visit(statement)
        for default in defaults:
            visit(default)


_DATA = frozenset("str bytes int float bool None".split())
_CONTAINERS = frozenset(
    "list List Sequence Iterable MutableSequence set Set frozenset FrozenSet dict Dict Mapping MutableMapping tuple Tuple Optional Union".split()
)


def _data_type(node: ast.AST | None) -> bool:
    """Whether Hypothesis draws plain data for this annotation."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            node = ast.parse(node.value, mode="eval").body
        except SyntaxError:
            return False
    if isinstance(node, ast.Constant):
        return node.value is None or node.value is Ellipsis
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _data_type(node.left) and _data_type(node.right)
    if isinstance(node, ast.Subscript):
        args = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        return _dotted(node.value).rsplit(".", 1)[-1] in _CONTAINERS and all(_data_type(a) for a in args)
    return isinstance(node, ast.Name) and node.id in _DATA


def why_not_runnable(root: Path, base: Path, file: str, names: list[str]) -> str:
    """
    Why a test may not call ``names`` (``function`` or ``Class.method``) of ``file``; empty when it may. ``base`` is
    the folder the test imports from.
    """
    gate = _Gate(base.resolve(), root.resolve())
    path = (root / file).resolve()
    try:
        if path.is_relative_to(base.resolve()):
            gate.answers(Path(path.relative_to(base.resolve()).parts[0]).stem, [base.resolve()])
        gate.importing(path)
        module = gate.module(path)
        for name in names:
            owner, _, short = name.rpartition(".")
            if owner:
                classes = [n for n in _top(module.tree.body, module.types) if isinstance(n, ast.ClassDef) and n.name == owner]
                found = [n for n in classes[0].body if isinstance(n, ast.FunctionDef) and n.name == short] if len(classes) == 1 else []
                assigned = {n.id for s in classes[0].body if not isinstance(s, ast.FunctionDef) for n in ast.walk(s)
                            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)} if classes else set()
                if len(found) != 1 or owner in module.again or short in assigned:
                    raise _No(f"srcly cannot tell which `{name}` the test would call")
                if [_dotted(d) for d in found[0].decorator_list] != ["staticmethod"]:
                    raise _No(f"`{name}` needs a `{owner}`, and srcly cannot tell that building one is harmless")
                if classes[0].decorator_list or classes[0].keywords or not all(_dotted(b) in ("", "object") for b in classes[0].bases):
                    raise _No(f"`{owner}` has a base or decorator that may replace `{short}`")
                node = found[0]
            elif short in module.functions:
                node = module.functions[short]
            else:
                raise _No(f"`{name}` is not defined exactly once in {path.name}")
            args = node.args
            for arg in (*args.posonlyargs, *args.args, *(a for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is None)):
                if not _data_type(arg.annotation):
                    raise _No(f"`{name}` takes `{arg.arg}`, whose type is not plain data")
            if args.vararg or args.kwarg:
                raise _No(f"`{name}` takes `*args` or `**kwargs`")
            gate.function(path, node)
    except _No as reason:
        return str(reason)
    except RecursionError:
        return "the code is nested too deeply to check"
    return ""
