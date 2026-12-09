"""
srcly mutate's pytest plugin (``-p srcly_ran``): appends the path of each test file that has a test that ran to the
file ``$SRCLY_RAN`` names (#718). A test ran when its body was called and did not skip (an expected failure,
``xfail``, ran): config such as ``addopts = -k ...`` deselects tests, and a ``skip`` mark or ``pytest.skip()`` skips
them. The file is the one pytest collected the test from, not where an inherited method is defined. One line per test,
appended, so pytest-xdist's workers do not overwrite each other; srcly reads the lines as a set. This file imports
nothing from srcly.
"""

import os

_root = None


def pytest_configure(config):
    global _root
    _root = config.rootpath
    if out := os.environ.get("SRCLY_RAN"):
        open(out, "a").close()  # the plugin loaded: an empty file means no test ran


def pytest_runtest_logreport(report):
    out = os.environ.get("SRCLY_RAN")
    if out and _root is not None and report.when == "call" and (not report.skipped or hasattr(report, "wasxfail")):
        # The node id's file part is relative to the rootdir (it can start with `..`); srcly resolves it.
        with open(out, "a") as f:
            f.write(f"{_root / report.nodeid.split('::', 1)[0]}\n")
