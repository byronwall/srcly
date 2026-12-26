"""srcly's ``copied-type-cast`` rule: a cast onto a same-name copy of the operand's type.

``fetchDoc(id) as Promise<DocDetail>`` where ``fetchDoc`` returns the
``DocDetail`` from ``docs.queries.ts`` and the file casts it to its own
``DocDetail``. The two types share a name but are two declarations, and the
cast is what keeps tsc from comparing them. ``duplicate-type`` finds the copied
declaration by its fields; this rule finds the cast that hides it, so it also
catches copies of a library type (``t.status as ChatThreadStatus`` onto a local
copy of Prisma's enum) and copies whose fields have drifted.

A cast (``x as T`` or ``<T>x``, not ``as const``) is reported when:

- the operand's type and ``T`` are both named types (a type alias, interface,
  class or enum) with the same name; for ``Promise<A> as Promise<B>`` the
  payloads ``A`` and ``B`` are compared;
- they are different symbols, so not one declaration seen twice or one
  interface merged across files;
- at least one of the two is declared in the project, not in a library or
  ``lib.d.ts`` (DOM's and Node's ``ReadableStream`` are not the project's copy).

Anonymous object types (``as { x: number }``) have no name and are left out.

``dead-nullish-fallback`` runs on the same Program: ``a ?? b`` or ``a?.b``
where the checker's type of ``a`` has no null or undefined, so the fallback
never runs or the ``?.`` guards nothing. It is left out when ``a`` comes from
an index or record lookup (``rows[0]``, ``env.KEY``, ``const [first] = rows``:
the checker drops ``undefined`` there unless ``noUncheckedIndexedAccess`` is
on), comes through a cast, ``!`` or a ``let x!: T`` declaration, is a
lib.d.ts member (``window.matchMedia?.()`` is a feature check), is a parameter
of a ``"use server"`` function (it arrives unchecked from the client), is a
parameter that a project call passes such a value (``select(rows[0])``), or its
type is ``any``, ``unknown`` or a type parameter; in vendored and generated files and in a ``ui/`` folder
(shadcn-style copied components, ``components/ui/``); and in a project without ``strictNullChecks``,
where every type reads as non-null. It is also left out when only an earlier check
removed the null (``if (!view.open) return; await save(); view.open?.key``) and an
``await`` or a project call since then let other code clear the value. A value whose
type also types parsed JSON stays listed with low confidence, names the read, and
gives no advice to drop the guard.

Both rules need the type checker, so they run a small Node script
(``copied_type_casts.mjs``) with the project's own ``typescript`` once per
tsconfig, for projects that install ``typescript``. Test files and ``.d.ts``
files are skipped. It is not run for portable (compare) snapshots.
"""

from __future__ import annotations

import hashlib
import json
import re
import os
import time
from pathlib import Path
from typing import Optional

from app.services import inputs, srcly_config
from app.services.deps.common import is_test_path
from app.services.file_classes import classify
from app.services.findings import typescript
from app.services.findings.model import Finding, rel_label
from app.services.findings.tools import _PRUNED_DIRS, SkippedTool, Tool, ToolFailed, find_up, first_line, run_process, timeout_for

SCRIPT = Path(__file__).with_name("copied_type_casts.mjs")
RULE = "copied-type-cast"
NULLISH = "dead-nullish-fallback"
RULES = (RULE, NULLISH)
_VENDORED_UI = re.compile(r"(^|/)ui/")
# The plain form of each optional chain: `a?.b` → `a.b`, `f?.()` → `f()`, `a?.[i]` → `a[i]`.
_PLAIN = {"property": "use `.`", "call": "call it with `()`", "element": "index it with `[]`"}


def _where(file: str, line: int, root: Path) -> str:
    """A declaration as ``path:line``: relative to the root, or from the package for a library."""
    path = Path(file)
    try:
        return f"{path.relative_to(root).as_posix()}:{line}"
    except ValueError:
        pass
    parts = path.parts
    if "node_modules" in parts:
        last = len(parts) - 1 - parts[::-1].index("node_modules")
        return f"{'/'.join(parts[last + 1:])}:{line}"
    return f"{path.name}:{line}"


