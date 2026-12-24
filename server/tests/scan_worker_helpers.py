"""
Module-level analyze functions for scan worker tests.

Workers get the function by name, so it must be importable from a fresh
interpreter (no closures or lambdas).
Behavior is keyed off the file name.
"""

import os
import re
import signal
import time
from pathlib import Path


def fake_analyze(path: str):
    name = Path(path).name
    if name.startswith("hang"):
        time.sleep(60)
    if name.startswith("crash"):
        os._exit(3)
    if name.startswith("error"):
        return {"error": "boom", "filename": path}
    if name.startswith("sigint"):
        return {"sigint_ignored": signal.getsignal(signal.SIGINT) == signal.SIG_IGN, "filename": path}
    if name.startswith("big"):
        return {"payload": "x" * (1024 * 1024), "filename": path}
    if name.startswith("slow"):
        time.sleep(0.3)
    if name.startswith("busy"):
        end = time.process_time() + 0.2
        while time.process_time() < end:
            pass
    return {"pid": os.getpid(), "filename": path}


def slow_boot() -> None:
    time.sleep(0.6)


def broken_boot() -> None:
    os._exit(7)


def fake_node_analyze(path: str):
    """Like ``fake_analyze`` but returns the file's node, as a scan needs."""
    from app.services.analysis import analyze_file_node

    if Path(path).name.startswith("hang"):
        time.sleep(60)
    return analyze_file_node(path)


def fake_tree_analyze(path: str):
    """Real nodes; ``slow*`` files finish late and ``error*`` files fail."""
    from app.services.analysis import analyze_file_node

    name = Path(path).name
    if name.startswith("slow"):
        time.sleep(0.3)
    if name.startswith("error"):
        return {"error": "boom", "filename": path}
    return analyze_file_node(path)


def endless_analyze(path: str):
    """Never returns. ``native*`` files hang inside C code that holds the interpreter lock, so no other thread runs."""
    Path(path).write_text(str(os.getpid()))
    if Path(path).name.startswith("native"):
        re.match(r"(a+)+$", "a" * 60 + "b")
    while True:
        pass


if __name__ == "__main__":  # a scan for a test to kill: <file> <timeout>
    import sys

    from app.services.scan_workers import run_file_analyses
    from scan_worker_helpers import endless_analyze as analyze

    run_file_analyses([sys.argv[1]], timeout_seconds=float(sys.argv[2]), max_workers=1, analyze_fn=analyze)
