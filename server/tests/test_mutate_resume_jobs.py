"""``--resume`` keeps the ``--jobs`` of the run it goes on with."""

import json
from pathlib import Path

from test_mutate_sound import TESTS, _resumed, _rows
from test_mutate_sound import mutate as mutate
from test_mutate_sound import shop as shop

from app.services.mutate import command, progress


def test_resume_keeps_and_updates_jobs(shop, mutate, monkeypatch):
    shop(TESTS)
    with monkeypatch.context() as patch:
        # Let the baseline pass before the budget stops the mutants.
        patch.setattr(progress.Progress, "until", lambda self: None)
        first = mutate("shop.py:fee", budget=0, jobs=1)
    assert first["end"]["reason"] == "budget" and first["unfinished"]["mutants"] > 0
    for asked, expected in ((None, 1), (2, 2), (None, 2)):
        res = _resumed(mutate, jobs=asked)
        assert res["runner"] == "warm pytest" and res["jobs"] == expected, res["notes"]
    assert res["resumed"]["reused"] == len(_rows(res))

    file = Path(first["run"]["rows"]).with_name("run.json")
    record = json.loads(file.read_text())
    del record["jobs"]
    file.write_text(json.dumps(record))
    monkeypatch.setattr(command, "default_jobs", lambda: 3)
    res = _resumed(mutate)
    assert res["jobs"] == 3 and res["resumed"]["reused"] == len(_rows(res))
