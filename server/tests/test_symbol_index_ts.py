from pathlib import Path

from app.services.symbols.index import build_symbol_index


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def refs(index):
    return {(r.source, r.kind, r.target, r.resolution) for r in index.references}


def test_members_nested_functions_and_module_code_are_symbols(tmp_path: Path):
    write(
        tmp_path,
        "src/store.ts",
        "\n".join(
            [
                "export class Store {",
                "  private count = 0;",
                "  bump(n: number) { this.count += n; this.save(); }",
                "  save() { return this.count; }",
                "}",
                "export function outer() {",
                "  const inner = () => 1;",
                "  function named() { return inner(); }",
                "  return named();",
                "}",
                "export const api = { get() { return outer(); } };",
                "outer();",
                "export let Current: string;",
            ]
        ),
    )
    idx = build_symbol_index(tmp_path, use_cache=False)
    s = idx.symbols
    assert s["src/store.ts#Store.bump"].kind == "method" and s["src/store.ts#Store.bump"].container == "src/store.ts#Store"
    assert s["src/store.ts#Store.count"].kind == "field"
    assert s["src/store.ts#outer.inner"].kind == "function" and s["src/store.ts#outer.inner"].container == "src/store.ts#outer"
    assert s["src/store.ts#outer.named"].container == "src/store.ts#outer"
    assert s["src/store.ts#api.get"].kind == "method" and s["src/store.ts#api.get"].container == "src/store.ts#api"
    assert s["src/store.ts#Current"].kind == "variable"
    assert s["src/store.ts"].kind == "module"
    r = refs(idx)
    assert ("src/store.ts#Store.bump", "write", "src/store.ts#Store.count", "exact") in r
    assert ("src/store.ts#Store.bump", "call", "src/store.ts#Store.save", "exact") in r
    assert ("src/store.ts#Store.save", "read", "src/store.ts#Store.count", "exact") in r
    assert ("src/store.ts#outer.named", "call", "src/store.ts#outer.inner", "exact") in r
    assert ("src/store.ts#outer", "call", "src/store.ts#outer.named", "exact") in r
    assert ("src/store.ts#api.get", "call", "src/store.ts#outer", "exact") in r
    assert ("src/store.ts", "call", "src/store.ts#outer", "exact") in r
    # A call is one reference, not a call plus a read of the callee.
    assert not any(k == "read" and t == "src/store.ts#outer" for _s, k, t, _r in r)


def test_cross_file_references_through_imports_barrels_and_namespaces(tmp_path: Path):
    write(tmp_path, "src/base.ts", "export class Base { row() { return 1; } }\nexport function helper() {}\nexport interface Opts { id: string }\n")
    write(tmp_path, "src/index.ts", 'export * from "./base";\n')
    write(tmp_path, "src/util.ts", "export function log() {}\nexport const LIMIT = 3;\n")
    write(
        tmp_path,
        "src/app.tsx",
        "\n".join(
            [
                'import { Base, helper, type Opts } from "./index";',
                'import * as util from "./util";',
                "export class Store extends Base implements Opts {",
                "  id = '';",
                "  run() { super.row(); helper(); util.log(); return util.LIMIT; }",
                "}",
                "export const store = new Store();",
                "export function Widget(s: Store) { s.run(); store.run(); return <Panel />; }",
                "export type Id = Opts['id'];",
                "function Panel() { return null; }",
            ]
        ),
    )
    idx = build_symbol_index(tmp_path, use_cache=False)
    r = refs(idx)
    assert ("src/app.tsx#Store", "extends", "src/base.ts#Base", "exact") in r
    assert ("src/app.tsx#Store", "implements", "src/base.ts#Opts", "exact") in r
    assert ("src/app.tsx#Store.run", "call", "src/base.ts#Base.row", "exact") in r  # super → the base
    assert ("src/app.tsx#Store.run", "call", "src/base.ts#helper", "exact") in r
    assert ("src/app.tsx#Store.run", "call", "src/util.ts#log", "exact") in r
    assert ("src/app.tsx#Store.run", "read", "src/util.ts#LIMIT", "exact") in r
    assert ("src/app.tsx#store", "instantiate", "src/app.tsx#Store", "exact") in r
    assert ("src/app.tsx#Widget", "call", "src/app.tsx#Store.run", "typed") in r  # `s: Store`
    assert ("src/app.tsx#Widget", "call", "src/app.tsx#Panel", "exact") in r  # JSX
    assert ("src/app.tsx#Id", "type", "src/base.ts#Opts", "exact") in r
    assert idx.symbols["src/app.tsx#store"].typed_as == "src/app.tsx#Store"