def _base(root: Path) -> Path:
    return root if root.is_dir() else root.parent


def parse_output(stdout: str, root: Path, tool_id: str, project: Optional[Path] = None) -> tuple[list[Finding], list[str]]:
    """The script's JSON as findings.

    ``project`` (the repository root) is the one base for test classification
    and shown paths, so a scan of one file judges it like a scan of its
    folder, and two tsconfigs that check one cast give one message.
    """
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise ToolFailed(f"unreadable JSON output ({exc.msg})") from exc
    if data.get("error"):
        raise ToolFailed(str(data["error"]))
    shown = project if project is not None and project.is_dir() else _base(root)

    def base_of(path: Path) -> Path:
        return shown if shown in path.parents else _base(root)

    def rel(file: str) -> Optional[str]:
        path = Path(file)
        if path != root and root not in path.parents:
            return None
        return path.relative_to(base_of(path)).as_posix()

    def keep(file: str) -> bool:
        r = rel(file)
        return r is not None and not is_test_path(r)

    files = [f for f in data.get("files", []) if keep(f)]
    findings = []
    for cast in data.get("casts", []):
        if not keep(cast["file"]):
            continue
        name, src, tgt = cast["name"], cast["source"], cast["target"]
        findings.append(
            Finding(
                path=cast["file"],
                line=cast["line"],
                end_line=cast["endLine"],
                column=cast["column"],
                rule=RULE,
                message=(
                    f"`{cast['text']}` casts the `{name}` from {_where(src['file'], src['line'], shown)} "
                    f"to a different `{name}`, declared in {_where(tgt['file'], tgt['line'], shown)}. "
                    f"The cast keeps tsc from comparing the two copies. Keep one declaration, import it, "
                    f"and drop the cast."
                ),
                severity="warning",
                tool=tool_id,
            )
        )
    for fb in data.get("fallbacks", []):
        r = rel(fb["file"])
        if r is None or is_test_path(r) or _VENDORED_UI.search(r) or classify(r, base_of(Path(fb["file"])))[0] in ("vendored", "generated"):
            continue
        if fb["kind"] == "??":
            message = (
                f"`{fb['operand']}` is `{fb['type']}`, which has no null or undefined, so `?? {fb['fallback']}` "
                f"never runs; drop the fallback, or fix the type if the value can be missing"
            )
        else:
            message = (
                f"`{fb['operand']}` is `{fb['type']}`, which has no null or undefined, so the `?.` guards nothing; "
                f"{_PLAIN.get(fb.get('access'), _PLAIN['property'])}, or fix the type if the value can be missing"
            )
        source = fb.get("untrusted")
        if source:
            where = rel(source["file"]) or source["file"]
            # No advice to drop it: nothing checked that the data matches the type.
            message = (
                f"`{fb['operand']}` is typed `{fb['type']}`, with no null or undefined, but it may hold what {source['kind']} "
                f"read at {where}:{source['line']}. Keep the `{fb['kind']}` unless that data is checked, or fix the type"
            )
        finding = Finding(fb["file"], fb["line"], fb["endLine"], fb["column"], NULLISH, message, "warning", tool_id)
        if source:
            finding.confidence = "low"
            finding.why = f"`{source['via']}` is `{source['type']}`, which also types what {source['kind']} reads at {where}:{source['line']}: the data may not match it"
        elif "untrusted" in fb:
            finding.confidence, finding.why = "high", "no JSON.parse or .json() result has its type"
        findings.append(finding)
    return findings, files


_INPUTS = typescript.TS_EXTENSIONS + (".json",)


def project_inputs(directory: Path) -> str:
    """A digest of the TS and JSON files under a tsconfig's folder (path, size, mtime).

    The checker reads files outside the scanned folder (a sibling's exported
    type), so the scan's own fingerprint cannot tell when a cached result is stale.
    """
    digest = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(directory):
        dirnames[:] = sorted(d for d in dirnames if d not in _PRUNED_DIRS and not d.startswith("."))
        for name in sorted(filenames):
            if name.endswith(_INPUTS):
                try:
                    st = os.stat(os.path.join(dirpath, name))
                except OSError:
                    continue
                digest.update(f"{dirpath}/{name}:{st.st_size}:{st.st_mtime_ns}\n".encode())
    return digest.hexdigest()[:16]


