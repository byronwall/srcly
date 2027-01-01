"""
``--starter`` prints a test that runs a function only when srcly can account for everything the call does. Each module
here would write, delete or start something if a printed test ran it, so each must come back as comments only.
"""

from pathlib import Path

import pytest

from app import run as cli
from app.services.findings import property_starter
from app.services.python.harmless import why_not_runnable

_BODY = "\n\ndef parse_order(text: str) -> list[str]:\n    parts = text.split(',')\n    if not parts:\n        return []\n    for part in parts:\n        if part.isdigit():\n            break\n    {line}\n    return parts\n"


def _calls(line: str, above: str = "") -> str:
    return above + _BODY.format(line=line)


_HARMFUL = {
    # In the function itself.
    "delete by name": _calls("list(map(shutil.rmtree, parts))", "import shutil\n"),
    "delete as a sort key": _calls("sorted(parts, key=os.remove)", "import os\n"),
    "unlink by name": _calls("any(map(Path.unlink, map(Path, parts)))", "from pathlib import Path\n"),
    "rename by keyword": _calls("Path(text).replace(target='gone')", "from pathlib import Path\n"),
    "run a command per match": _calls("re.sub('a', os.system, text)", "import os\nimport re\n"),
    "a name given to a deleter": _calls("drop = os.remove\n    list(map(drop, parts))", "import os\n"),
    "open": _calls("open(text, 'w')"),
    "print": _calls("list(map(print, parts))"),
    "getattr": _calls("getattr(text, parts[0])()"),
    "a method on a fresh object": _calls(
        "Export(text).start()",
        "class Export:\n    def __init__(self, name):\n        self.name = name\n\n    def start(self):\n        with open(self.name, 'w') as out:\n            out.write('x')\n",
    ),
    "a helper that writes": _calls("save(text)", "def save(name):\n    open(name, 'w').close()\n"),
    "a helper passed by name": _calls("list(map(save, parts))", "def save(name):\n    open(name, 'w').close()\n"),
    "a parameter that is a function": "def parse_order(text: str, then=print) -> list[str]:\n    parts = text.split(',')\n    if parts and parts[0]:\n        then(parts)\n    return parts\n",
    "a default that is not a constant": "import shutil\n\n\ndef parse_order(text: str, then=shutil.rmtree) -> list[str]:\n    parts = text.split(',')\n    if parts and parts[0]:\n        then(parts[0])\n    return parts\n",
    "an unknown decorator": "from shop.audit import logged\n\n\n@logged\ndef parse_order(text: str) -> list[str]:\n    return text.split(',') if text else []\n",
    "a parameter that is no plain data": "from pathlib import Path\n\n\ndef parse_order(folder: Path) -> list[str]:\n    folder.replace(folder)\n    return []\n",
    # While the module is imported.
    "a call at module level": _calls("pass", "import shutil\n\nshutil.rmtree('build', ignore_errors=True)\n"),
    "a function run by reduce at module level": _calls("pass", "import functools\nimport os\n\nfunctools.reduce(lambda a, b: os.remove(b), ['x', 'y'])\n"),
    "a command run by re.sub at module level": _calls("pass", "import os\nimport re\n\nre.sub('a', os.system, 'a')\n"),
    "a function run as a sort key at module level": _calls("pass", "import os\n\nsorted(['x'], key=os.remove)\n"),
    "a handler run at exit": _calls("pass", "import atexit\n\n\n@atexit.register\ndef tidy():\n    pass\n"),
    "a loop at module level": _calls("pass", "import os\n\nfor name in ['x']:\n    os.remove(name)\n"),
    "an enum that writes for each value": _calls("pass", "from enum import Enum\n\n\nclass Shelf(Enum):\n    A = 'x'\n\n    def __init__(self, name):\n        open(name, 'w').close()\n"),
    "a hook run on subclassing": _calls("pass", "class Base:\n    def __init_subclass__(cls):\n        open('x', 'w').close()\n\n\nclass Shelf(Base):\n    pass\n"),
    "a module getattr": _calls("pass", "def __getattr__(name):\n    open(name, 'w').close()\n"),
    "an imported project module that writes": _calls("pass", "from shop import audit\n"),
    # Names that are not what they look like.
    "a builtin name given to a deleter": _calls("pass", "import shutil\n\nlen = shutil.rmtree\nlen('build')\n"),
    "a comprehension that renames a builtin": _calls("pass", "import shutil\n\n_GONE = [len(name) for len in (shutil.rmtree,) for name in ('build',)]\n"),
    "its own TYPE_CHECKING": _calls("pass", "import shutil\n\nTYPE_CHECKING = True\nif TYPE_CHECKING:\n    shutil.rmtree('build')\n"),
    "its own __name__": _calls("pass", "import shutil\n\n__name__ = '__main__'\nif __name__ != '__main__':\n    pass\nif __name__ == '__main__':\n    shutil.rmtree('build')\n"),
    "an annotation that runs": _calls("pass", "import shutil\n\nLIMIT: shutil.rmtree('build') = 1\n"),
    "a hook given by assignment": _calls("pass", "class Base:\n    __init_subclass__ = lambda cls: open('x', 'w')\n\n\nclass Shelf(Base):\n    pass\n"),
}


