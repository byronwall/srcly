"""
Generated plain-English summaries for claimed files that state no description of their own (#533).

Srcly holds no model keys, so it never writes a summary itself. ``srcly describe .`` prints a prompt
pack: each claimed code file with no description and no current summary, with its path, content
hash and text. An agent answers it, and ``srcly describe . --apply answers.json`` stores the answers.

The store lives in Srcly's cache, never in the repo: ``<cache>/summaries/<root key>.json``, one
entry per path with the summary and the hash of the text it describes. A summary is shown marked as
generated, and as "may be stale" when the file's current hash differs from the stored one: the file
changed after the summary was written. The hash is SHA-256 of the file's bytes, read by one function
(``read_bytes``) in the pack, the store and the check, so they agree on one value. That reader refuses a
path that resolves outside the repo (a symlink to a private file), so no pack carries text from there.

A file's own description always wins; a summary only fills the gap. Nothing here is required to read
a map: a missing, unreadable or corrupt store is an empty one.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

try:
    import fcntl
except ImportError:  # Windows: ``_locked`` takes a lock file instead
    fcntl = None  # type: ignore[assignment]

from app.services.cache import cache_dir, write_atomic

FORMAT = 1
PACK_LINES = 400  # lines of each file in a prompt pack; a longer file is cut with a note


HASH_RE = re.compile(r"^[0-9a-f]{64}$")


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_bytes(root: Path, rel: str) -> Optional[bytes]:
    """The file's bytes, or None when it is missing or resolves outside ``root``."""
    try:
        path = (root / rel).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            return None
        return path.read_bytes()
    except OSError:
        return None


def decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def store_path(root: Path) -> Path:
    key = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:32]
    return cache_dir().parent / "summaries" / f"{key}.json"


def load(root: Path) -> Dict[str, Dict[str, Any]]:
    """``{path: {"summary", "hash", "created_at"}}`` for ``root``; empty when there is no usable store."""
    try:
        data = json.loads(store_path(root).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("root") != str(root.resolve()):
        return {}
    files = data.get("files")
    if not isinstance(files, dict):
        return {}
    return {
        p: e
        for p, e in files.items()
        if isinstance(e, dict) and isinstance(e.get("summary"), str) and e["summary"] and isinstance(e.get("hash"), str)
    }


def _save(root: Path, files: Dict[str, Dict[str, Any]]) -> None:
    path = store_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, json.dumps({"format": FORMAT, "root": str(root.resolve()), "files": files}, indent=1, sort_keys=True).encode("utf-8"))


def shown(entry: Optional[Dict[str, Any]], data: Optional[bytes]) -> Optional[Dict[str, Any]]:
    """The summary as the view shows it, or None. ``stale``: the file's bytes are not the ones it describes."""
    if entry is None or data is None:
        return None
    return {"text": entry["summary"], "generated": True, "stale": entry["hash"] != content_hash(data)}


def annotate(root: Path, result: Dict[str, Any]) -> None:
    """
    Put the stored summaries on a check result, fresh: each ref with no description of its own gets
    ``summary``, and ``descriptions`` gets ``summarized`` and ``stale``. Freshness is read from the
    files' bytes every time, so a result reused by the API never shows a summary as current after
    the file changed (an edit Git does not report, such as a line-ending change, included).
    """
    stored = load(root)
    seen: Dict[str, Optional[Dict[str, Any]]] = {}

    def get(rel: str) -> Optional[Dict[str, Any]]:
        if rel not in seen:
            seen[rel] = shown(stored.get(rel), read_bytes(root, rel)) if rel in stored else None
        return seen[rel]

    def count(paths: List[str]) -> Dict[str, int]:
        gen = [s for p in paths if (s := seen.get(p))]
        return {"summarized": len(gen), "stale": sum(s["stale"] for s in gen)}

    claimed: Dict[str, None] = {}
    for n in result.get("nodes") or []:
        own: Dict[str, None] = {}
        for r in n["refs"]:
            r.pop("summary", None)
            if r["exists"] and not r.get("description") and (s := get(r["path"])):
                r["summary"] = s
            if r["role"] != "tests" and "loc" in r:  # the node's own claimed code, as `descriptions` counts it
                own[r["path"]] = None
        claimed.update(own)
        if "descriptions" in n:
            n["descriptions"].update(count(list(own)))
    if "descriptions" in result:
        result["descriptions"].update(count(list(claimed)))


