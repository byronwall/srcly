"""Data-flow rule cells (C8): measured only in the data-flow program; N/A with the saved facts' own reason when they
are not current; a file no data-flow check reads (``.py``) is N/A without making its folder partial.

Facts come as ``dataflow.facts.snapshot`` builds them: ``ok`` with the engine result, or ``na`` with why.
"""

from pathlib import Path

from app.services.dataflow.facts import NOT_IN_PROGRAM, NOT_RUN, FactsReport
from app.services.dataflow.saved import DECLARATION, RUNNING
from app.services.findings import surface
from app.services.findings.model import FindingsResult
from app.services.findings.projection import Projection
from tests.test_dataflow_facts import _result

RULE = "impossible-defense"


def _view(root: Path, flow, running: bool = False, extra: tuple = ()):
    files = frozenset(str(root / n) for n in ("src/app.ts", "src/View.tsx", "src/x.py", "other/c.tsx", *extra))
    return Projection(root, FindingsResult(root=str(root), status="ok"), flow, files, running)


def test_dataflow_cells_follow_the_program_and_the_facts_state(tmp_path: Path):
    root = tmp_path.resolve()
    view = _view(root, FactsReport(str(root), "ok", result=_result()))
    assert view.cell(RULE, at="src/app.ts") == {"count": 2, "errors": 0, "state": "measured", "reason": ""}
    c = view.cell(RULE, at="other/c.tsx")
    assert (c["count"], c["state"], c["reason"]) == (None, "unchecked", NOT_IN_PROGRAM)
    py = view.cell(RULE, at="src/x.py")
    assert (py["count"], py["state"]) == (None, "none")
    # The .py file is outside the check's domain: src is measured, not partial.
    assert view.cell(RULE, at="src") == {"count": 2, "errors": 0, "state": "measured", "reason": ""}
    # The relay rules count in no facts metric: measured wherever the check read the file, never N/A there.
    for rule, n in (("context-relay", 1), ("broad-prop-bundle", 0)):
        assert view.cell(rule, at="src/View.tsx") == {"count": n, "errors": 0, "state": "measured", "reason": ""}, rule
        assert view.cell(rule, at="src/app.ts")["state"] == "measured", rule
    # The check also reads .js and .d.ts files; the facts metric column has no value there, so no rule cell either,
    # and the folder stays measured (the column's domain, not a gap).
    read = _result()
    read.files += [read.files[0].model_copy(update={"file": f}) for f in ("src/util.js", "src/types.d.ts")]
    wide = _view(root, FactsReport(str(root), "ok", result=read), extra=("src/util.js", "src/types.d.ts"))
    assert (wide.cell(RULE, at="src/util.js")["count"], wide.cell(RULE, at="src/util.js")["state"]) == (None, "none")
    assert wide.cell(RULE, at="src/types.d.ts")["reason"] == DECLARATION
    assert wide.cell(RULE, at="src") == {"count": 2, "errors": 0, "state": "measured", "reason": ""}
    # The view's data-flow note names why at the folder asked for.
    assert surface.payload(view, at="other")["dataflow"]["here"] == NOT_IN_PROGRAM
    assert surface.payload(view, at="src")["dataflow"]["here"] == ""

    # Facts that are not current: every file reads their reason; with none at all, that no run exists; while the
    # check runs, pending, as the facts metric column shows it.
    for flow, running, want in (
        (FactsReport(str(root), "na", NOT_RUN), False, ("unchecked", NOT_RUN)),
        (None, False, ("unchecked", NOT_RUN)),
        (FactsReport(str(root), "na", NOT_RUN), True, ("pending", RUNNING)),
    ):
        view = _view(root, flow, running)
        for at in ("src/app.ts", "src"):
            got = view.cell(RULE, at=at)
            assert (got["count"], got["state"], got["reason"]) == (None, *want), (flow, running, at)