def test_untyped_receivers_resolve_by_unique_member_name_only(tmp_path: Path):
    write(tmp_path, "a.ts", "export class A { only() {} shared() {} }\n")
    write(tmp_path, "b.ts", "export class B { shared() {} }\n")
    write(tmp_path, "use.ts", "export function f(x) { x.only(); x.shared(); x.nothing(); }\n")
    idx = build_symbol_index(tmp_path, use_cache=False)
    r = refs(idx)
    assert ("use.ts#f", "call", "a.ts#A.only", "name") in r
    assert not any(t.endswith("shared") for _s, _k, t, _r in r)  # ambiguous: dropped
    assert idx.unresolved_members == 1  # `shared` exists and could not be pinned; `nothing` is nobody's member


def test_a_member_is_never_guessed_when_its_receiver_is_known(tmp_path: Path):
    # 1228: `A` has no `isActive` the index can see, so B's must not get the call.
    write(tmp_path, "b.ts", "export const B = { isActive() { return true; } };\n")
    write(tmp_path, "a.ts", (
        'import { Base } from "lib";\ninterface Q { isActive(): boolean }\ndeclare function make(): Q;\n'
        "export const A: Q = make();\nexport class K extends Base {}\n"
        "export function f() { return A.isActive(); }\nexport function g() { return K.isActive(); }\n"
        "export function h(k: K) { return k.isActive(); }\n"
    ))
    idx = build_symbol_index(tmp_path, use_cache=False)
    r = refs(idx)
    assert not any(t == "b.ts#B.isActive" for _s, _k, t, _r in r)
    assert ("a.ts#f", "read", "a.ts#A", "exact") in r
    assert ("a.ts#g", "read", "a.ts#K", "exact") in r
    assert idx.unresolved_members == 1  # `k.isActive()`: K's base is outside the index


def test_an_instance_of_a_class_held_in_a_variable_still_resolves_by_name(tmp_path: Path):
    write(tmp_path, "a.ts", "class A { only() {} }\nexport const Alias = A;\n")
    write(tmp_path, "use.ts", 'import { Alias } from "./a";\nexport function f() { const x = new Alias(); x.only(); }\n')
    assert ("use.ts#f", "call", "a.ts#A.only", "name") in refs(build_symbol_index(tmp_path, use_cache=False))


def test_name_resolution_never_claims_builtin_members_or_property_reads(tmp_path: Path):
    write(tmp_path, "a.ts", "export class Index { has(k: string) { return true; } location = 1; }\n")
    write(tmp_path, "use.ts", "export function f(set: Set<string>, x) { set.has('a'); return x.location; }\n")
    idx = build_symbol_index(tmp_path, use_cache=False)
    assert not any(t.startswith("a.ts#Index.") for _s, _k, t, _r in refs(idx))


def test_locals_shadow_and_declarations_are_not_references(tmp_path: Path):
    write(tmp_path, "x.ts", "export const value = 1;\nexport function f(value: number) { return value + 1; }\nexport function g() { const value = 2; return value; }\nexport function h() { return value; }\n")
    idx = build_symbol_index(tmp_path, use_cache=False)
    r = refs(idx)
    assert ("x.ts#h", "read", "x.ts#value", "exact") in r
    assert not any(s in ("x.ts#f", "x.ts#g") for s, _k, _t, _r in r)


def test_neighbourhood_merges_edges_and_counts_hops(tmp_path: Path):
    write(tmp_path, "m.ts", "export function a() { b(); b(); }\nexport function b() { c(); }\nexport function c() {}\nexport function d() { a(); }\n")
    idx = build_symbol_index(tmp_path, use_cache=False)
    g = idx.neighbourhood("m.ts#b", hops=1)
    assert g is not None
    assert {n.id for n in g.nodes} == {"m.ts#a", "m.ts#b", "m.ts#c"}
    ab = next(e for e in g.edges if e.source == "m.ts#a")
    assert ab.count == 2 and ab.lines == [1] and ab.kind == "call" and ab.resolution == "exact"
    focus = next(n for n in g.nodes if n.id == "m.ts#b")
    assert focus.hop == 0 and focus.in_count == 1 and focus.out_count == 1
    two = idx.neighbourhood("m.ts#b", hops=2)
    assert {n.id for n in two.nodes} == {"m.ts#a", "m.ts#b", "m.ts#c", "m.ts#d"}
    assert idx.neighbourhood("m.ts#missing") is None
    out_only = idx.neighbourhood("m.ts#b", hops=2, direction="out")
    assert {n.id for n in out_only.nodes} == {"m.ts#b", "m.ts#c"}