class CopiedTypeCastTool(Tool):
    rules = RULES

    def __init__(self, root: Path, config: Path, node: str, label_base: Path, newer_options: bool = False, home: Optional[Path] = None) -> None:
        name = rel_label(config, label_base)
        super().__init__(
            id=f"srcly-casts:{name}",
            tool="srcly-casts",
            label=f"srcly type-checked rules ({name})",
            source="srcly defaults",
            root=root,
            extensions=typescript.TS_EXTENSIONS,
            timeout=timeout_for("srcly-casts"),
            # `[classes]` in srcly.toml can hide a file's fallbacks; it sits outside a scoped scan's folder.
            signature_paths=(config, SCRIPT, srcly_config.load(root).repo / srcly_config.FILE_NAME),
            home=home,
        )
        self.config = config
        self.node = node
        self.project = label_base
        self.newer_options = newer_options

    def signature(self) -> str:
        # The checker can read any file in the repository (a workspace package, `../shared`).
        inputs = self.project if self.project.is_dir() else self.config.parent
        return f"{super().signature()}|inputs={project_inputs(inputs)}|newer_options={self.newer_options}"

    def check(self):
        root = self.root.resolve()
        # A package that checks with tsgo or a newer TypeScript may name options this TypeScript does not know.
        extra = ["--allow-unknown-options"] if self.newer_options else []
        typescript.note_installs(self.config.parent)
        started = time.time_ns()
        out = run_process([self.node, str(SCRIPT), str(self.config), str(root), *extra], self.config.parent, self.timeout)
        if out.returncode != 0:
            raise ToolFailed(first_line(out.stderr or out.stdout) or f"exit code {out.returncode}")
        found = parse_output(out.stdout, root, self.id, self.project)
        try:
            data = json.loads(out.stdout)
        except json.JSONDecodeError:
            data = {}
        self.unchecked = dict(data.get("unchecked") or {}) if isinstance(data, dict) else {}
        # The declarations it read under node_modules are inputs of a cached result (#495).
        for read in (data.get("inputs") or []) if isinstance(data, dict) else []:
            inputs.note_read(Path(read), started)
        return found


def _configs(root: Path, stop: Optional[Path]) -> list[tuple[Path, str, str, bool]]:
    """
    Every tsconfig for ``root``: (config, why the rule cannot check it, empty
    when it can; why its package skips it; whether its config may name options
    this TypeScript does not know). The package model skips a package that is
    not installed, as tsc does.
    """
    from app.services.dataflow.availability import locate_node

    node = locate_node()
    out = []
    scheduled = 0
    for config in typescript.tsconfigs(root, stop):
        skip, newer = typescript.package_gate(config, stop)
        why = skip or (
            f"over the limit of {typescript.MAX_TSC_PROJECTS} projects" if scheduled >= typescript.MAX_TSC_PROJECTS
            else "no node_modules/typescript" if not find_up(config.parent, "node_modules/typescript/package.json")
            else "no Node on PATH (set SRCLY_NODE)" if node is None
            else ""
        )
        scheduled += not skip
        out.append((config, why, skip, newer))
    return out


def plan(root: Path, stop: Optional[Path] = None) -> list[Tool]:
    """One run per tsconfig the rule can check, as many as ``tsc`` gets."""
    from app.services.dataflow.availability import locate_node

    label_base = stop or root
    found = _configs(root, stop)
    node = locate_node() if any(not why for _, why, _, _ in found) else None
    out: list[Tool] = []
    for config, why, _, newer in found:
        # One scope per config, shared by its run, its failure and its skip (``typescript.plan``).
        home = typescript.home_of(config, root)
        name = rel_label(config, label_base)
        if why:
            # Planned, so its files read as not checked by the rule: a count there is a lower bound.
            out.append(SkippedTool(f"srcly-casts:{name}", "srcly-casts", f"srcly type-checked rules ({name})",
                                   root, typescript.TS_EXTENSIONS, why, RULES, home=home))
        else:
            out.append(CopiedTypeCastTool(root, config, node, label_base, newer, home))
    return out
