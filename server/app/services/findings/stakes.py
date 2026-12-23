"""Stakes: how much a finding costs when it is right, in three levels.

- ``bug``: the code throws or does the wrong thing on some input.
- ``dead``: dead or unused code (a file, an export, a branch that never runs).
- ``style``: the code works; the finding is about how it reads.

A rule's level is in ``RULES`` or ``PATTERNS`` below. One finding may carry
its own level (``Finding.stakes``), which wins over its rule's: ``of`` reads
both. ``srcly findings`` orders by stakes, then confidence (``confidence.py``),
then the rule's place in its level below, then file and line. Findings in
tests, docs, ``.claude/`` and vendored folders rank after all the others.

On explorEDA (TASK-0123) the 4 crash bugs were in an 18-hit rule that the
alphabetical summary put below 910 style and unused-export hits; 9 of 10
``non-null-chain`` and ``explicit-any`` hits and all 20 ruff hits were in
tests or ``docs/``.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from app.services import file_classes
from app.services.findings.model import Stakes

if TYPE_CHECKING:
    from app.services.findings.model import Finding

LEVELS: tuple[Stakes, ...] = ("bug", "dead", "style")
TITLES = {
    "bug": "throws or does the wrong thing on some input",
    "dead": "dead or unused code",
    "style": "works; about how the code reads",
}

# srcly's own rules. Within a level, the higher row ranks first.
RULES: dict[str, Stakes] = {
    "boundary": "bug",  # an import promise the project wrote in srcly.toml, broken
    "untested-property-target": "bug",  # a parser no test runs: the TASK-0123 crash bugs
    "settled-result-ignored": "bug",
    "parent-then-children": "bug",
    "solid-returned-cleanup": "bug",
    "silent-catch-effect": "bug",
    "unreachable-file": "dead",
    "unused-export": "dead",
    "test-only-export": "dead",
    "dead-nullish-fallback": "dead",
    "duplicate-type": "style",
    "duplicate-helper": "style",
    "import-cycle": "style",
    "comment-restates-code": "style",
    "copied-type-cast": "style",
    "await-in-loop": "style",
    "ts-nocheck": "style",
    "ts-ignore-without-reason": "style",
    "non-null-chain": "style",
    "explicit-any": "style",
    "export-used-in-file-only": "style",  # the code is used; only its `export` is not
    "weight-on-select": "style",  # the UI rules: a project asks for them in srcly.toml [ui]
    "left-accent": "style",
    "all-caps-label": "style",
    # Data-flow findings (the data-flow check's file facts; ``facts.LISTED``).
    "dropped-promise": "bug",  # a promise nothing awaits, returns, stores or catches: its failure is lost
    "impossible-defense": "dead",  # a guard the types and producers say can never fire
    "repeated-fork": "style",
    "context-relay": "style",
    "broad-prop-bundle": "style",
}

# Project tools' rules, by pattern, after srcly's own in their level. A tsc error is a bug;
# an eslint or ruff rule not named here is style.
PATTERNS: tuple[tuple[re.Pattern, Stakes], ...] = (
    (re.compile(r"TS\d+"), "bug"),
    (re.compile(r"E9\d*|F63\d|F7\d\d|F82\d|PLE\d*|B006|B023|syntax|invalid-syntax"), "bug"),
    (re.compile(r"no-undef|.*rules-of-hooks|no-dupe-keys|no-unsafe-finally"), "bug"),
    (re.compile(r"F401|F811|F841|F842|B007"), "dead"),
    (re.compile(r"(.*/)?no-unused-vars|no-unreachable|no-unused-private-class-members"), "dead"),
)

CONFIDENCE = ("high", "medium", "low")
# Folders ranked last whatever their class: agent skills and copied tool code.
PUSHED_PREFIXES = (".claude/", ".agents/", "docs/")
PUSHED_CLASSES = ("test", "docs", "fixture", "generated", "vendored")


def level(rule: str) -> Stakes:
    if rule in RULES:
        return RULES[rule]
    return next((stakes for pattern, stakes in PATTERNS if pattern.fullmatch(rule)), "style")


# Rules whose findings can carry a level of their own, and the levels they can give.
OWN_LEVELS: dict[str, tuple[Stakes, ...]] = {"boundary": LEVELS, "import-cycle": ("bug", "style")}


def can_be(rule: str, wanted: str) -> bool:
    """Whether a finding of ``rule`` can have the level ``wanted``."""
    return wanted in OWN_LEVELS.get(rule, (level(rule),))


def of(finding: "Finding") -> Stakes:
    """The finding's own stakes when its rule set them, else its rule's level."""
    return finding.stakes or level(finding.rule)


def _rule_order(rule: str) -> int:
    order = list(RULES)
    return order.index(rule) if rule in RULES else len(order)


def pushed_down(path: str, root: Optional[Path] = None) -> str:
    """Why ``path`` (relative to ``root``) ranks last: ``"test"``, ``"docs/"``; empty when it does not."""
    if hit := next((p for p in PUSHED_PREFIXES if path.startswith(p)), None):
        return hit
    kind, _ = file_classes.classify(path, root)
    return kind if kind in PUSHED_CLASSES else ""


def rank_key(row: dict) -> tuple:
    """Sort key of a listing row (``path``, ``line``, ``column``, ``rule``, ``confidence``, ``pushed_down``)."""
    return (
        bool(row["pushed_down"]),
        LEVELS.index(row["stakes"]),
        CONFIDENCE.index(row["confidence"]),
        _rule_order(row["rule"]),
        row["rule"],
        row["path"],
        row["line"],
        row["column"],
    )


def rule_key(rule: str) -> tuple:
    return (LEVELS.index(level(rule)), _rule_order(rule), rule)


PER_RULE = 3
"""The act-first list takes at most this many rows of one rule (more when the list is long: ``per_rule``).
One boundary rule took 10 of 10 places on explorEDA and Visual Notes (TASK-0139)."""


def per_rule(n: int) -> int:
    """Rows of one rule an ``n``-row act-first list may take: 3 for 20 rows, 5 for 50."""
    return max(PER_RULE, n // 10)


def act_first(ranked: list[dict], n: int, cap: Optional[int] = None) -> list[dict]:
    """
    The first ``n`` rows to act on, in rank order. One rule takes at most
    ``cap`` rows (default ``per_rule(n)``), so 121 hits of one rule leave room
    for the others. Bugs and dead code outside pushed-down folders share the
    list half and half, and a level with fewer hands its places on: 18
    untested parsers must not hide 10 dead files. The places left go to the
    next rows in rank order.
    """
    cap = per_rule(n) if cap is None else cap
    taken: Counter = Counter()
    capped = []
    for r in ranked:
        taken[r["rule"]] += 1
        if taken[r["rule"]] <= cap:
            capped.append(r)
    ranked = capped
    first = {s: [r for r in ranked if r["stakes"] == s and not r["pushed_down"]] for s in ("bug", "dead")}
    bugs = min(len(first["bug"]), max(n - len(first["dead"]), (n + 1) // 2))
    chosen = {id(r) for r in first["bug"][:bugs] + first["dead"][: n - bugs]}
    rest = [r for r in ranked if id(r) not in chosen][: n - len(chosen)]
    chosen |= {id(r) for r in rest}
    return [r for r in ranked if id(r) in chosen]
