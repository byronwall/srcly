"""
Caller-written mutants: ``--patch <unified diff>`` and ``--replace <file>:<old>::<new>``.

Each ``--patch`` file or ``--replace`` is one mutant, made of exact byte edits to one file. srcly runs it through the
same copy, baseline, control, timeout and integrity checks as its own operators (``command.run``).

- ``--replace``: ``old`` must occur exactly once in the file.
- ``--patch``: each hunk's old side (context and ``-`` lines) must occur once in the file. When it occurs more than
  once, the hunk's ``@@ -<line>`` header picks the one that starts on that line; when none does, srcly stops. The
  edit is the hunk's changed lines only, so a patch and a ``--replace`` that change the same text are the same
  mutant, with the same ID.

A mutant's ID is a hash of the file, each edit's line, old text and new text (``mutant_id``). ``--replay <id>``
rebuilds it from its record (``save``/``load``): the edits with their context and line, the command and the tests.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

HUNK = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class Edit:
    start: int  # byte offsets of the changed text in the file
    end: int
    old: str
    new: str
    line: int  # the line the changed text starts on
    # What finds the edit again: the hunk's old side with its context, its new side, and the line it starts on.
    find: str
    put: str
    at_line: int
    key: tuple = ()  # the smallest change: (line, column, old, new); what the ID hashes
    at: int = 0  # the byte offset of the smallest change
    by_line: bool = False  # the old side occurs more than once: the line picked this one


@dataclass(frozen=True)
class CallerMutant:
    kind: str  # patch or replace
    name: str  # the patch file, or the --replace spec cut short
    edits: tuple[Edit, ...]
    rel: str  # the file, relative to the Git root

    @property
    def line(self) -> int:
        return self.edits[0].line

    @property
    def start(self) -> int:
        return self.edits[0].start

    def where(self, src: bytes) -> tuple[bytes, int]:
        """
        The source and offset that place the mutant in a function: the smallest change in the mutated file, where an
        inserted line already sits in its function (an indented line after a body's last one, a line above `def` that
        is not), or in the original file for a deletion, whose text is gone from the mutated one.
        """
        e = self.edits[0]
        return (src, e.at) if not e.key[3] else (self.apply(src), e.at)

    @property
    def old(self) -> str:
        return " … ".join(e.old for e in self.edits)

    @property
    def new(self) -> str:
        return " … ".join(e.new for e in self.edits)

    @property
    def id(self) -> str:
        return mutant_id(self.rel, "caller", [list(e.key) for e in self.edits])

    def apply(self, src: bytes) -> bytes:
        for e in sorted(self.edits, key=lambda e: e.start, reverse=True):
            src = src[: e.start] + e.new.encode() + src[e.end :]
        return src


def mutant_id(rel: str, kind: str, payload) -> str:
    """A short hash of what makes the mutant: the same input gives the same ID on any machine."""
    blob = json.dumps([rel, kind, payload], ensure_ascii=False, separators=(",", ":")).encode()
    return "m" + hashlib.sha256(blob).hexdigest()[:11]


def _line_of(src: bytes, offset: int) -> int:
    return src.count(b"\n", 0, offset) + 1


def _starts(src: bytes, find: bytes) -> list[int]:
    out, i = [], src.find(find)
    while i != -1:
        out.append(i)
        i = src.find(find, i + 1)
    return out


def locate(src: bytes, find: bytes, put: bytes, at_line: int | None, what: str) -> Edit:
    """The edit that turns ``find`` into ``put`` where ``find`` occurs once (or, given ``at_line``, on that line)."""
    if not find:
        raise SystemExit(f"srcly mutate: {what}: the old text is empty; give a line of context to place it")
    hits = _starts(src, find)
    by_line = len(hits) > 1
    if by_line and at_line is not None:
        hits = [h for h in hits if _line_of(src, h) == at_line] or hits
    if not hits:
        raise SystemExit(f"srcly mutate: {what}: the old text is not in the file (it must match exactly, "
                         "whitespace included)")
    if len(hits) > 1:
        lines = ", ".join(str(_line_of(src, h)) for h in hits[:6])
        raise SystemExit(f"srcly mutate: {what}: the old text occurs {len(hits)} times (lines {lines}); "
                         "give more context so it occurs once")
    start = hits[0]
    # The changed part: drop the lines old and new share at the start and at the end.
    a, b = find.splitlines(keepends=True), put.splitlines(keepends=True)
    head = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    pre = sum(len(x) for x in a[:head])
    old = b"".join(a[head : len(a) - tail])
    new = b"".join(b[head : len(b) - tail])
    if old == new:
        raise SystemExit(f"srcly mutate: {what}: the new text equals the old; nothing to mutate")
    s = start + pre
    o, n = old.decode("utf-8", errors="replace"), new.decode("utf-8", errors="replace")
    # The smallest change, so a patch's whole lines and a --replace of part of one make the same ID.
    i = 0
    while i < min(len(o), len(n)) and o[i] == n[i]:
        i += 1
    j = 0
    while j < min(len(o), len(n)) - i and o[-1 - j] == n[-1 - j]:
        j += 1
    at = s + len(o[:i].encode())
    key = (_line_of(src, at), at - (src.rfind(b"\n", 0, at) + 1), o[i : len(o) - j], n[i : len(n) - j])
    return Edit(s, s + len(old), o, n, _line_of(src, s), find.decode("utf-8", errors="replace"),
                put.decode("utf-8", errors="replace"), _line_of(src, start), key, at, by_line)


def _resolve_file(name: str, cwd: Path, top: Path, what: str) -> Path:
    for base in (cwd, top):
        for cand in (name, name[2:] if name[:2] in ("a/", "b/") else None):
            if cand and (base / cand).is_file():
                return (base / cand).resolve()
    raise SystemExit(f"srcly mutate: {what}: {name} is not a file (paths are relative to the current folder or the "
                     "Git root)")


def parse_replace(spec: str, cwd: Path, top: Path) -> tuple[Path, list[tuple[bytes, bytes, int | None]], str]:
    """
    ``<file>:<old>::<new>``: the file is up to the first ``:``, old up to the first ``::`` after it that no third ``:``
    follows, so an old text that ends in a colon (Python's ``if x:``) reads as ``if x:::<new>``. Text holding ``::``
    itself (a slice, a C++ name) needs ``--patch``.
    """
    file, sep, rest = spec.partition(":")
    cut = re.search(r"::(?!:)", rest)
    old, new = (rest[: cut.start()], rest[cut.end() :]) if cut else (rest, "")
    if not sep or not cut or not file:
        raise SystemExit(f"srcly mutate: --replace {spec[:60]}: give <file>:<old>::<new>")
    what = f"--replace {file}"
    return _resolve_file(file, cwd, top, what), [(old.encode(), new.encode(), None)], what


def parse_patch(text: bytes, cwd: Path, top: Path, what: str) -> tuple[Path, list[tuple[bytes, bytes, int | None]]]:
    """A unified diff of one file: each hunk's old side and new side, and the line the old side starts on."""
    files: list[str] = []
    hunks: list[tuple[bytes, bytes, int | None]] = []
    lines = text.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith(b"+++ "):
            name = ln[4:].split(b"\t")[0].decode().strip()
            if name != "/dev/null":
                files.append(name)
            i += 1
            continue
        m = HUNK.match(ln)
        if not m:
            i += 1
            continue
        old_n = int(m.group(2)) if m.group(2) is not None else 1
        new_n = int(m.group(4)) if m.group(4) is not None else 1
        old_line = int(m.group(1))
        old: list[bytes] = []
        new: list[bytes] = []
        left_old, left_new = old_n, new_n
        i += 1
        # The header's counts end the hunk: a removed line whose text starts "-- " reads "--- ...", not a new file.
        while i < len(lines) and (left_old > 0 or left_new > 0 or lines[i].startswith(b"\\")):
            body = lines[i]
            if body.startswith(b"\\"):
                # "\ No newline at end of file": the line before has no newline on its side.
                side = old if lines[i - 1].startswith((b"-", b" ")) else new
                if lines[i - 1].startswith(b" "):
                    old[-1] = old[-1].rstrip(b"\n")
                    new[-1] = new[-1].rstrip(b"\n")
                elif side:
                    side[-1] = side[-1].rstrip(b"\n")
            elif body.startswith(b" ") or body == b"":
                old.append(body[1:] + b"\n")
                new.append(body[1:] + b"\n")
                left_old, left_new = left_old - 1, left_new - 1
            elif body.startswith(b"-"):
                old.append(body[1:] + b"\n")
                left_old -= 1
            elif body.startswith(b"+"):
                new.append(body[1:] + b"\n")
                left_new -= 1
            else:
                raise SystemExit(f"srcly mutate: {what}: a hunk ends before its header's line counts")
            i += 1
        if left_old > 0 or left_new > 0:
            raise SystemExit(f"srcly mutate: {what}: a hunk ends before its header's line counts")
        hunks.append((b"".join(old), b"".join(new), old_line if old_n else old_line + 1))
    if not hunks:
        raise SystemExit(f"srcly mutate: {what}: no hunk (give a unified diff, such as git diff's)")
    if len(set(files)) != 1:
        raise SystemExit(f"srcly mutate: {what}: a patch changes one file (it names {len(set(files))}); "
                         "split it, one --patch per mutant")
    return _resolve_file(files[0], cwd, top, what), hunks


def build(kind: str, name: str, path: Path, top: Path, src: bytes,
          hunks: list[tuple[bytes, bytes, int | None]], what: str) -> CallerMutant:
    edits = tuple(sorted((locate(src, f, p, at, f"{what}, hunk {n + 1}" if len(hunks) > 1 else what)
                          for n, (f, p, at) in enumerate(hunks)), key=lambda e: e.start))
    for a, b in zip(edits, edits[1:]):
        if b.start < a.end:
            raise SystemExit(f"srcly mutate: {what}: two hunks change the same text (lines {a.line} and {b.line})")
    return CallerMutant(kind, name, edits, path.relative_to(top).as_posix())


def from_args(patches: list[str], replaces: list[str], cwd: Path, top: Path) -> list[tuple[Path, str, str, list, str]]:
    """
    ``(path, kind, name, hunks, what)`` for each ``--patch`` and ``--replace``, in the order given. When some cannot be
    made, srcly stops here, before anything runs, and names each of them: running the others first would take the
    same baseline twice.
    """
    out, bad = [], []
    for n, (kind, arg) in enumerate([("patch", p) for p in patches] + [("replace", r) for r in replaces]):
        try:
            out.append((n, _patch(arg, cwd, top) if kind == "patch" else _replace(arg, cwd, top)))
        except SystemExit as e:
            bad.append((n, str(e)))
    if len({spec[0] for _, spec in out}) == 1:  # several files have a stop of their own
        for n, (path, kind, name, hunks, what) in out:
            try:
                if path.is_relative_to(top):
                    build(kind, name, path, top, path.read_bytes(), hunks, what)
            except SystemExit as e:
                # Several --replace of one file differ only in their text.
                bad.append((n, str(e).replace(what, f'{what} "{name}"', 1) if kind == "replace" else str(e)))
    asked = len(patches) + len(replaces)
    if bad and asked == 1:
        raise SystemExit(bad[0][1])
    if bad:
        raise SystemExit(f"srcly mutate: {len(bad)} of {asked} changes cannot be made, so nothing ran:\n"
                         + "\n".join(f"  {why.removeprefix('srcly mutate: ')}" for _, why in sorted(bad)))
    return [spec for _, spec in out]


def _patch(arg: str, cwd: Path, top: Path) -> tuple[Path, str, str, list, str]:
    f = cwd / arg
    if not f.is_file():
        raise SystemExit(f"srcly mutate: --patch {arg}: not a file")
    what = f"--patch {arg}"
    path, hunks = parse_patch(f.read_bytes(), cwd, top, what)
    return path, "patch", os.path.basename(arg), hunks, what


def _replace(arg: str, cwd: Path, top: Path) -> tuple[Path, str, str, list, str]:
    path, hunks, what = parse_replace(arg, cwd, top)
    return path, "replace", _short(arg.partition(":")[2]), hunks, what


def _short(text: str, n: int = 40) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


# --- records for --replay ---------------------------------------------------------------------


def cache_dir() -> Path:
    base = os.environ.get("SRCLY_CACHE_DIR") or os.path.join(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache", "srcly")
    return Path(base) / "mutants"


def _record_file(mid: str, top: str) -> Path:
    # One record per mutant and checkout: the same mutant in two worktrees of one repo keeps two.
    return cache_dir() / mid / (hashlib.sha256(top.encode()).hexdigest()[:12] + ".json")


def save(records: list[dict], replace: bool = True) -> None:
    """
    One small JSON file per mutant ID and checkout; a failure to write never fails the run. ``replace=False`` (a
    listing) keeps a record that is there: it holds the command and tests a run used.
    """
    try:
        for r in records:
            f = _record_file(r["id"], r["top"])
            if not replace and f.exists():
                continue
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(r, indent=1))
    except OSError:
        pass


def load(mid: str, cwd: Path, flag: str = "--replay") -> dict:
    """The record of ``mid``: the one for the checkout ``cwd`` is in, else the only one; several elsewhere stop."""
    if not re.fullmatch(r"m[0-9a-f]{11}", mid):
        raise SystemExit(f"srcly mutate: {flag} {mid}: a mutant ID is m and 11 hex digits, such as m3f2a9c01b7d")
    recs = []
    for f in sorted((cache_dir() / mid).glob("*.json")):
        try:
            recs.append(json.loads(f.read_text()))
        except (OSError, ValueError):
            continue
    if not recs:
        raise SystemExit(f"srcly mutate: {flag} {mid}: no record of that mutant in {cache_dir()}; a run or a --list "
                         "records each mutant it planned, so run srcly mutate with --at, --patch or --replace first")
    here = [r for r in recs if cwd == Path(r["top"]) or cwd.is_relative_to(r["top"])]
    if len(here) == 1 or len(recs) == 1:
        return (here or recs)[0]
    raise SystemExit(f"srcly mutate: {flag} {mid}: that mutant ran in {len(recs)} checkouts "
                     f"({', '.join(r['top'] for r in recs)}); run {flag} from inside the one you mean")
