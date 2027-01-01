"""
``--starter`` prints a test that runs a function only when srcly can account for everything the call does. Each module
here would write, delete or start something if a printed test ran it, so each must come back as comments only.
"""

from pathlib import Path

import pytest

from app import run as cli
from app.services.findings import property_starter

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
