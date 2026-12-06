"""srcly's effect rules: writes and outside calls whose failure the code hides.

``settled-result-ignored``: ``Promise.allSettled(...)`` as a statement, and an
item writes to a database or calls an outside service. ``allSettled`` never
rejects, so when nothing reads its result a failed write is lost and the
caller answers "success". Left alone when every write or outside call in it
sits in its own ``try`` whose ``catch`` does something, or sits on a
``.catch(...)`` that does, or a comment marks the work as best effort.

A database write is a Prisma or Drizzle call on a client named like one
(``prisma.user.create``, ``db.insert(t)``, ``tx.x.update``) or raw SQL
(``$executeRaw``). An outside call is ``fetch``, ``axios`` or a known service
client (Stripe, Resend, SendGrid, S3, OpenAI, Octokit). Test files are skipped.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Iterator, Optional

from app.services.deps.common import is_test_path
from app.services.findings.model import Finding
from app.services.findings.tools import Tool, ToolTimeout, timeout_for

SETTLED = "settled-result-ignored"
RULES = (SETTLED,)

_FUNCTIONS = frozenset({
    "arrow_function", "function_expression", "function", "function_declaration",
    "generator_function_declaration", "method_definition",
})
_ROOTS = r"(?:prisma|db|tx|trx|client|database|defaultDb)"
_WRITE = re.compile(
    rf"(?:^|\.){_ROOTS}\.(\w+)\.(create|createMany|createManyAndReturn|update|updateMany|upsert|delete|deleteMany)$"
    rf"|(?:^|\.){_ROOTS}\.(insert|update|delete)$"
    r"|\$executeRaw(?:Unsafe)?$"
)
_EXTERNAL = re.compile(r"^(?:fetch|axios(?:\.\w+)?)$|(?:^|\.)(?:stripe|resend|sendgrid|s3|openai|octokit)\.", re.I)
_BEST_EFFORT = re.compile(r"best[- ]effort|fire[- ]and[- ]forget|ignor\w* (?:the )?(?:failures?|errors?|results?)", re.I)


def _parser(path: str):
    from tree_sitter import Parser

    from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE

    return Parser(TSX_LANGUAGE if path.endswith((".tsx", ".jsx")) else TYPESCRIPT_LANGUAGE)


def _walk(node, stop=frozenset()) -> Iterator:
    """Descendants of ``node``, not entering nodes whose type is in ``stop``."""
    stack = list(node.children)
    while stack:
        n = stack.pop()
        yield n
        if n.type not in stop:
            stack.extend(n.children)


def callee(call) -> str:
    """A call's callee as plain text: ``prisma?.user.create`` → ``prisma.user.create``."""
    fn = call.child_by_field_name("function")
    if fn is None:
        return ""
    return re.sub(r"\s+|!", "", fn.text.decode("utf-8", "replace")).replace("?.", ".")


def effect(call) -> Optional[str]:
    """What a call does outside the process: ``write user.create``, ``call fetch``, or None."""
    text = callee(call)
    m = _WRITE.search(text)
    if m:
        if m.group(1):
            return f"write {m.group(1)}.{m.group(2)}"
        if m.group(3):
            args = call.child_by_field_name("arguments")
            table = args.named_children[0].text.decode("utf-8", "replace") if args is not None and args.named_children else "?"
            return f"write {table}.{m.group(3)}"
        return "write raw SQL"
    if _EXTERNAL.search(text):
        return f"call {text}"
    return None


def _handled(call, stop) -> bool:
    """The call's failure is handled between it and ``stop``: a ``try`` whose ``catch`` has a statement, or a ``.catch(h)``."""
    cur = call
    while cur is not None and cur.id != stop.id:
        parent = cur.parent
        if parent is None:
            return False
        if parent.type == "try_statement" and cur.type == "statement_block":
            handler = parent.child_by_field_name("handler")
            body = handler.child_by_field_name("body") if handler is not None else None
            if body is not None and any(n.type != "comment" for n in body.named_children):
                return True
        if parent.type == "member_expression" and cur.type in ("call_expression", "member_expression"):
            prop = parent.child_by_field_name("property")
            outer = parent.parent
            if prop is not None and prop.text == b"catch" and outer is not None and outer.type == "call_expression":
                return _does_something(outer)
        cur = parent
    return False


