from app.services.evaluate.labels import score


def _label(rule, path, line, message, verdict):
    from app.services.evaluate.labels import symbol

    return {"repo": "r", "commit": "c", "rule": rule, "path": path, "line": line, "symbol": symbol(message),
            "message": message, "verdict": verdict, "source": "test"}


def _finding(rule, path, line, message):
    return {"rule": rule, "path": path, "line": line, "message": message}


def test_score_matches_labels_by_line_message_and_symbol():
    labels = [
        _label("unused-export", "a.ts", 10, "`kept` is exported but never used", "right-act"),
        # The symbol moved down 3 lines: still the same hit.
        _label("unused-export", "a.ts", 20, "`moved` is exported but never used", "right-act"),
        _label("unused-export", "a.ts", 30, "`published` is exported but never used", "wrong"),
        _label("unused-export", "b.ts", 5, "`gone` is exported but never used", "right-act"),
        # Two hits on one line, told apart by message.
        _label("F401", "x.py", 1, "`os` imported but unused", "right-noise"),
        _label("F401", "x.py", 1, "`sys` imported but unused", "wrong"),
    ]
    findings = [
        _finding("unused-export", "a.ts", 10, "`kept` is exported but never used"),
        _finding("unused-export", "a.ts", 23, "`moved` is exported but never used"),
        _finding("unused-export", "a.ts", 30, "`published` is exported but never used"),
        _finding("unused-export", "c.ts", 1, "`fresh` is exported but never used"),
        _finding("F401", "x.py", 1, "`sys` imported but unused"),
        _finding("F401", "x.py", 1, "`os` imported but unused"),
    ]
    rules, lost_act, unlabelled = score(labels, findings)

    exports = rules["unused-export"]
    assert (exports.hits, exports.labelled, exports.unlabelled) == (4, 4, 1)
    assert exports.reported == {"right-act": 2, "right-noise": 0, "wrong": 1}
    assert exports.lost["right-act"] == 1
    assert exports.precision == 2 / 3
    assert [l["symbol"] for l in lost_act] == ["gone"]
    assert [f["path"] for f in unlabelled] == ["c.ts"]

    imports = rules["F401"]
    assert imports.reported == {"right-act": 0, "right-noise": 1, "wrong": 1}
    assert imports.unlabelled == 0
