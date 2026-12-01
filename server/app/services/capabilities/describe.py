"""
A file's own one-line description: the first sentence of a Python module docstring, or of the
leading ``/** ... */``, ``/* ... */`` or ``//`` comment block in a TS/JS file.

"Leading" means before any code. A shebang, blank lines and tool pragmas (``// @ts-nocheck``,
``/* eslint-disable */``, ``/// <reference ...>``, a license header) are skipped; the first other
comment block is the description. A file with code before its first comment has none. None means
none: the view shows nothing, never a placeholder.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import List, Optional

from app.services.deps.typescript_deps import TS_EXTENSIONS

# A comment that configures a tool or states a license, not what the file does.
_PRAGMA_RE = re.compile(
    r"^(?:@ts-|@jsx|@flow|@format|@vitest-environment|@jest-environment|eslint|prettier-|biome-|jshint|global\s|istanbul|c8\s|<reference|#region|#endregion|copyright|\(c\)|license|spdx-license)",
    re.IGNORECASE,
)
# A period that ends an abbreviation, not a sentence.
_ABBREV_RE = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|cf|approx)|\b[A-Z])\.$")
_TAG_RE = re.compile(r"^@\w+")
_FILE_TAG_RE = re.compile(r"^@(?:file|fileoverview|overview)\b")


def supported(rel: str) -> bool:
    suffix = Path(rel).suffix
    return suffix == ".py" or suffix in TS_EXTENSIONS


def description(data: Optional[bytes | str], rel: str) -> Optional[str]:
    """
    The first sentence of ``rel``'s own description, or None when the file states none. Pass the
    file's bytes: Python reads its own BOM and encoding declaration from them.
    """
    if not data:
        return None
    suffix = Path(rel).suffix
    if suffix == ".py":
        return first_sentence(_docstring(data))
    if suffix in TS_EXTENSIONS:
        text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
        return first_sentence(_leading_comment(text))
    return None


def first_sentence(text: Optional[str]) -> Optional[str]:
    """The first sentence of the first paragraph, whitespace collapsed. A paragraph with no period is all of it."""
    if not text:
        return None
    para = re.split(r"\n\s*\n", text.strip(), maxsplit=1)[0]
    words = para.split()
    out: List[str] = []
    for w in words:
        out.append(w)
        if w.endswith((".", "!", "?")) and not _ABBREV_RE.search(w):
            break
    sentence = " ".join(out).strip()
    return sentence or None


def _docstring(source: bytes | str) -> Optional[str]:
    """The module docstring as Python defines it; None when the module does not parse."""
    try:
        return ast.get_docstring(ast.parse(source))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _leading_comment(text: str) -> Optional[str]:
    """The text of the first non-pragma comment block before any code."""
    i, n = 0, len(text)
    if text.startswith("#!"):
        i = text.find("\n") if "\n" in text else n
    while i < n:
        while i < n and text[i] in " \t\r\n﻿":
            i += 1
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                return None
            body = _block_lines(text[i + 2 : end].removeprefix("!"))  # `/*!` keeps a banner through minifiers
            i = end + 2
        elif text.startswith("//", i):
            lines = []
            while text.startswith("//", i):
                eol = text.find("\n", i)
                eol = n if eol < 0 else eol
                lines.append(text[i:eol])
                i = eol + 1
                while i < n and text[i] in " \t":
                    i += 1
            # `/// <reference>` lines and `//` prose are one run; drop the triple slash's extra mark.
            body = [re.sub(r"^///?\s?", "", ln).rstrip() for ln in lines]
            # Each `//` line stands alone: skip the pragma lines (`// @ts-nocheck`, `// Copyright ...`) before the prose.
            while body and (not body[0].strip() or _PRAGMA_RE.match(body[0].strip()) or _TAG_RE.match(body[0].strip())):
                body.pop(0)
        else:
            return None
        prose = _prose(body)
        if prose:
            return prose
    return None


def _block_lines(inner: str) -> List[str]:
    lines = inner.split("\n")
    out = []
    for ln in lines:
        ln = ln.strip()
        if ln.startswith("*"):
            ln = ln[1:].lstrip() if not ln.startswith("**") else ln.lstrip("*").lstrip()
        out.append(ln)
    return out


def _prose(lines: List[str]) -> Optional[str]:
    """The block's prose up to its first JSDoc tag, or None when the block is a pragma or empty."""
    kept: List[str] = []
    for ln in lines:
        s = ln.strip()
        file_tag = _FILE_TAG_RE.match(s)
        if file_tag:  # `@file Does X.` describes the file: keep its text
            s = s[file_tag.end() :].strip()
        elif _TAG_RE.match(s) and not s.lower().startswith(("@ts-", "@jsx", "@flow", "@format")):
            break
        kept.append(s)
    text = "\n".join(kept).strip()
    if not text:
        return None
    if _PRAGMA_RE.match(text.split("\n", 1)[0].strip()):
        return None
    return text
