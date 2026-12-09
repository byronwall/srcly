"""
srcly mutate's pytest plugin (``-p srcly_ran``): writes the path of each test file whose tests pytest selected,
after config such as ``addopts = -k ...`` deselected some, to the file ``$SRCLY_RAN`` names (#718).
This file imports nothing from srcly.
"""

import os


def pytest_collection_finish(session):
    out = os.environ.get("SRCLY_RAN")
    if out:
        with open(out, "w") as f:
            f.write("".join(sorted({f"{getattr(item, 'path', None) or item.fspath}\n" for item in session.items})))
