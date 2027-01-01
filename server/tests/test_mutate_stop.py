"""srcly mutate stops when it is told to, also while a mutant hangs."""

import os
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
