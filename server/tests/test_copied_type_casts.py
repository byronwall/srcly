"""``copied-type-cast`` on a small project, through the real TypeScript checker. Skips without Node or engine/node_modules."""

import os
import shutil
from pathlib import Path

import pytest

from app.services.dataflow.availability import ENGINE_DIR
from app.services.findings import copied_type_casts, listing
from app.services.findings.runner import run_tools
from app.services.findings.tools import run

TS = ENGINE_DIR / "node_modules" / "typescript"
pytestmark = pytest.mark.skipif(shutil.which("node") is None or not TS.is_dir(), reason="needs Node and engine/node_modules")


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def project(root: Path, config: str = '{ "compilerOptions": { "strict": true, "lib": ["es2022", "dom"] }, "include": ["src"] }\n') -> Path:
    root = root.resolve()
    (root / "node_modules").mkdir(parents=True)
    (root / "node_modules" / "typescript").symlink_to(TS.resolve())
    write(root, "tsconfig.json", config)
    return root


def findings_of(root: Path, scan: Path | None = None):
    tools = copied_type_casts.plan(scan or root, root)
    assert [t.id for t in tools] == ["srcly-casts:tsconfig.json"]
    result, findings = run(tools[0])
    return result, {(Path(f.path).relative_to(root).as_posix(), f.line): f.message for f in findings}


def test_a_cast_onto_a_same_name_copy_is_reported_and_other_casts_are_not(tmp_path: Path):
    root = project(tmp_path)
    write(
        root,
        "src/api.ts",
        "export type Doc = { id: string; title: string };\n"
        'export type Status = "open" | "done";\n'
        "export declare function fetchDoc(id: string): Promise<Doc>;\n"
        "export declare function status(): Status;\n"
        "export enum Level { Low, High }\n"
        "export enum Only { Unknown }\n"
        "export declare const level: Level;\n",
    )
    write(
        root,
        "src/view.ts",
        'import { fetchDoc, status, type Doc as Shared } from "./api";\n'
        "type Doc = { id: string; title: string; extra?: number };\n"
        'type Status = "open" | "done";\n'
        # True: the payload of the promise is a same-name copy, and so is the union alias.
        'export const a = fetchDoc("1") as Promise<Doc>;\n'
        "export const b = status() as Status;\n"
        # False: the same declaration under another local name, an anonymous shape, `as const`, a lib type.
        'export const c = fetchDoc("1") as Promise<Shared>;\n'
        "export const d = ({ id: \"1\" }) as { id: string };\n"
        'export const e = ["x"] as const;\n'
        "export const f = new Blob().stream() as ReadableStream<Uint8Array>;\n"
        # True: a narrowed enum value still stands for its enum.
        'import { Level as ApiLevel, Only, level } from "./api";\n'
        "enum Level { Low, High }\n"
        "export const g = (level === ApiLevel.Low ? level : ApiLevel.Low) as Level;\n"
        "export const h = ApiLevel.Low as Level;\n"
        # False: a one-member enum's value is not a type named after the member; type parameters are not copies.
        "type Unknown = { u: 1 };\n"
        "export const i = Only.Unknown as Unknown;\n"
        "export function j<T>(x: T) { return <T,>(y: T) => x as T; }\n"
        # False: an alias with another name is not a same-name copy, even though the checker folds it to `Doc`.
        "type Other = Shared;\n"
        'export const k = fetchDoc("1") as Promise<Other>;\n'
        'export const l = fetchDoc("1") as (Promise<(Other)>);\n'
        # False: an alias that wraps its argument; the payload is anonymous, not `Doc`.
        "type Wrapped<T> = Promise<{ data: T }>;\n"
        'export const m = fetchDoc("1") as unknown as Promise<Shared> as Wrapped<Doc>;\n',
    )
    # Tests are skipped, also when the scan is that one file.
    write(root, "src/tests/case.ts", 'import { status } from "../api";\ntype Status = "open" | "done";\nexport const t = status() as Status;\n')
    # Tests are skipped.
    write(root, "src/view.test.ts", 'import { status } from "./api";\ntype Status = "open" | "done";\nexport const t = status() as Status;\n')

    result, got = findings_of(root)
    assert result.status == "ok", result.reason
    assert sorted(Path(f).relative_to(root).as_posix() for f in result.files) == ["src/api.ts", "src/view.ts"]
    assert list(got) == [("src/view.ts", 4), ("src/view.ts", 5), ("src/view.ts", 12), ("src/view.ts", 13)]
    assert got[("src/view.ts", 4)].startswith(
        '`fetchDoc("1") as Promise<Doc>` casts the `Doc` from src/api.ts:1 to a different `Doc`, declared in src/view.ts:2.'
    )
    assert "`Status` from src/api.ts:2" in got[("src/view.ts", 5)]
    _, one = findings_of(root, root / "src/tests/case.ts")
    assert one == {}


