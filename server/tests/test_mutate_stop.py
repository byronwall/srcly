"""srcly mutate stops when it is told to, also while tests hang, and leaves no process and no copy behind."""

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.services.mutate import command


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM], ids=["ctrl-c", "sigterm"])
def test_a_run_that_is_stopped_does_not_run_the_hung_mutant_again(tmp_path, sig):
    shop = tmp_path / "shop"
    shop.mkdir()
    (shop / "stock.py").write_text("def restock(shelf, want):\n    added = 0\n    while shelf + added < want:\n        added += 1\n    return added\n")
    (shop / "test_stock.py").write_text(
        "import os\nfrom stock import restock\n\n\ndef test_restock():\n    with open(os.environ['STARTS'], 'a') as f:\n"
        "        f.write('x')\n    assert restock(1, 3) == 2\n")
    subprocess.run(["git", "init", "-q"], cwd=shop, check=True)
    subprocess.run(["git", "add", "-A"], cwd=shop, check=True)
    starts = tmp_path / "starts"
    server = str(Path(command.__file__).parents[3])
    run = subprocess.Popen(
        [sys.executable, "-c", f"import sys; sys.path.insert(0, {server!r})\nfrom app.cli import main\nmain()", "mutate",
         "--replace", "stock.py:added += 1::added += 0", "--cold", "--jobs", "1", "--timeout", "25", "--tests", "test_stock.py",
         "--", sys.executable, "-m", "pytest", "-q"],
        cwd=shop, env={**os.environ, "STARTS": str(starts), "SRCLY_CACHE_DIR": str(tmp_path / "cache")},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        # The baseline, the control, and the mutant, which hangs: no more starts for two seconds.
        end, n, since = time.monotonic() + 60, 0, time.monotonic()
        while time.monotonic() < end and (n < 3 or time.monotonic() - since < 2):
            if (now := len(starts.read_text()) if starts.exists() else 0) != n:
                n, since = now, time.monotonic()
            time.sleep(0.05)
        assert n >= 3 and run.poll() is None
        t = time.monotonic()
        run.send_signal(sig)
        assert run.wait(timeout=40) == 128 + sig
        assert time.monotonic() - t < 10
        assert len(starts.read_text()) == n
    finally:
        run.kill()
        run.wait()


SHOP = "\n\n\n".join(f"def {name}(n):\n    return n + {k}" for name, k in (("boxes", 1), ("labels", 2), ("stamps", 3))) + "\n"
# Each test logs when it starts and ends. It lets a wrong result pass, so every mutant survives in memory, and hangs,
# with a child process of its own, where HANG says: on a wrong result (a mutant), on an error (a control), or, once one
# whole run has passed, in every run (the check that the tests pass beside each other).
TESTS = """import os, subprocess, sys
import pytest
import shop

HANG, LOG = os.environ.get("HANG"), os.environ["LOG"]


def log(text):
    with open(LOG, "a") as f:
        f.write(text + "\\n")


def hang():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(90)"])
    log(f"pid {child.pid}")
    child.wait()


@pytest.mark.parametrize("name, want", [("boxes", 3), ("labels", 4), ("stamps", 5)])
def test_shop(name, want):
    log("start")
    log(f"pid {os.getpid()}")
    try:
        if HANG == "beside" and open(LOG).read().count("end") >= 3:
            hang()
        try:
            got = getattr(shop, name)(2)
        except Exception:
            if HANG == "control":
                hang()
            raise
        if got != want and HANG == "mutant":
            hang()
    finally:
        log("end")
"""
# Copies always pay here: the tests are too short for srcly to choose them by itself.
RUN = "import sys; sys.path.insert(0, {server!r})\nfrom app.services.mutate import command\ncommand._worth_copies = lambda *a: True\ncommand.PAYS = 0\nfrom app.cli import main\nmain()"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM], ids=["ctrl-c", "sigterm"])
@pytest.mark.parametrize("how, hang", [("--cold", "beside"), ("--cold", "control"), ("--cold", "mutant"),
                                       ("--confirm", "beside"), ("--confirm", "control"), ("--confirm", "mutant")])
def test_a_stop_while_tests_hang_side_by_side_leaves_nothing(tmp_path, how, hang, sig):
    shop, temp, log = tmp_path / "shop", tmp_path / "temp", tmp_path / "log"
    shop.mkdir()
    temp.mkdir()
    (shop / "shop.py").write_text(SHOP)
    (shop / "test_shop.py").write_text(TESTS)
    subprocess.run(["git", "init", "-q"], cwd=shop, check=True)
    subprocess.run(["git", "add", "-A"], cwd=shop, check=True)
    srcly = [sys.executable, "-c", RUN.format(server=str(Path(command.__file__).parents[3])), "mutate"]
    env = {**os.environ, "LOG": str(log), "TMPDIR": str(temp), "SRCLY_CACHE_DIR": str(tmp_path / "cache")}
    cmd = ["--in", "shop.py", "--tests", "test_shop.py", "--jobs", "3", "--", sys.executable, "-m", "pytest", "-q"]
    if how == "--confirm":
        subprocess.run([*srcly, "--no-confirm", *cmd], cwd=shop, env=env, check=True, capture_output=True, timeout=60)
        log.unlink()
        cmd = ["--jobs", "3"]
    out = open(tmp_path / "out", "w+")
    run = subprocess.Popen([*srcly, how, *cmd], cwd=shop, env=env | {"HANG": hang}, stdout=out, stderr=out)
    text = ""
    try:
        end, since = time.monotonic() + 60, time.monotonic()
        while time.monotonic() < end and (text.count("start") - text.count("end") < 3 or time.monotonic() - since < 0.5):
            if (now := log.read_text() if log.exists() else "") != text:
                text, since = now, time.monotonic()
            time.sleep(0.05)
        assert text.count("start") - text.count("end") == 3 and run.poll() is None, (tmp_path / "out").read_text()
        t = time.monotonic()
        run.send_signal(sig)
        assert run.wait(timeout=40) == 128 + sig
        assert time.monotonic() - t < 4  # the tests' own limit is 5 s or more
        time.sleep(0.5)
        after = log.read_text()
        assert after.count("start") == text.count("start")  # nothing ran after the stop
        assert not [p for p in map(int, re.findall(r"pid (\d+)", after)) if _alive(p)]
        assert list(temp.iterdir()) == []
        assert not [p for p in Path("/tmp").glob("srcly-*") if p.is_symlink() and str(temp) in os.readlink(p)]
    finally:
        run.kill()
        run.wait()
        out.close()
