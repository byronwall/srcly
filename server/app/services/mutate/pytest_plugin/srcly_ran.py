"""
srcly mutate's pytest plugin (``-p srcly_ran``): appends the path of each test file that has a test that ran to the
file ``$SRCLY_RAN`` names (#718). A test ran when its body was called and did not skip (an expected failure,
``xfail``, ran): config such as ``addopts = -k ...`` deselects tests, and a ``skip`` mark or ``pytest.skip()`` skips
them. The file is ``item.path``, the one pytest collected the test from: not where an inherited method is defined,
and not parsed from the node id, which has no file part for a test outside the rootdir. One line per test, appended,
so pytest-xdist's workers do not overwrite each other; srcly reads the lines as a set. It also appends the node id of
each test that failed or errored (in setup, call or teardown) to the file ``$SRCLY_FAILED`` names, so a kill names its
tests. This file imports nothing from srcly.
"""

import os

import pytest


def pytest_configure(config):
    for name in ("SRCLY_RAN", "SRCLY_FAILED"):
        if out := os.environ.get(name):
            open(out, "a").close()  # the plugin loaded: an empty file means no test ran, or none failed


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    out = os.environ.get("SRCLY_RAN")
    if out and report.when == "call" and (not report.skipped or hasattr(report, "wasxfail")):
        with open(out, "a") as f:
            f.write(f"{item.path}\n")
    failed = os.environ.get("SRCLY_FAILED")
    if failed and report.failed:
        with open(failed, "a") as f:
            f.write(f"{report.nodeid}\n")