def test_written_names_decide_an_import_type_target_and_a_folded_primitive_operand(tmp_path: Path):
    root = project(tmp_path)
    write(
        root,
        "src/api.ts",
        "export type Doc = { id: string; title: string };\n"
        "export declare const doc: Doc;\n"
        "export type Id = number;\n"
        "export declare const id: Id;\n"
        "export declare function nextId(): Id;\n"
        "export interface Row { id: Id }\n"
        "export declare const row: Row;\n"
        "export declare function findRow(): Row | undefined;\n"
        "export type Num = number;\n"
        "export declare function count(): Num;\n"
        "export declare const flag: boolean;\n"
        "export declare const ra: { get(): Id; id: Id };\n"
        "export declare const rb: { get(): Num; id: Num };\n"
        "export declare const u: { get(): Id; id: Id } | { get(): Num; id: Num };\n",
    )
    # A second `Doc`, which `Other` names under another name.
    write(root, "src/local.ts", "export type Doc = { id: string; title: string; local: true };\n")
    write(
        root,
        "src/view.ts",
        'import * as Local from "./local";\n'
        'import { doc, id, nextId, row, findRow, count, flag, ra, rb, u } from "./api";\n'
        "export type Other = Local.Doc;\n"
        "type Id = number;\n"
        # False: an alias with another name, written plainly or through an inline import.
        "export const a = doc as Other;\n"
        'export const b = doc as import("./view").Other;\n'
        # True: the operand's producer wrote the exported `Id`; the cast names a local copy.
        "export const c = id as Id;\n"
        "export const d = nextId() as Id;\n"
        "export const e = row.id as Id;\n"
        # False: a literal has no producer that names a type; an optional read is `Id | undefined`, not `Id`.
        "export const f = 1 as Id;\n"
        "export const g = findRow()?.id as Id;\n"
        # False: two producers, only one of which names `Id`.
        "export const h = (flag ? nextId : count)() as Id;\n"
        "export const i = (flag ? ra : rb).get() as Id;\n"
        "export const j = (flag ? ra : rb).id as Id;\n"
        # False (#596): a union receiver has two producers, though the checker reads its first member's.
        "export const k = u.id as Id;\n"
        "export const l = u.get() as Id;\n"
        # True (#620): an unannotated const takes its initializer's producer.
        "const later = nextId();\n"
        "export const m = later as Id;\n"
        # False: a conditional initializer has two producers.
        "const either = flag ? nextId() : count();\n"
        "export const n = either as Id;\n",
    )
    result, got = findings_of(root)
    assert result.status == "ok", result.reason
    assert list(got) == [("src/view.ts", 7), ("src/view.ts", 8), ("src/view.ts", 9), ("src/view.ts", 18)]
    assert "`Id` from src/api.ts:3 to a different `Id`, declared in src/view.ts:4" in got[("src/view.ts", 7)]