def _does_something(catch_call) -> bool:
    """``.catch(h)`` where ``h`` is not empty: not ``() => {}``, ``() => null`` or ``() => undefined``."""
    args = catch_call.child_by_field_name("arguments")
    handler = args.named_children[0] if args is not None and args.named_children else None
    if handler is None or handler.type not in ("arrow_function", "function_expression", "function"):
        return handler is not None
    body = handler.child_by_field_name("body")
    if body is None:
        return False
    if body.type == "statement_block":
        return any(n.type != "comment" for n in body.named_children)
    return body.text.strip(b"() ") not in (b"null", b"undefined", b"{}", b"[]", b"false", b"void 0")


def _statement(node):
    """The expression statement ``node`` is the whole value of (through ``await``, ``void`` and parentheses), or None."""
    cur = node
    while cur.parent is not None and cur.parent.type in ("await_expression", "parenthesized_expression", "unary_expression"):
        if cur.parent.type == "unary_expression" and not cur.parent.text.startswith(b"void"):
            return None
        cur = cur.parent
    return cur.parent if cur.parent is not None and cur.parent.type == "expression_statement" else None


def _comment_near(stmt, source_lines: list[bytes]) -> bool:
    """A best-effort comment inside the statement or on the lines just above it."""
    if any(n.type == "comment" and _BEST_EFFORT.search(n.text.decode("utf-8", "replace")) for n in _walk(stmt)):
        return True
    row = stmt.start_point.row - 1
    while row >= 0:
        line = source_lines[row].strip()
        if not line.startswith((b"//", b"/*", b"*")):
            return False
        if _BEST_EFFORT.search(line.decode("utf-8", "replace")):
            return True
        row -= 1
    return False


def _settled(root, path: str, lines: list[bytes], tool_id: str) -> Iterator[Finding]:
    for call in _walk(root):
        if call.type != "call_expression" or callee(call) != "Promise.allSettled":
            continue
        stmt = _statement(call)
        if stmt is None or _comment_near(stmt, lines):
            continue
        args = call.child_by_field_name("arguments")
        loose = [
            what for n in _walk(args) if n.type == "call_expression"
            for what in [effect(n)] if what and not _handled(n, args)
        ]
        if not loose:
            continue
        shown = ", ".join(f"`{w.split(' ', 1)[1]}`" for w in dict.fromkeys(loose))
        yield Finding(
            path, call.start_point.row + 1, call.end_point.row + 1, call.start_point.column + 1, SETTLED,
            f"Promise.allSettled result is never read, so a failed {shown} is lost and the caller sees success; "
            f"check each result's status, or use Promise.all",
            "warning", tool_id,
        )


def check_source(path: str, source: bytes, tool_id: str) -> list[Finding]:
    if b"allSettled" not in source:
        return []
    root = _parser(path).parse(source).root_node
    lines = source.split(b"\n")
    findings = list(_settled(root, path, lines, tool_id))
    findings.sort(key=lambda f: (f.line, f.column, f.rule))
    return findings


class EffectsTool(Tool):
    rules = RULES

    def __init__(self, root: Path, files: Optional[list[str]] = None) -> None:
        super().__init__(
            id="srcly-effects",
            tool="srcly-effects",
            label="srcly effect rules",
            source="srcly defaults",
            root=root,
            extensions=(".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"),
            timeout=timeout_for("srcly-effects"),
        )
        self._files = files

    def check(self):
        deadline = time.monotonic() + self.timeout
        if self._files is not None:
            files = self._files
        else:
            from app.services.analysis import discover_files

            files = [f for f in discover_files(self.root).files if f.endswith(self.extensions)]
        files = [f for f in files if not is_test_path(os.path.relpath(f, self.root))]
        findings: list[Finding] = []
        for path in files:
            if time.monotonic() > deadline:
                raise ToolTimeout(f"after {self.timeout:g}s")
            try:
                source = Path(path).read_bytes()
            except OSError:
                continue
            findings.extend(check_source(path, source, self.id))
        return findings, files
