"""srcly mutate's warm session: it notices a child that ends at once, and its tests see none of that."""

import ast
import json
import os
import select
import signal
import subprocess
import sys

import pytest

from app.services.mutate import command, runners

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
WARM = (runners.HERE / "warm_pytest.py").read_text()


def parts(*wanted):
    """Parts of ``warm_pytest.py``, without the file, which takes over stdin and stdout when it loads."""
    tree = ast.parse(WARM)
    tree.body = [n for n in tree.body if getattr(n, "name", "") in wanted]
    exec(compile(tree, "warm_pytest.py", "exec"), names := {"os": os, "signal": signal, "ast": ast})
    return [names[w] for w in wanted]


@pytest.fixture
def signals():
    was = signal.getsignal(signal.SIGCHLD)
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    yield
    signal.set_wakeup_fd(-1)
    signal.signal(signal.SIGCHLD, was)


def test_a_child_that_ends_wakes_the_loop(signals):
    ends = parts("Ends")[0]()
    child = subprocess.Popen([sys.executable, "-c", ""])
    try:
        assert select.select([ends.fd], [], [], 10)[0] == [ends.fd]
        ends.seen()
        ends.seen()  # nothing left to read, and no wait for more
        assert select.select([ends.fd], [], [], 0)[0] == []
    finally:
        child.wait()
        ends.off()
    assert signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL and signal.set_wakeup_fd(-1) == -1


def test_a_project_that_watches_its_own_children_keeps_its_handler(signals):
    def mine(*_):
        pass

    signal.signal(signal.SIGCHLD, mine)
    ends = parts("Ends")[0]()
    assert ends.fd is None and signal.getsignal(signal.SIGCHLD) is mine


def test_a_project_that_reads_its_signals_from_a_pipe_keeps_it(signals):
    out, into = os.pipe()
    os.set_blocking(into, False)
    signal.set_wakeup_fd(into)
    try:
        assert parts("Ends")[0]().fd is None and signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL
        assert signal.set_wakeup_fd(-1) == into
    finally:
        os.close(out)
        os.close(into)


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


def test_the_tests_see_the_signals_as_the_project_left_them(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    shop = tmp_path / "shop"
    shop.mkdir()
    monkeypatch.chdir(shop)
    (shop / "till.py").write_text("def change(paid, price):\n    return paid - price\n")
    (shop / "test_till.py").write_text(
        "import signal\n\nfrom till import change\n\n\ndef test_change():\n    assert change(5, 4) == 1\n\n\ndef test_signals():\n"
        "    assert signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL and signal.set_wakeup_fd(-1) == -1\n    assert change(4, 4) == 0\n")
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "add", "-A"], check=True)
    assert command.run("till.py:change", PYTEST, tests=["test_till.py"], fmt="json") == 0
    res = json.loads(capsys.readouterr().out)
    assert res["runner"] == "warm pytest" and not any("test_signals" in n for n in res["notes"]), res["notes"]
    assert res["counts"]["killed"] > 0