def test_two_configs_that_check_one_cast_report_it_once(tmp_path: Path):
    root = project(tmp_path, '{ "include": ["pkg"] }\n')
    write(root, "pkg/tsconfig.json", "{}\n")
    write(root, "pkg/api.ts", "export type Doc = { id: string };\nexport declare const doc: Doc;\n")
    write(root, "pkg/view.ts", 'import { doc } from "./api";\ntype Doc = { id: string };\nexport const a = doc as Doc;\n')
    tools = copied_type_casts.plan(root)
    assert [t.id for t in tools] == ["srcly-casts:pkg/tsconfig.json", "srcly-casts:tsconfig.json"]
    result = run_tools(root, tools)
    assert [(f.line, f.rule) for f in result.findings] == [(3, "copied-type-cast")]
    assert "from pkg/api.ts:1" in result.findings[0].message


def test_an_unbuilt_project_reference_is_read_from_its_sources(tmp_path: Path):
    root = project(tmp_path, '{ "files": ["app/view.ts"], "references": [{ "path": "./lib" }], "compilerOptions": { "strict": true, "disableSourceOfProjectReferenceRedirect": true } }\n')
    write(root, "lib/tsconfig.json", '{ "compilerOptions": { "composite": true, "outDir": "out" }, "include": ["*.ts"] }\n')
    write(root, "lib/api.ts", "export type Doc = { id: string };\nexport declare const doc: Doc;\n")
    write(root, "app/view.ts", 'import { doc } from "../lib/api";\ntype Doc = { id: string };\nexport const a = doc as Doc;\n')
    tool = next(t for t in copied_type_casts.plan(root) if t.id == "srcly-casts:tsconfig.json")
    result, findings = run(tool)
    assert result.status == "ok", result.reason
    assert [(Path(f.path).relative_to(root).as_posix(), f.line) for f in findings] == [("app/view.ts", 3)]


def test_one_file_as_the_root_is_checked_and_a_change_outside_it_is_a_new_signature(tmp_path: Path):
    root = project(tmp_path)
    write(root, "src/api.ts", "export type Doc = { id: string };\nexport declare const doc: Doc;\n")
    write(root, "src/ui/view.ts", 'import { doc } from "../api";\ntype Doc = { id: string };\nexport const a = doc as Doc;\n')
    view = root / "src/ui/view.ts"
    result, got = findings_of(root, view)
    assert [Path(f).relative_to(root).as_posix() for f in result.files] == ["src/ui/view.ts"]
    assert list(got) == [("src/ui/view.ts", 3)]
    assert "`Doc` from src/api.ts:1" in got[("src/ui/view.ts", 3)]
    # The checker reads api.ts, outside the scanned folder, so it is part of the cache signature.
    tool = copied_type_casts.plan(root / "src/ui", root)[0]
    before = tool.signature()
    write(root, "src/api.ts", "export type ApiDoc = { id: string };\nexport declare const doc: ApiDoc;\n")
    os.utime(root / "src/api.ts", ns=(1, 1))
    assert tool.signature() != before


def test_a_broken_tsconfig_is_na_not_zero(tmp_path: Path):
    root = project(tmp_path, '{ "extends": "./missing-base.json", "include": ["src"] }\n')
    write(root, "src/a.ts", "export const a = 1 as number;\n")
    result, got = findings_of(root)
    assert result.status == "na" and "missing-base.json" in result.reason


def test_configs_it_cannot_check_make_the_rule_na(tmp_path: Path):
    root = tmp_path.resolve()
    for name in "abcdefg":
        write(root, f"{name}/tsconfig.json", "{}\n")
    # Planned as skipped, each over its own folder, so its files read as not checked by the rule.
    skipped = copied_type_casts.plan(root)
    assert [(t.label, t.reason, t.home) for t in (skipped[0], skipped[-1])] == [
        ("srcly type-checked rules (a/tsconfig.json)", "no node_modules/typescript", root / "a"),
        ("srcly type-checked rules (g/tsconfig.json)", "over the limit of 6 projects", root / "g"),
    ]
    got = listing.build(root, run_tools(root, skipped), skipped, ["copied-type-cast", "dead-nullish-fallback"])
    assert [r["count"] for r in got["rules"]] == [None, None]
    assert got["unknown_rules"] == []
    assert "srcly type-checked rules (g/tsconfig.json) not run: over the limit of 6 projects" in got["rules"][0]["reason"]