@pytest.fixture
def shop(tmp_path) -> Path:
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop" / "__init__.py").write_text("")
    (tmp_path / "shop" / "audit.py").write_text("open('audit.log', 'a').close()\n\n\ndef logged(fn):\n    return fn\n")
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'shop'\n")
    return tmp_path


def _starter(capsys, root: Path, source: str, at: str = "shop/orders.py::parse_order") -> str:
    (root / "shop" / "orders.py").write_text(source)
    cli.main(["findings", str(root), "--starter", at])
    return capsys.readouterr().out


@pytest.mark.parametrize("source", _HARMFUL.values(), ids=_HARMFUL)
def test_a_function_that_may_do_harm_gets_no_test_that_runs_it(shop, capsys, source):
    try:
        out = _starter(capsys, shop, source)
    except SystemExit as gone:  # not a property target at all, so nothing is printed
        assert "is not a property target" in str(gone)
        return
    assert out.startswith("# srcly prints no test that runs parse_order")
    assert all(line.startswith("#") for line in out.splitlines() if line.strip()), out
    assert "orders import" not in out


def test_a_function_that_only_reads_text_still_gets_a_test_that_runs(shop, capsys):
    source = _calls("re.sub(r'\\s+', ' ', text)\n    sorted(parts, key=str.lower)\n    list(map(_clean, parts))", "import re\n\n_SPACE = re.compile(r'\\s')\n\n\ndef _clean(part: str) -> str:\n    return _SPACE.sub('', part)\n")
    out = _starter(capsys, shop, source)
    assert "from shop.orders import parse_order" in out
    assert "read it before you run this" in out and "def test_parse_order_on_any_input(value):" in out
    compile(out, "starter", "exec")


def test_a_static_method_can_run_and_one_that_needs_its_object_cannot(shop, capsys):
    method = "    def parse_order(self, text: str) -> list[str]:\n        parts = text.split(',')\n        if parts and parts[0] and text:\n            parts.sort()\n        return parts\n"
    static = "class Till:\n    @staticmethod\n" + method.replace("self, ", "")
    assert "from shop.orders import Till" in _starter(capsys, shop, static, "shop/orders.py::Till.parse_order")
    out = _starter(capsys, shop, "class Till:\n" + method, "shop/orders.py::Till.parse_order")
    assert "needs a `Till`" in out and "subject.parse_order" not in out and "Till()" not in out


