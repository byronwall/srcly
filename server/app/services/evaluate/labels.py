"""Hand labels of srcly findings, and how a findings run matches them.

A label file (``eval/labels/*.jsonl``) holds one JSON object per line:
``repo``, ``commit``, ``rule``, ``path``, ``line``, ``symbol`` (or null),
``message``, ``verdict`` and ``source``. The verdict is one of ``right-act``
(right and worth a change), ``right-noise`` (right, not worth a change) or
``wrong`` (the finding's claim is false).
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

VERDICTS = ("right-act", "right-noise", "wrong")


def symbol(message: str) -> str | None:
    """The name a srcly message leads with: ```name` ...`` or ``name: ...``."""
    m = re.match(r"`([^`]+)`", message) or re.match(r"([\w$.]+): ", message)
    return m[1] if m else None


def load(folder: Path) -> dict[tuple[str, str], list[dict]]:
    """Labels by (repo, commit), from every ``*.jsonl`` file in ``folder``."""
    sets: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for path in sorted(folder.glob("*.jsonl")):
        for n, text in enumerate(path.read_text().splitlines(), 1):
            if not text.strip():
                continue
            row = json.loads(text)
            if row.get("verdict") not in VERDICTS:
                raise SystemExit(f"{path.name}:{n}: verdict must be one of {', '.join(VERDICTS)}")
            sets[(row["repo"], row["commit"])].append(row)
    return dict(sets)


def match(labels: list[dict], findings: list[dict]) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    """
    Pair findings with labels of the same rule and path: first on line and
    message, then on the symbol the message names, then on line. Each finding
    and each label pairs at most once. Returns (pairs, labels left, findings left).
    """
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for label in labels:
        groups[(label["rule"], label["path"])].append(label)
    pairs, left = [], []
    for finding in findings:
        candidates = groups.get((finding["rule"], finding["path"]), [])
        name = symbol(finding["message"])
        tests = (
            lambda l: l["line"] == finding["line"] and l["message"] == finding["message"],
            lambda l: name is not None and l.get("symbol") == name,
            lambda l: l["line"] == finding["line"],
        )
        hit = next((l for test in tests for l in candidates if test(l)), None)
        if hit is None:
            left.append(finding)
        else:
            candidates.remove(hit)
            pairs.append((hit, finding))
    return pairs, [l for rest in groups.values() for l in rest], left


@dataclass
class RuleScore:
    """One rule on one label set (or summed over several)."""

    hits: int = 0
    labelled: int = 0
    reported: dict[str, int] = field(default_factory=lambda: dict.fromkeys(VERDICTS, 0))
    lost: dict[str, int] = field(default_factory=lambda: dict.fromkeys(VERDICTS, 0))
    unlabelled: int = 0

    @property
    def labelled_reported(self) -> int:
        return sum(self.reported.values())

    @property
    def precision(self) -> float | None:
        """Right-act hits over the labelled hits still reported; None when none is."""
        total = self.labelled_reported
        return self.reported["right-act"] / total if total else None

    def add(self, other: "RuleScore") -> None:
        self.hits += other.hits
        self.labelled += other.labelled
        self.unlabelled += other.unlabelled
        for v in VERDICTS:
            self.reported[v] += other.reported[v]
            self.lost[v] += other.lost[v]


def score(labels: list[dict], findings: list[dict]) -> tuple[dict[str, RuleScore], list[dict], list[dict]]:
    """Per-rule scores, the right-act labels no finding matched, and the findings no label matched."""
    pairs, labels_left, findings_left = match(labels, findings)
    rules: dict[str, RuleScore] = defaultdict(RuleScore)
    for label in labels:
        rules[label["rule"]].labelled += 1
    for finding in findings:
        rules[finding["rule"]].hits += 1
    for label, _ in pairs:
        rules[label["rule"]].reported[label["verdict"]] += 1
    for label in labels_left:
        rules[label["rule"]].lost[label["verdict"]] += 1
    for finding in findings_left:
        rules[finding["rule"]].unlabelled += 1
    lost_act = [l for l in labels_left if l["verdict"] == "right-act"]
    return dict(rules), lost_act, findings_left