def test_a_fallback_on_a_type_that_also_types_parsed_json_is_low_confidence(tmp_path: Path):
    """explorEDA's savedViewsHistory.ts:613 (TASK-0123): `scale.name ?? scale.id` on saved user JSON."""
    root = project(tmp_path)
    write(
        root,
        "src/session.ts",
        "export type SerializedColorScale = { id: string; name: string };\n"
        "export type SavedDataStructure = { colorScales: SerializedColorScale[] };\n"
        "export type SavedViewsSession = { views: { settings: SavedDataStructure }[] };\n"
        "export const loadRaw = (raw: string) => JSON.parse(raw) as SavedViewsSession;\n"
        # A library type is every value's: parsed `string[]` says nothing about other string arrays.
        "export const names = (raw: string) => JSON.parse(raw) as string[];\n"
        # A generic helper: its callers' types are the parsed ones. A JSON deep copy of a typed value is not.
        "export type Other = { label: string; id: string };\n"
        "export async function getJson<T>(url: string): Promise<T> { return (await (await fetch(url)).json().catch(() => ({}))) as T; }\n"
        "export const other = () => getJson<Other>('/o');\n"
        "export const copy = <T,>(v: T) => JSON.parse(JSON.stringify(v)) as T;\n"
        # The helper casts the promise, not the value (X9).
        "export type Doc = { title: string; id: string };\n"
        "export function readJson<T>(res: Response): Promise<T> { return res.json() as Promise<T>; }\n"
        "export const doc = (res: Response) => readJson<Doc>(res);\n"
        # The value crosses a second `then` and a cache with no cast (#1045); the last one is not parsed data.
        "export type Pr = { body: string };\n"
        "export type Note = { body: string };\n"
        "export type Local = { body: string };\n"
        "export const prs = new Map<string, Pr>();\n"
        "export const load = (k: string) => fetch(k).then((r) => r.json()).then((body) => { prs.set(k, body); });\n"
        "export const note = async (r: Response): Promise<Note> => { const got = await r.json(); return got.note; };\n"
        "export const local = new Map<string, Local>([['a', { body: 'b' }]]);\n"
        # An async helper that returns the parsed value with no cast.
        "export type Slugs = { slugs: string[] };\n"
        "async function read<T>(r: Response): Promise<T> { const got = await r.json(); return got; }\n"
        "export const slugs = (r: Response) => read<Slugs>(r);\n",
    )
    write(
        root,
        "src/history.ts",
        'import type { SerializedColorScale } from "./session";\n'
        "type Point = { x: number; label: string };\n"
        "type Store = { getColumnNames: () => string[] };\n"
        "export const nameOf = (scale: SerializedColorScale) => scale.name ?? scale.id;\n"
        "export const xOf = (p: Point) => p.x ?? 0;\n"
        "export const columns = (s: Store) => s.getColumnNames?.();\n"
        'import type { Other } from "./session";\n'
        "export const labelOf = (o: Other) => o.label ?? o.id;\n"
        'import type { Doc } from "./session";\n'
        "export const titleOf = (d: Doc) => d.title ?? d.id;\n"
        'import { local, prs, type Note } from "./session";\n'
        "export const prBody = (k: string) => { const pr = prs.get(k); return pr ? pr.body?.trim() : null; };\n"
        "export const noteBody = (n: Note) => n.body?.trim();\n"
        "export const localBody = (k: string) => { const l = local.get(k); return l ? l.body?.trim() : null; };\n"
        'import type { Slugs } from "./session";\n'
        "export const count = (s: Slugs) => s.slugs?.length;\n",
    )
    tools = copied_type_casts.plan(root, root)
    _, findings = run(tools[0])
    got = {(Path(f.path).name, f.line): (f.confidence, f.why) for f in findings if f.rule == "dead-nullish-fallback"}
    assert {k: tier for k, (tier, _) in got.items()} == {
        ("history.ts", 4): "low", ("history.ts", 5): "high", ("history.ts", 6): "high", ("history.ts", 8): "low",
        ("history.ts", 10): "low", ("history.ts", 12): "low", ("history.ts", 13): "low", ("history.ts", 14): "high",
        ("history.ts", 16): "low",
    }
    assert got[("history.ts", 4)][1] == (
        "`scale` is `SerializedColorScale`, which also types what JSON.parse reads at src/session.ts:4: the data may not match it"
    )


