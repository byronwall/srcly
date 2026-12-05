"""srcly's own TypeScript rules, on every TS file.

Four tree-sitter rules that need no type information and no config:

- ``explicit-any``: an explicit ``any`` type;
- ``ts-ignore-without-reason``: ``@ts-ignore`` / ``@ts-expect-error`` with no
  explanation after it;
- ``ts-nocheck``: ``@ts-nocheck``, which turns checking off for the file;
- ``non-null-chain``: two or more non-null assertions (``a!.b!``) in one
  member/call chain.

All are warnings: they flag type-safety escapes, not broken code.

A project ``tsc`` reports none of these, so it never switches them off. A
project ``eslint`` does only for the rules its own config has on
(``eslint --print-config``): srcly leaves those to eslint in that project's
folder, so a finding is not listed twice. When the config cannot be read,
srcly reports the rule.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Iterable, Optional

from app.services.findings.model import Finding, _under
from app.services.findings.tools import Tool, ToolTimeout, run_process, timeout_for

TS_EXTENSIONS = (".ts", ".tsx")
NON_NULL_RUN = 2

_CHAIN = frozenset({"member_expression", "call_expression", "subscript_expression", "non_null_expression"})
_DIRECTIVE = re.compile(r"@ts-(ignore|expect-error|nocheck)\b")
_REASON = re.compile(r"[A-Za-z]{3,}")
# The eslint rule that reports at least what each srcly rule reports.
ESLINT_RULES = {
    "explicit-any": "@typescript-eslint/no-explicit-any",
    "non-null-chain": "@typescript-eslint/no-non-null-assertion",
    "ts-nocheck": "@typescript-eslint/ban-ts-comment",
    "ts-ignore-without-reason": "@typescript-eslint/ban-ts-comment",
}


def eslint_covers(binary: Path, cwd: Path, sample: str, timeout: float = 30.0) -> set[str]:
    """The srcly rules the project's eslint has on for ``sample``; empty when its config cannot be read."""
    try:
        rules = json.loads(run_process([str(binary), "--print-config", sample], cwd, timeout).stdout)["rules"]
    except Exception:  # noqa: BLE001 - an unreadable config switches nothing off
        return set()

    def on(value) -> bool:
        level = value[0] if isinstance(value, list) and value else value
        return level not in (None, 0, "off")

    return {ours for ours, theirs in ESLINT_RULES.items() if on(rules.get(theirs))}


def _parser(path: str):
    from tree_sitter import Parser

    from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE

    return Parser(TSX_LANGUAGE if path.endswith(".tsx") else TYPESCRIPT_LANGUAGE)


def _chain_head(node) -> object:
    """The first child along a chain (the object of ``a.b``, the callee of ``f()``)."""
    return node.children[0] if node.children else None


def _non_null_in_chain(node) -> int:
    count = 0
    while node is not None and node.type in _CHAIN:
        if node.type == "non_null_expression":
            count += 1
        node = _chain_head(node)
    return count


def _is_chain_top(node) -> bool:
    """No enclosing chain link continues this chain (so each chain is counted once)."""
    parent = node.parent
    return not (parent is not None and parent.type in _CHAIN and _chain_head(parent) == node)


def check_source(path: str, source: bytes, tool_id: str) -> list[Finding]:
    tree = _parser(path).parse(source)
    findings: list[Finding] = []

    def add(node, rule: str, message: str) -> None:
        line = node.start_point.row + 1
        findings.append(Finding(path, line, node.end_point.row + 1, node.start_point.column + 1, rule, message, "warning", tool_id))

    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        kind = node.type
        if kind == "predefined_type" and node.text == b"any":
            add(node, "explicit-any", "Explicit `any` type: the checker stops looking here")
        elif kind == "comment":
            text = node.text.decode("utf-8", "ignore")
            match = _DIRECTIVE.search(text)
            if match:
                directive = match.group(0)
                if match.group(1) == "nocheck":
                    add(node, "ts-nocheck", "`@ts-nocheck` turns off type checking for the whole file")
                elif not _REASON.search(text[match.end():]):
                    add(node, "ts-ignore-without-reason", f"`{directive}` without a reason")
        elif kind in _CHAIN and _is_chain_top(node):
            count = _non_null_in_chain(node)
            if count >= NON_NULL_RUN:
                add(node, "non-null-chain", f"{count} non-null assertions (`!`) in one chain")
        stack.extend(reversed(node.children))
    findings.sort(key=lambda f: (f.line, f.column))
    return findings


class BuiltinTsTool(Tool):
    rules = ("explicit-any", "ts-nocheck", "ts-ignore-without-reason", "non-null-chain")

    def __init__(self, root: Path, eslint: Iterable[tuple[Path, Path]] = (), files: Optional[list[str]] = None) -> None:
        """``eslint``: (project folder, eslint binary) for each project eslint that runs."""
        super().__init__(
            id="srcly-ts",
            tool="srcly-ts",
            label="srcly TS rules",
            source="srcly defaults",
            root=root,
            extensions=TS_EXTENSIONS,
            timeout=timeout_for("srcly-ts"),
        )
        self._eslint = [(Path(d), Path(b)) for d, b in eslint]
        self._files = files

    def _candidates(self) -> list[str]:
        if self._files is not None:
            files = self._files
        else:
            from app.services.analysis import discover_files

            files = discover_files(self.root).files
        return [f for f in files if f.endswith(TS_EXTENSIONS)]

    def check(self):
        deadline = time.monotonic() + self.timeout
        findings: list[Finding] = []
        files = self._candidates()
        for path in files:
            if time.monotonic() > deadline:
                raise ToolTimeout(f"after {self.timeout:g}s")
            try:
                source = Path(path).read_bytes()
            except OSError:
                continue
            findings.extend(check_source(path, source, self.id))
        for folder, binary in self._eslint:
            sample = next((f for f in files if _under(f, str(folder))), None)
            covered = eslint_covers(binary, folder, sample) if sample else set()
            if covered:
                findings = [f for f in findings if not (f.rule in covered and _under(f.path, str(folder)))]
        return findings, files
