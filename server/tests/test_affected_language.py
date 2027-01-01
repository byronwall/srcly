"""The tests that import a file come from the import graph of its own language: the same tests, and never an old answer."""

import subprocess

import pytest

from app.services import affected
from app.services.capabilities import links
from app.services.deps import graph

FILES = {
    "shop/__init__.py": "from shop.cart import total\n",
    "shop/cart.py": "def total(xs):\n    return sum(xs)\n",
    "tests/test_cart.py": "from shop import total\n\n\ndef test_total():\n    assert total([1]) == 1\n",
    "tests/test_other.py": "def test_other():\n    assert True\n",
    "web/cart.ts": "export const total = (xs: number[]) => xs.length;\n",
    "web/index.ts": 'export { total } from "./cart";\n',
    "web/cart.test.ts": 'import { total } from "./index";\ntest("total", () => total([]));\n',
    "web/mock.test.ts": 'vi.mock("./cart");\n',
}
PY, TS = ["shop/cart.py"], ["web/cart.ts"]


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    top = tmp_path / "shop"
    for name, text in FILES.items():
        (top / name).parent.mkdir(parents=True, exist_ok=True)
        (top / name).write_text(text)
    return top


@pytest.fixture
def built(monkeypatch):
    """The language of each graph that was built."""
    seen, build = [], graph.build_dependency_graph

    def watched(root, use_cache=True, language=None):
        seen.append(language)
        return build(root, use_cache, language)

    monkeypatch.setattr(graph, "build_dependency_graph", watched)
    return seen


def _whole(monkeypatch, root, files):
    """The answer from the graph of every language."""
    with monkeypatch.context() as m:
        m.setattr(links, "imports", lambda root, language=None: links._build(root)[0])
        return affected.importers(root, files)


@pytest.mark.parametrize("files, tests", [(PY, ["tests/test_cart.py"]), (TS, ["web/cart.test.ts", "web/mock.test.ts"]),
                                          (PY + TS, ["tests/test_cart.py", "web/cart.test.ts", "web/mock.test.ts"])], ids=["py", "ts", "both"])
def test_one_language_gives_the_same_tests(shop, monkeypatch, built, files, tests):
    got = affected.importers(shop, files)
    assert built == [None if len(files) > 1 else "py" if files is PY else "ts"]
    assert sorted(got) == tests and got == _whole(monkeypatch, shop, files)


def test_a_python_file_reads_no_typescript(shop, monkeypatch):
    def no(*a, **kw):
        raise AssertionError("it read TypeScript")

    monkeypatch.setattr(graph, "build_ts_edges", no)
    assert sorted(affected.importers(shop, PY)) == ["tests/test_cart.py"]


@pytest.mark.parametrize("first", [None, "py"], ids=["after the whole graph", "after the Python graph"])
def test_a_new_changed_or_deleted_test_is_seen(shop, built, first):
    links.imports(shop, first)
    assert sorted(affected.importers(shop, PY)) == ["tests/test_cart.py"] and built == [first]  # kept from before

    (shop / "tests/test_new.py").write_text("import shop.cart\n")
    assert sorted(affected.importers(shop, PY)) == ["tests/test_cart.py", "tests/test_new.py"]
    (shop / "tests/test_other.py").write_text("from shop.cart import total\n\n\ndef test_other():\n    assert total([]) == 0\n")
    assert sorted(affected.importers(shop, PY)) == ["tests/test_cart.py", "tests/test_new.py", "tests/test_other.py"]
    (shop / "tests/test_cart.py").unlink()
    assert sorted(affected.importers(shop, PY)) == ["tests/test_new.py", "tests/test_other.py"]
    (shop / "shop/cart.py").rename(shop / "shop/basket.py")
    assert "tests/test_new.py" not in affected.importers(shop, ["shop/basket.py"])
    assert built == [first, "py", "py", "py", "py"]


def test_the_links_of_one_language_never_stand_for_the_whole(shop, built):
    affected.importers(shop, PY)
    assert "web/cart.ts" in links.imports(shop) and built == ["py", None]


def test_a_link_named_as_the_other_language_hides_no_test(shop, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=shop, check=True)
    (shop / ".gitignore").write_text("tests/test_cart.py\n")
    (shop / "alias.ts").symlink_to("tests/test_cart.py")
    got = affected.importers(shop, PY)
    assert sorted(got) == ["tests/test_cart.py"] and got == _whole(monkeypatch, shop, PY)


@pytest.mark.parametrize("between", [None, "py"], ids=["the whole graph", "the Python graph"])
def test_links_from_before_another_build_do_not_come_back(shop, between):
    """The folder a link leads to is no part of the key, so only a build for another state of the repo drops the old links."""
    for name in ("a", "b"):
        (shop / name).mkdir()
        (shop / name / "impl.ts").write_text("export const x = 1;\n")
    (shop / "current").symlink_to("a")
    (shop / "web/index.ts").write_text('export { x } from "../current/impl";\n')
    (shop / "web/x.test.ts").write_text('import { x } from "./index";\ntest("x", () => x);\n')
    assert sorted(affected.importers(shop, ["a/impl.ts"])) == ["web/x.test.ts"]
    (shop / "current").unlink()
    (shop / "current").symlink_to("b")
    (shop / "web/new.ts").write_text("")
    links.imports(shop, between)
    (shop / "web/new.ts").unlink()
    assert sorted(affected.importers(shop, ["b/impl.ts"])) == ["web/x.test.ts"]