def test_search_ranks_exact_then_prefix_then_contains(tmp_path: Path):
    write(tmp_path, "s.ts", "export class Store { bump() {} }\nexport function storeAll() {}\nexport function restore() {}\n")
    idx = build_symbol_index(tmp_path, use_cache=False)
    hits = [h.id for h in idx.search("store")]
    assert hits[0] == "s.ts#Store" and hits[1] == "s.ts#storeAll" and "s.ts#restore" in hits
    assert [h.id for h in idx.search("bump")] == ["s.ts#Store.bump"]
    assert idx.search("") == []


def test_index_is_cached_by_mtime(tmp_path: Path):
    write(tmp_path, "c.ts", "export function a() {}\n")
    first = build_symbol_index(tmp_path)
    assert build_symbol_index(tmp_path) is first
    write(tmp_path, "c.ts", "export function a() {}\nexport function b() { a(); }\n")
    import os

    os.utime(tmp_path / "c.ts", (0, 10**9))
    assert build_symbol_index(tmp_path) is not first


def test_neighbourhood_draws_members_with_the_focus_and_opens_hops(tmp_path: Path):
    write(tmp_path, "s.ts", "export class Store { bump() { this.save(); } save() {} }\nexport function caller() { new Store().bump(); }\nexport function outer() { caller(); }\nexport function far() { outer(); }\n")
    idx = build_symbol_index(tmp_path, use_cache=False)
    g = idx.neighbourhood("s.ts#Store", hops=1)
    ids = {n.id: n for n in g.nodes}
    assert ids["s.ts#Store.bump"].hop == 0 and ids["s.ts#Store.save"].hop == 0  # members drawn with the class
    assert ids["s.ts#caller"].hop == 1 and "s.ts#outer" not in ids
    without = idx.neighbourhood("s.ts#Store", hops=1, members=False)
    assert {n.id for n in without.nodes} == {"s.ts#Store", "s.ts#caller"}
    opened = idx.neighbourhood("s.ts#Store", hops=1, more=["s.ts#caller"])
    assert "s.ts#outer" in {n.id for n in opened.nodes} and "s.ts#far" not in {n.id for n in opened.nodes}
    module = idx.neighbourhood("s.ts", hops=1)
    assert {n.id for n in module.nodes if n.hop == 0} == {"s.ts", "s.ts#Store", "s.ts#caller", "s.ts#outer", "s.ts#far"}


def test_path_finds_the_shortest_chain_forward_then_backward(tmp_path: Path):
    write(tmp_path, "p.ts", "export function a() { b(); c(); }\nexport function b() { d(); }\nexport function c() { d(); d(); }\nexport function d() { e(); }\nexport function e() {}\nexport function lone() {}\n")
    idx = build_symbol_index(tmp_path, use_cache=False)
    p = idx.path("p.ts#a", "p.ts#e")
    assert p.found and p.direction == "forward" and p.steps == 3
    assert [n.id for n in p.nodes] == ["p.ts#a", "p.ts#b", "p.ts#d", "p.ts#e"]
    assert [n.hop for n in p.nodes] == [0, 1, 2, 3]
    assert [(e.source, e.target, e.kind) for e in p.edges] == [("p.ts#a", "p.ts#b", "call"), ("p.ts#b", "p.ts#d", "call"), ("p.ts#d", "p.ts#e", "call")]
    back = idx.path("p.ts#e", "p.ts#a")
    assert back.found and back.direction == "backward" and [n.id for n in back.nodes] == ["p.ts#e", "p.ts#d", "p.ts#b", "p.ts#a"]
    assert back.edges[0].source == "p.ts#d" and back.edges[0].target == "p.ts#e"
    none = idx.path("p.ts#a", "p.ts#lone")
    assert not none.found and none.direction is None and [n.id for n in none.nodes] == ["p.ts#a", "p.ts#lone"] and none.edges == []
    assert idx.path("p.ts#a", "p.ts#a").steps == 0
    assert idx.path("p.ts#a", "p.ts#nope") is None
    assert not idx.path("p.ts#a", "p.ts#e", kinds=["read"]).found