def test_a_scoped_scan_reads_srcly_toml_classes_as_the_repo_scan_does(tmp_path: Path):
    """#746: a `[classes]` glob is relative to the Git root; a scan of a subfolder or one file must apply it too."""
    import subprocess

    root = project(tmp_path)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    write(root, "srcly.toml", '[classes]\ngenerated = ["src/gen/client.ts"]\n')
    write(root, "src/gen/client.ts", 'export const pick = (x: string) => x ?? "a";\n')
    write(root, "src/view.ts", 'export const show = (x: string) => x ?? "b";\n')

    def nullish(scan: Path) -> list[str]:
        tool = copied_type_casts.plan(scan, root)[0]
        return sorted(Path(f.path).relative_to(root).as_posix() for f in run(tool)[1] if f.rule == "dead-nullish-fallback")

    assert nullish(root) == ["src/view.ts"]
    assert nullish(root / "src") == ["src/view.ts"]
    assert nullish(root / "src" / "gen") == []
    assert nullish(root / "src" / "gen" / "client.ts") == []
    # srcly.toml is outside a scoped scan's folder, so its fingerprint does not see an edit: the signature must.
    tool = copied_type_casts.plan(root / "src", root)[0]
    before = tool.signature()
    write(root, "srcly.toml", '[classes]\ngenerated = ["src/view.ts"]\n')
    os.utime(root / "srcly.toml", ns=(2, 2))
    assert tool.signature() != before


def test_unchecked_javascript_can_reach_a_function_exported_by_name_or_a_class_method(tmp_path: Path):
    """#674: under `allowJs` without `checkJs`, JavaScript can pass null to anything the module exports."""
    root = project(tmp_path, '{ "compilerOptions": { "strict": true, "allowJs": true, "lib": ["es2022"] }, "include": ["src"] }\n')
    write(
        root,
        "src/read.ts",
        'function read(name: string) { return name ?? "default"; }\n'
        "export { read };\n"
        'export class Reader { get(name: string) { return name ?? "default"; } }\n'
        'function local(name: string) { return name ?? "default"; }\n'
        'export const used = local("x");\n',
    )
    write(root, "src/caller.js", 'import { read } from "./read";\nread(null);\n')
    found = sorted(line for (path, line), _ in findings_of(root)[1].items() if path == "src/read.ts")
    # Only the function nothing outside the file can call keeps its finding.
    assert found == [4]


def test_a_change_to_a_declaration_under_node_modules_misses_the_cache(tmp_path: Path):
    """#495: `prisma generate` rewrites a declaration under node_modules with no source edit."""
    from app.services import cache
    from app.services.findings.runner import FindingsCache, collect

    root = project(tmp_path / "app")  # the cache folder sits outside it, so writing the cache moves no fingerprint
    write(root, "node_modules/gen/package.json", '{"name": "gen", "types": "index.d.ts"}')
    write(root, "node_modules/gen/index.d.ts", "export type Row = { name: string };\n")
    write(root, "src/a.ts", 'import type { Row } from "gen";\nexport function label(r: Row) {\n  return r.name ?? "none";\n}\n')
    store = FindingsCache(tmp_path / "cache")

    def rules():
        tools = copied_type_casts.plan(root, root)
        return [f.rule for f in collect(root, fingerprint=cache.fingerprint(root), tools=tools, cache=store).findings]

    assert rules() == [copied_type_casts.NULLISH]
    write(root, "node_modules/gen/index.d.ts", "export type Row = { name?: string };\n")
    os.utime(root / "node_modules/gen/index.d.ts", ns=(1, 10**9))
    assert rules() == []
