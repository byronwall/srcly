"""srcly mutate's warm session: what a file runs at import, by which srcly tells whether a mutant changes it."""

import ast

from app.services.mutate import runners

WARM = (runners.HERE / "warm_pytest.py").read_text()


def parts(*wanted):
    """Parts of ``warm_pytest.py``, without the file, which takes over stdin and stdout when it loads."""
    tree = ast.parse(WARM)
    tree.body = [n for n in tree.body if getattr(n, "name", "") in wanted]
    exec(compile(tree, "warm_pytest.py", "exec"), names := {"ast": ast})
    return [names[w] for w in wanted]


def test_what_runs_at_import_is_read_without_the_bodies():
    _, outline = parts("_Strip", "_outline")
    src = ("LIMIT = 3\n\n\n@wrap(LIMIT)\ndef shelf(a, b=LIMIT, *, c: int = 2) -> int:\n    class Inner:\n        x = 1\n"
           "    return a\n\n\nclass Book:\n    pages = 9\n\n    async def read(self, n=pages):\n        return n\n")
    for body in ("    return a\n", "        x = 1\n", "        return n\n"):
        assert outline(src.replace(body, body.replace("1", "7").replace("return ", "return not "))) == outline(src)
    for part in ("LIMIT = 3", "wrap(LIMIT)", "b=LIMIT", "int = 2", "-> int", "pages = 9", "n=pages"):
        assert outline(src.replace(part, part.replace("3", "4").replace("LIMIT)", "0)").replace("=LIMIT", "=5")
                                   .replace("2", "6").replace("-> int", "-> str").replace("9", "8")
                                   .replace("n=pages", "n=1"))) != outline(src), part