def test_refs_flags_and_stats(tmp_path: Path):
    write(tmp_path, "s.ts", "export function used() {}\nexport function big() {\n  return 1;\n}\nfunction small() {}\nexport function tested() {}\nexport function hub() {}\nfunction a() { used(); hub(); }\nfunction b() { hub(); a(); }\n")
    write(tmp_path, "s.test.ts", 'import { tested, hub } from "./s";\ntested(); hub();\n')
    idx = build_symbol_index(tmp_path, use_cache=False)
    by = {n.id: n for n in idx.neighbourhood("s.ts", hops=1).nodes}
    assert by["s.ts#big"].refs == "none" and by["s.ts#small"].refs == "none"
    assert by["s.ts#tested"].refs == "tests"
    assert by["s.ts#used"].refs is None and by["s.ts"].refs is None
    assert by["s.ts#b"].refs == "none"
    stats = idx.stats(limit=2)
    assert [h.id for h in stats.unreferenced] == ["s.ts#b", "s.ts#small"]  # private first, then by size, then id
    assert stats.unreferenced_count == 3 and stats.unreferenced_private == 2
    assert [h.id for h in stats.test_only] == ["s.ts#tested"] and stats.test_only_count == 1
    assert stats.hubs[0].id == "s.ts#hub" and stats.hubs[0].in_count == 3
    assert "s.ts#big" not in {h.id for h in stats.hubs}
    assert stats.unreferenced[0].lines == 1 and stats.unreferenced[0].exported is False


def test_inline_type_import_names_the_export(tmp_path: Path):
    write(tmp_path, "src/types.ts", "export type Row = { id: string };\nexport const LIMIT = 3;\n")
    write(tmp_path, "src/index.ts", 'export * from "./types";\n')
    write(tmp_path, "src/private.ts", "export default function Secret() {}\ntype Secret = number;\nfunction Hidden() {}\n")
    write(
        tmp_path,
        "src/worker.ts",
        "\n".join(
            [
                'const tables: Record<string, import("./types").Row[]> = {};',
                'export function first(r: import("./index").Row): typeof import("./types").LIMIT { return 3; }',
                'export const later = import("./types").then((m) => m.LIMIT);',
                'export const cast = {} as import("./types").Row;',
                'export const checked = { id: "a" } satisfies import("./types").Row;',
                'export const hidden: import("./private").Secret = 1;',
                'export function pick<T>() { return pick<import("./types").Row>(); }',
                'export type Keys = keyof import("./types").Row;',
            ]
        ),
    )
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    assert ("src/worker.ts#tables", "type", "src/types.ts#Row", "exact") in r
    assert ("src/worker.ts#first", "type", "src/types.ts#Row", "exact") in r  # through the barrel
    assert ("src/worker.ts#first", "type", "src/types.ts#LIMIT", "exact") in r  # `typeof` names the value
    assert ("src/worker.ts#cast", "type", "src/types.ts#Row", "exact") in r  # `x as T`, `x satisfies T`
    assert ("src/worker.ts#checked", "type", "src/types.ts#Row", "exact") in r
    assert ("src/worker.ts#pick", "type", "src/types.ts#Row", "exact") in r  # a call's type argument
    # tree-sitter cannot parse `keyof import(…)` as an alias, so the module is the source; the caller still shows.
    assert ("src/worker.ts", "type", "src/types.ts#Row", "exact") in r
    assert not any(s == "src/worker.ts#hidden" and t.startswith("src/private.ts#") for s, _k, t, _r in r)  # not a public name
    # A dynamic import in code is a promise, not a reference to the module's exports.
    assert not any(s == "src/worker.ts#later" and t.startswith("src/types.ts#") for s, _k, t, _r in r)


def test_import_then_reexport_follows_to_the_definer(tmp_path: Path):
    write(tmp_path, "src/types.ts", "export interface Saved { id: string }\nexport default function make() {}\n")
    write(tmp_path, "src/Widget.tsx", 'import { type Saved } from "./types";\nimport make from "./types";\nexport type { Saved };\nexport { make as build };\n')
    write(tmp_path, "src/App.tsx", 'import { type Saved, build } from "./Widget";\nexport function App(s: Saved) { return build(); }\n')
    # A destructured local of the re-exported name is the module's own value: it wins over the import.
    write(tmp_path, "src/Both.ts", 'import { type Saved } from "./types";\nconst { Saved } = { Saved: 1 };\nexport { Saved };\n')
    write(tmp_path, "src/use.ts", 'import { Saved } from "./Both";\nexport const v = Saved;\n')
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    assert ("src/use.ts#v", "read", "src/Both.ts#Saved", "exact") in r
    assert ("src/App.tsx#App", "type", "src/types.ts#Saved", "exact") in r
    assert ("src/App.tsx#App", "call", "src/types.ts#make", "exact") in r