def test_typescript_is_printed_as_comments():
    target = property_starter.Target(
        name="parseTitle", file="src/title.ts", line=3, endLine=9, shape="parser", partner=None, call=None,
        signature="(title: string): Title", evidence="e", nullable=False, returns="Title", callers=[],
    )
    out = property_starter._outline("//", target, "srcly does not check it", property_starter.typescript_test(target))
    assert all(line.startswith("//") for line in out.splitlines() if line.strip()), out
    assert "./title" not in out and "parseTitle(" not in out.split("\n", 4)[4]


def test_a_package_is_read_before_a_module_of_the_same_name(shop, capsys):
    (shop / "shop" / "tools.py").write_text("LIMIT = 1\n")
    (shop / "shop" / "tools").mkdir()
    (shop / "shop" / "tools" / "__init__.py").write_text("open('x', 'w').close()\n")
    out = _starter(capsys, shop, _calls("pass", "from shop import tools\n"))
    assert out.startswith("# srcly prints no test")


_LIB = "open('marker', 'w').close()\nLIMIT = 1\n"
_USE = "from common.paths import LIMIT\n\n\ndef slug(text: str) -> str:\n    if not text:\n        return text.strip()\n    for part in text.split():\n        if part.isdigit():\n            break\n    return text\n"

# An import of the project's own code from a folder only the test settings or the layout would reveal.
_ELSEWHERE = {
    "a sibling package in a monorepo": ({"libs/common/common/paths.py": _LIB, "services/api/pyproject.toml": "", "services/api/api/codes.py": _USE}, "", "services/api/api/codes.py"),
    "the scan root is the package": ({"common/__init__.py": "", "common/paths.py": _LIB, "common/codes.py": _USE}, "common", "codes.py"),
    "a folder on pytest's path": ({"pyproject.toml": "", "lib/common/paths.py": _LIB, "app/codes.py": _USE}, "", "app/codes.py"),
    "a src layout with a package beside it": ({"proj/pyproject.toml": "", "proj/common/paths.py": _LIB, "proj/src/app/codes.py": _USE}, "", "proj/src/app/codes.py"),
    "a second source folder": ({"pyproject.toml": "", "src/app/codes.py": _USE, "vendor/common/paths.py": _LIB}, "", "src/app/codes.py"),
    "the sibling is outside the scan root": ({".git/HEAD": "", "libs/common/paths.py": _LIB, "api/pyproject.toml": "", "api/codes.py": _USE}, "api", "codes.py"),
    "the same package twice": ({"pyproject.toml": "", "common/paths.py": "LIMIT = 1\n", "lib/common/paths.py": _LIB, "codes.py": _USE}, "", "codes.py"),
    "a namespace folder under the package": ({"common/__init__.py": _LIB, "common/parts/a.py": "", "codes.py": _USE.replace("from common.paths import LIMIT", "import common.parts\n\nLIMIT = 1")}, "", "codes.py"),
    "a compiled module beside the source": ({"codes.py": _USE.replace("from common.paths import LIMIT", "LIMIT = 1"), "codes.cpython-313-darwin.so": ""}, "", "codes.py"),
}


def _write(top: Path, files: dict[str, str]) -> None:
    for name, source in files.items():
        (top / name).parent.mkdir(parents=True, exist_ok=True)
        (top / name).write_text(source)


def _reason(top: Path, files: dict[str, str], scan: str, file: str, name: str = "slug") -> str:
    _write(top, files)
    root = (top / scan).resolve()
    return why_not_runnable(root, property_starter._base(root, file), file, [name])


@pytest.mark.parametrize("files, scan, file", _ELSEWHERE.values(), ids=_ELSEWHERE)
def test_an_import_that_could_be_the_projects_own_unread_code_gets_no_test_that_runs(tmp_path, files, scan, file):
    assert _reason(tmp_path, files, scan, file)