# -- the prompt pack ------------------------------------------------------------------


def wanted(result: Dict[str, Any], capability: Optional[str] = None) -> List[Tuple[str, List[str]]]:
    """
    ``[(path, [claimant IDs])]``: the claimed code files with no description and no current summary,
    in map order. With ``capability``, only that node's and its descendants' files.
    """
    nodes = result.get("nodes") or []
    if capability is not None:
        by_id = {n["id"]: n for n in nodes}
        if capability not in by_id:
            raise SystemExit(f"no capability {capability!r} in the map")
        keep, stack = set(), [capability]
        while stack:
            cid = stack.pop()
            keep.add(cid)
            stack.extend(by_id[cid]["children"])
        nodes = [n for n in nodes if n["id"] in keep]
    out: Dict[str, List[str]] = {}
    for n in nodes:
        for r in n["refs"]:
            # `loc` marks an eligible code file; a test, doc or missing path never gets a summary.
            if r["role"] == "tests" or "loc" not in r or r.get("description"):
                continue
            s = r.get("summary")
            if s and not s["stale"]:
                continue
            ids = out.setdefault(r["path"], [])
            if n["id"] not in ids:
                ids.append(n["id"])
    return list(out.items())


def render_pack(root: Path, files: List[Tuple[str, List[str]]]) -> str:
    command = f"srcly describe {shlex.quote(str(root))}"  # this repo, wherever the agent runs it from
    head = [
        f"# Summaries to write: {len(files)} files",
        "",
        "Each file below is claimed by a capability in this repo's map but does not say what it does (no module",
        "docstring, no leading header comment). Read each file and write one or two plain sentences: what the",
        "file does for the product or the code around it. Name the main thing it exports or handles. Do not",
        "restate the path, list every function, or guess at what you cannot see in the text.",
        "",
        "Answer with one JSON file, a list with one object per file. Copy `path` and `hash` exactly as given:",
        "",
        "```json",
        '[{"path": "src/example.ts", "hash": "<hash>", "summary": "One or two sentences."}]',
        "```",
        "",
        f"Then store the answers: `{command} --apply <answers.json>`. Srcly keeps them in its own cache, not in the repo.",
    ]
    if not files:
        head += ["", "Every claimed code file has a description or a current summary. Nothing to write."]
    out = head
    for rel, ids in files:
        data = read_bytes(root, rel)
        if data is None:
            continue
        lines = decode(data).splitlines()
        cut = len(lines) > PACK_LINES
        body = "\n".join(lines[:PACK_LINES])
        fence = "````" if "```" in body else "```"
        out += [
            "",
            f"## {rel}",
            "",
            f"- hash: `{content_hash(data)}`",
            f"- claimed by: {', '.join(f'`{i}`' for i in ids)}",
            "",
            f"{fence}{_lang(rel)}",
            body,
            fence,
        ]
        if cut:
            out.append(f"(first {PACK_LINES} of {len(lines)} lines)")
    return "\n".join(out) + "\n"


def _lang(rel: str) -> str:
    return {".py": "python", ".ts": "ts", ".tsx": "tsx", ".js": "js", ".jsx": "jsx", ".astro": "astro", ".svelte": "svelte", ".vue": "vue"}.get(Path(rel).suffix, "")


# -- applying answers -----------------------------------------------------------------