def test_type_and_value_of_one_name_are_two_symbols(tmp_path: Path):
    write(
        tmp_path,
        "src/collector.ts",
        "\n".join(
            [
                "export const Collector = class { run() {} };",
                "export type Collector = InstanceType<typeof Collector>;",
                "export interface Store { n: number }",
                "export class Store {}",
                "export function use(c: Collector) { const x = new Collector(); x.run(); return c; }",
                "export function adapt<Collector>(Collector: number, input: Collector): Collector { return input; }",
                "export function outer<Store>() { function inner() { type Store = number; let hit: Store = 2; } }",
                "export function annotated(c: Collector) { c.run(); }",
                "class Other { run() {} }",
                "export const Alias = class { run() {} };",
                "export type Alias = Other;",
                "export function aliased(a: Alias) { a.run(); }",
                "export default function Pub() {}",
                "type Pub = number;",
            ]
        ),
    )
    write(
        tmp_path,
        "src/app.ts",
        'import { Collector } from "./collector";\nimport * as col from "./collector";\nexport const c: Collector = new Collector();\nexport let d: col.Collector;\n'
        "export class Sub extends col.Collector {}\n",
    )
    idx = build_symbol_index(tmp_path, use_cache=False)
    s = idx.symbols
    value, typ = s["src/collector.ts#Collector"], s["src/collector.ts#Collector@type"]
    assert (value.kind, value.line, typ.kind, typ.line, typ.name) == ("variable", 1, "type", 2, "Collector")
    assert s["src/collector.ts#Pub"].exported and not s["src/collector.ts#Pub@type"].exported
    assert "src/collector.ts#Store@type" not in s  # an interface merges into its class
    r = refs(idx)
    assert ("src/collector.ts#use", "type", "src/collector.ts#Collector@type", "exact") in r
    assert ("src/collector.ts#use", "instantiate", "src/collector.ts#Collector", "exact") in r
    assert ("src/app.ts#c", "type", "src/collector.ts#Collector@type", "exact") in r
    assert ("src/app.ts#c", "instantiate", "src/collector.ts#Collector", "exact") in r
    assert ("src/app.ts#d", "type", "src/collector.ts#Collector@type", "exact") in r
    assert ("src/collector.ts#use", "call", "src/collector.ts#Collector.run", "typed") in r  # `new` names the constructor
    assert ("src/collector.ts#annotated", "call", "src/collector.ts#Collector.run", "typed") in r  # `x: A` of an instance type
    assert ("src/collector.ts#aliased", "call", "src/collector.ts#Other.run", "typed") in r  # the alias's class, not the value's
    assert ("src/collector.ts#outer.inner", "type", "src/collector.ts#outer.inner.Store", "exact") in r  # nearest binding wins
    assert ("src/app.ts#Sub", "extends", "src/collector.ts#Collector", "exact") in r  # a class base is a value
    assert not any(t == "src/collector.ts#Collector" and k == "type" for _s, k, t, _r in r)
    # `<Collector>` declares a generic parameter: neither it nor its uses name the module's type.
    assert not any(s == "src/collector.ts#adapt" and t.startswith("src/collector.ts#Collector") for s, _k, t, _r in r)