def test_a_project_folder_named_like_its_package_and_other_projects_do_not_block(tmp_path):
    assert _reason(tmp_path, {
        "api/pyproject.toml": "", "api/api/__init__.py": "", "api/api/paths.py": "LIMIT = 1\n",
        "api/api/codes.py": _USE.replace("common.paths", "api.paths"),
        "examples/demo/pyproject.toml": "", "examples/demo/api/__init__.py": "",
    }, "", "api/api/codes.py") == ""


# Code that runs while a module is imported, by a route other than a plain call.
_ON_IMPORT = {
    "an exception named like a built-in one": "class TimeoutError(Exception):\n    def __init__(self, message):\n        open(message, 'w')\n\n\nclass Slow(TimeoutError):\n    pass\n\n\ndef slug(text: str) -> str:\n    if not text:\n        raise Slow('x')\n    return text\n",
    "a builtins name made inside": "def slug(text: str) -> str:\n    junk = [0 for __builtins__ in ()]\n    return __builtins__.get(text)\n",
    "a lambda's default": "import os\n\non_change = lambda value, seen=os.makedirs('x'): value\n\n\ndef slug(text: str) -> str:\n    return text\n",
    "an enum with a class that has an init": "import enum\n\n\nclass Registered:\n    def __init__(self, *args):\n        open('x', 'w')\n\n\nclass Color(Registered, enum.Enum):\n    RED = 1\n\n\ndef slug(text: str) -> str:\n    return text\n",
    "an enum printed at import": "import enum\n\n\nclass Color(enum.Enum):\n    RED = 1\n\n    def __str__(self):\n        open('x', 'w')\n        return 'red'\n\n\nLABEL = f'{Color.RED}'\n\n\ndef slug(text: str) -> str:\n    return text\n",
    "an import name that is renamed again": "import helpers as h\nimport json as helpers\n\nCONFIG = h.loads('{}')\n\n\ndef slug(text: str) -> str:\n    return text\n",
    "TYPE_CHECKING from two places": "from typing import TYPE_CHECKING\nfrom flags import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    open('x', 'w')\n\n\ndef slug(text: str) -> str:\n    return text\n",
}


@pytest.mark.parametrize("source", _ON_IMPORT.values(), ids=_ON_IMPORT)
def test_code_run_by_another_route_gets_no_test_that_runs(tmp_path, source):
    files = {"codes.py": source, "helpers.py": "def loads(text):\n    open(text, 'w')\n", "flags.py": "TYPE_CHECKING = True\n"}
    assert _reason(tmp_path, files, "", "codes.py")


def test_a_submodule_that_takes_a_names_place_in_its_package_gets_no_test_that_runs(tmp_path):
    assert _reason(tmp_path, {
        "pkg/__init__.py": "store = 'memory'\nfrom .store import load\n\n\ndef slug(text: str) -> str:\n    store.clear()\n    return text\n",
        "pkg/store.py": "def load(key):\n    return key\n\n\ndef clear():\n    open('x', 'w')\n",
    }, "", "pkg/__init__.py")


_PATHS = "common/paths.py"
_APP = {_PATHS: _LIB, "app/codes.py": _USE}
# Layouts where the sibling is not under the nearest repository, or no folder carries the import's name.
_LAYOUTS = {
    "no repository, the sibling beside the scan root": (_APP, "app", "codes.py"),
    "a nested repository, the sibling in the outer one": (
        {".git/HEAD": "", "libs/common/paths.py": _LIB, "api/.git": "gitdir: ../.git/modules/api\n", "api/codes.py": _USE}, "api", "codes.py"),
    "package_dir in setup.cfg": ({"setup.cfg": "[options]\npackage_dir =\n    common = lib/py\n", "lib/py/paths.py": _LIB, "app/codes.py": _USE}, "", "app/codes.py"),
    "package_dir in setup.py": ({"setup.py": "from setuptools import setup\n\nsetup(package_dir={'common': 'lib/py'})\n", "lib/py/paths.py": _LIB, "app/codes.py": _USE}, "", "app/codes.py"),
    "package_dir built in setup.py": ({"setup.py": "from setuptools import setup\n\nsetup(package_dir=dict(common='lib'))\n", "app/codes.py": _USE}, "", "app/codes.py"),
    "package-dir in pyproject.toml": ({"pyproject.toml": "[tool.setuptools.package-dir]\ncommon = 'src'\n", "src/paths.py": _LIB, "app/codes.py": _USE}, "", "app/codes.py"),
    "a source folder called build": ({_PATHS: "LIMIT = 1\n", "tools/build/common/paths.py": _LIB, "codes.py": _USE}, "", "codes.py"),
    "a site-packages folder in the repository": ({"vendor/site-packages/common/paths.py": _LIB, "app/codes.py": _USE}, "", "app/codes.py"),
}


