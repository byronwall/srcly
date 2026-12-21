"""Data-flow rule cells (C8): measured only in the data-flow program; N/A with the saved signals' own reason when they
are not current; a file no data-flow check reads (``.py``) is N/A without making its folder partial.

Signals come as ``dataflow.signals.snapshot`` builds them: ``ok`` with the engine result, or ``na`` with why.
"""

from pathlib import Path

from app.services.dataflow.signals import NOT_RUN, Signals
from app.services.findings import surface
from app.services.findings.model import FindingsResult
from app.services.findings.projection import Projection
from tests.test_dataflow_signals import _result

RULE = "impossible-defense"


def _view(root: Path, flow):
    files = frozenset(str(root / n) for n in ("src/a.tsx", "src/b.ts", "src/x.py", "other/c.tsx"))
    return Projection(root, FindingsResult(root=str(root), status="ok"), flow, files)


def test_dataflow_cells_follow_the_program_and_the_signals_state(tmp_path: Path):
    root = tmp_path.resolve()
    view = _view(root, Signals(str(root), "ok", result=_result()))
    assert view.cell(RULE, at="src/b.ts") == {"count": 1, "errors": 0, "state": "measured", "reason": ""}
    c = view.cell(RULE, at="other/c.tsx")
    assert (c["count"], c["state"]) == (None, "unchecked") and "Not in the data-flow program" in c["reason"]
    py = view.cell(RULE, at="src/x.py")
    assert (py["count"], py["state"]) == (None, "none")
    # The .py file is outside the check's domain: src is measured, not partial.
    assert view.cell(RULE, at="src") == {"count": 3, "errors": 0, "state": "measured", "reason": ""}
    # The view's data-flow note names why at the folder asked for.
    assert surface.payload(view, at="other")["dataflow"]["here"].startswith("Not in the data-flow program")
    assert surface.payload(view, at="src")["dataflow"]["here"] == ""

    # Signals that are not current: every file reads their reason; with none at all, that no run exists.
    for flow, why in ((Signals(str(root), "na", NOT_RUN), NOT_RUN), (None, "No data-flow run for these files")):
        view = _view(root, flow)
        for at in ("src/b.ts", "src"):
            assert view.cell(RULE, at=at) == {"count": None, "errors": None, "state": "unchecked", "reason": why}, (flow, at)