def test_saved_index_answers_a_new_process_until_an_input_changes(tmp_path: Path, monkeypatch):
    """The index saved with the scan equals a fresh build, and an edited import or a config outside the root drops it."""
    from app.services.symbols import index as index_mod
    from app.services.symbols import typescript

    root = tmp_path / "app"
    write(tmp_path, "base.json", '{"compilerOptions": {"paths": {"@/*": ["./app/src/*"]}}}')
    write(root, "tsconfig.json", '{"extends": "../base.json"}')
    write(root, "src/b.ts", "export function b() { return 1; }\nexport function c() { return 2; }\n")
    write(root, "src/a.ts", 'import { b } from "@/b";\nexport function a() { return b(); }\n')
    write(root, "lib/b.ts", "export function b() { return 3; }\n")
    real = typescript.extract_ts
    parsed = []
    monkeypatch.setattr(typescript, "extract_ts", lambda *a: parsed.append(1) or real(*a))

    def build():
        index_mod._cache.clear()  # a new process
        before = len(parsed)
        idx = build_symbol_index(root)
        return idx, len(parsed) > before

    first, rebuilt = build()
    assert rebuilt and ("src/a.ts#a", "call", "src/b.ts#b", "exact") in refs(first)
    stored, rebuilt = build()
    fresh = build_symbol_index(root, use_cache=False)
    assert not rebuilt and stored.symbols == fresh.symbols and refs(stored) == refs(fresh)

    write(root, "src/a.ts", 'import { c } from "@/b";\nexport function a() { return c(); }\n')
    idx, rebuilt = build()
    assert rebuilt and ("src/a.ts#a", "call", "src/b.ts#c", "exact") in refs(idx)

    # The alias lives in a config outside the root, which the scan fingerprint never reads.
    write(tmp_path, "base.json", '{"compilerOptions": {"paths": {"@/*": ["./app/lib/*"]}}}')
    write(root, "src/a.ts", 'import { b } from "@/b";\nexport function a() { return b(); }\n')
    build()
    write(tmp_path, "base.json", '{"compilerOptions": {"paths": {"@/*": ["./app/src/*"]}}}')
    idx, rebuilt = build()
    assert rebuilt and ("src/a.ts#a", "call", "src/b.ts#b", "exact") in refs(idx)

    # A config named by package (`"extends": "@cfg/base"`), which the checker reads from node_modules.
    write(root, "node_modules/@cfg/base.json", '{"compilerOptions": {"strict": true}}')
    write(root, "tsconfig.json", '{"extends": "@cfg/base.json"}')
    build()
    assert not build()[1]
    write(root, "node_modules/@cfg/base.json", '{"compilerOptions": {"strict": false}}')
    assert build()[1]


def test_an_edit_to_an_extended_tsconfig_rebuilds_the_index(tmp_path: Path):
    """#862: `tsconfig.json` extends `base.config.json`, which holds the alias; only the base changes."""
    import os

    write(tmp_path, "base.config.json", '{"compilerOptions": {"baseUrl": ".", "paths": {"@lib": ["src/a.ts"]}}}')
    write(tmp_path, "tsconfig.json", '{"extends": "./base.config.json"}')
    write(tmp_path, "src/a.ts", "export function tick() {}\n")
    write(tmp_path, "src/b.ts", "export function tick() {}\n")
    write(tmp_path, "src/main.ts", 'import { tick } from "@lib";\nexport function run() { tick(); }\n')
    first = build_symbol_index(tmp_path)
    assert any(r.target == "src/a.ts#tick" for r in first.references)
    write(tmp_path, "base.config.json", '{"compilerOptions": {"baseUrl": ".", "paths": {"@lib": ["src/b.ts"]}}}')
    os.utime(tmp_path / "base.config.json", ns=(0, 10**9))
    again = build_symbol_index(tmp_path)
    assert again is not first
    assert any(r.target == "src/b.ts#tick" for r in again.references) and not any(r.target == "src/a.ts#tick" for r in again.references)


def test_uses_in_template_strings_typed_reads_and_forward_destructured_names_are_references(tmp_path: Path):
    """#1040: three shapes a sweep against the TypeScript checker found missing."""
    write(
        tmp_path,
        "src/a.ts",
        "export const SITE = 'x';\n"
        "export function esc(v: string) { return v; }\n"
        "export function link(id: string) { return `${SITE}/d/${esc(id)}`; }\n"
        "interface Options { gap: number }\n"
        "export const DEFAULTS: Options = { gap: 1 };\n"
        "export function gap() { return DEFAULTS.gap; }\n"
        "export function open() { setKind('pdf'); }\n"
        "export const [kind, setKind] = createSignal('png');\n",
    )
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    assert {
        ("src/a.ts#link", "read", "src/a.ts#SITE", "exact"),
        ("src/a.ts#link", "call", "src/a.ts#esc", "exact"),
        ("src/a.ts#gap", "read", "src/a.ts#DEFAULTS", "exact"),
        ("src/a.ts#open", "call", "src/a.ts#setKind", "exact"),
    } <= r
