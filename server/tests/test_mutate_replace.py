"""srcly mutate with several changes of the caller's: what cannot be made is named all at once, before anything runs."""

import pytest

from app.services.mutate import caller

SHOP = "def price(total, member):\n    if member:\n        return total - 5\n    return total\n\n\ndef fee(total):\n    return total\n"


def _specs(tmp_path, *replaces, patches=()):
    (tmp_path / "shop.py").write_text(SHOP)
    return caller.from_args(list(patches), [f"shop.py:{r}" for r in replaces], tmp_path, tmp_path)


def test_every_change_that_cannot_be_made_is_named_with_its_reason(tmp_path):
    (tmp_path / "old.diff").write_text("--- a/shop.py\n+++ b/shop.py\n@@ -1,1 +1,1 @@\n-def cost(total):\n+def cost(all):\n")
    with pytest.raises(SystemExit) as e:
        _specs(tmp_path, "total - 5::total - 6", "total - 7::total", "return total\n::return 0\n", "if member", patches=["old.diff", "none.diff"])
    head, *lines = str(e.value).splitlines()
    assert head == "srcly mutate: 5 of 6 changes cannot be made, so nothing ran:"
    assert lines == [
        "  --patch old.diff: the old text is not in the file (it must match exactly, whitespace included)",
        "  --patch none.diff: not a file",
        '  --replace shop.py "total - 7::total": the old text is not in the file (it must match exactly, whitespace included)',
        '  --replace shop.py "return total ::return 0": the old text occurs 2 times (lines 4, 8); give more context so it occurs once',
        "  --replace shop.py:if member: give <file>:<old>::<new>"]


def test_one_change_alone_keeps_its_short_message(tmp_path):
    with pytest.raises(SystemExit) as e:
        _specs(tmp_path, "total - 7::total")
    assert str(e.value).startswith("srcly mutate: --replace shop.py \"total - 7::total\": the old text is not in the file")


def test_changes_that_can_all_be_made_come_back_in_order(tmp_path):
    got = _specs(tmp_path, "total - 5::total - 6", "if member:::if not member:")
    assert [name for _, _, name, _, _ in got] == ["total - 5::total - 6", "if member:::if not member:"]