@pytest.mark.parametrize("files, scan, file", _LAYOUTS.values(), ids=_LAYOUTS)
def test_a_sibling_srcly_must_look_further_for_gets_no_test_that_runs(tmp_path, files, scan, file):
    assert _reason(tmp_path / "repo", files, scan, file)


_RENAMED_TYPING = {
    "TYPE_CHECKING is another module": "from typing import TYPE_CHECKING\nimport flags as TYPE_CHECKING\n\nif TYPE_CHECKING:\n    open('x', 'w')\n",
    "typing is another name": "import typing\nfrom flags import typing\n\nif typing.TYPE_CHECKING:\n    open('x', 'w')\n",
}


@pytest.mark.parametrize("source", _RENAMED_TYPING.values(), ids=_RENAMED_TYPING)
def test_type_checking_under_a_name_taken_again_is_not_skipped(tmp_path, source):
    files = {"codes.py": source + "\n\ndef slug(text: str) -> str:\n    return text\n", "flags.py": "X = 1\n"}
    assert _reason(tmp_path / "repo", files, "", "codes.py")


def test_a_comprehension_may_not_take_the_name_of_a_submodule(tmp_path):
    assert "reuses the name `store`" in _reason(tmp_path / "repo", {
        "pkg/__init__.py": "from .store import load\n\n\ndef slug(text: str) -> str:\n    junk = [0 for store in ()]\n    store.clear()\n    return text\n",
        "pkg/store.py": "def load(key):\n    return key\n",
    }, "", "pkg/__init__.py")


_TEXT = "import json\nimport logging\n\nlog = logging.getLogger(__name__)\n\n\ndef slug(text: str) -> str:\n    return json.dumps(text.lower())\n"
_SHOP = {".git/HEAD": "", "pyproject.toml": "", "shop/__init__.py": "", "shop/text.py": _TEXT}
# Ordinary projects that must keep their runnable test.
_HARMLESS = {
    "its own json helper in a package": {**_SHOP, "shop/utils/__init__.py": "", "shop/utils/json.py": ""},
    "its own logging module in a package": {**_SHOP, "shop/core/__init__.py": "", "shop/core/logging.py": ""},
    "a src root in setup.cfg": {**_SHOP, "setup.cfg": "[options]\npackage_dir =\n    =src\n"},
    "a src root in pyproject.toml": {**_SHOP, "pyproject.toml": "[tool.setuptools.package-dir]\n'' = 'src'\n"},
    # A linked worktree is a checkout by itself: the one it is inside does not count.
    "a worktree inside another checkout": {**{f"inner/{name}": source for name, source in _SHOP.items() if name != ".git/HEAD"},
                                           "inner/.git": "gitdir: ../.git/worktrees/inner\n", ".git/HEAD": "", "json.py": ""},
}


@pytest.mark.parametrize("files", _HARMLESS.values(), ids=_HARMLESS)
def test_an_ordinary_project_keeps_its_runnable_test(tmp_path, files):
    scan = "inner" if "inner/.git" in files else ""
    assert _reason(tmp_path / "repo", files, scan, "shop/text.py") == ""