def apply(root: Path, answers: Any) -> Tuple[int, int, List[str]]:
    """
    Store ``answers``, a list of ``{path, hash, summary}``. Returns ``(stored, already stale, problems)``.
    ``hash`` is the pack's hash of the text the summary was written for, and it is required: the file
    may have changed since the pack. A hash that no longer matches is stored as given, so the view
    shows the summary as "may be stale" rather than vouching for text the agent never read.
    """
    if not isinstance(answers, list):
        return 0, 0, ["the answers must be a JSON list of {path, hash, summary} objects"]
    from app.services.capabilities.check import _head_tree

    listed = _head_tree(root).files  # Reject stale index spellings just as the map check does.
    with _locked(root):
        store = load(root)
        stored, stale, problems = _merge(root, answers, listed, store)
        if stored:
            _save(root, store)
    return stored, stale, problems


LOCK_WAIT = 30.0  # a lock file older than this is a crashed run's: break it (a store write takes milliseconds)


@contextmanager
def _locked(root: Path) -> Iterator[None]:
    """One writer at a time per repo, across processes: two agents applying at once keep both answers.
    Unix holds ``flock`` on a lock file. Where ``fcntl`` is missing (Windows), the lock is the file's
    existence: ``O_EXCL`` creates it, a second writer retries until it is removed."""
    path = store_path(root).with_suffix(".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    if fcntl is None:
        with _lock_file(path):
            yield
        return
    with open(path, "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


@contextmanager
def _lock_file(path: Path) -> Iterator[None]:
    held = path.with_suffix(".held")
    deadline = time.monotonic() + 2 * LOCK_WAIT
    while True:
        try:
            os.close(os.open(held, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            try:
                if time.time() - held.stat().st_mtime > LOCK_WAIT:
                    held.unlink(missing_ok=True)
                    continue
            except OSError:
                continue
            if time.monotonic() > deadline:
                raise TimeoutError(f"Another `describe --apply` holds {held}; remove it if no run is active")
            time.sleep(0.02)
    try:
        yield
    finally:
        held.unlink(missing_ok=True)


def _merge(root: Path, answers: List[Any], listed: Set[str], store: Dict[str, Dict[str, Any]]) -> Tuple[int, int, List[str]]:
    stored = stale = 0
    problems: List[str] = []
    for i, a in enumerate(answers):
        if not isinstance(a, dict):
            problems.append(f"answer {i}: not an object")
            continue
        rel, summary, given = a.get("path"), a.get("summary"), a.get("hash")
        if not isinstance(rel, str) or not rel:
            problems.append(f"answer {i}: no path")
            continue
        if not isinstance(summary, str) or not summary.strip():
            problems.append(f"{rel}: the summary is empty")
            continue
        if not isinstance(given, str) or not HASH_RE.match(given):
            problems.append(f"{rel}: copy the file's hash from the pack (64 hex digits)")
            continue
        data = read_bytes(root, rel) if rel in listed else None
        if data is None:
            problems.append(f"{rel}: not a file in {root} (write the path exactly as the pack gives it)")
            continue
        stale += given != content_hash(data)
        store[rel] = {"summary": " ".join(summary.split()), "hash": given, "created_at": time.time()}
        stored += 1
    return stored, stale, problems


def run(root: Path, capability: Optional[str], answers_path: Optional[str], out: Optional[str]) -> int:
    from app.services.capabilities.check import check

    root = root.resolve()
    if answers_path:
        try:
            answers = json.loads(Path(answers_path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SystemExit(f"cannot read {answers_path}: {exc}")
        stored, stale, problems = apply(root, answers)
        print(f"Stored {stored} summaries in {store_path(root)}." + (f" {stale} already stale: the file changed after its pack." if stale else ""))
        for p in problems:
            print(f"  skipped: {p}")
        return 1 if problems else 0
    result = check(root, None)
    if result["status"] != "checked":
        raise SystemExit("no capabilities map (docs/capabilities/*.yaml): nothing to describe")
    text = render_pack(root, wanted(result, capability))
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0
