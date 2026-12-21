import pytest

from app.services.analysis import scan_codebase
from app.services.changelens.blobs import parse_text
from app.services.markers import collect_markers, collect_markers_for_text
from app.services.typescript.template_regions import REGION_SCANNERS, astro_regions, parse_regions
from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE, TreeSitterAnalyzer


def _lines(markers: list[dict]) -> list[tuple[int, str]]:
    return [(m["line"], m["note"]) for m in markers]


def _scopes(markers: list[dict]) -> list[tuple[int, str, str]]:
    return [(m["line"], m["note"], m["scope"]["name"]) for m in markers]


def _unmark(marked: str) -> tuple[bytes, list[bytes]]:
    """The source without its «» marks, and the code between each pair."""
    src, expected = b"", []
    for i, part in enumerate(marked.encode().split("«".encode())):
        if i == 0:
            src += part
            continue
        code, rest = part.split("»".encode())
        expected.append(code)
        src += code + rest
    return src, expected


def test_astro_scan_measures_the_component_body_and_its_callbacks(tmp_path) -> None:
    path = tmp_path / "index.astro"
    path.write_text("""---
import { getGroups } from "./data";
function label(name: string) {
  return name ? name : "empty";
}
const groups = await getGroups();
if (!groups.length) throw new Error("none");
---
{/* TODO: group by year */}
<section class={groups.length > 3 ? "wide" : "narrow"}>
  {groups.map((group) => <ul>
    {group.items.map((item) => <li>
      {item.visible && <span>{label(item.name)}</span>}
    </li>)}
  </ul>)}
</section>
""")

    tree = scan_codebase(tmp_path, verbose=False)
    file = next(node for node in tree.children if node.name == path.name)
    # Astro compiles frontmatter and template into one render function: the component, plus
    # label and the two map callbacks.
    assert file.metrics.function_count == 4
    assert file.metrics.ts_import_coupling_count == 1
    # The component's own branches: the frontmatter `if` and the class ternary.
    assert file.metrics.complexity == 3
    assert file.metrics.todo_count == 1
    assert file.metrics.component_loc is None
    # The component holds every other scope, so treemap areas never count a line twice.
    assert [child.name for child in file.children] == ["(component)"]
    assert [child.name for child in file.children[0].children][:2] == ["(imports)", "label"]
    markers = collect_markers(str(path))
    # A file at a git ref is parsed from a temporary path; its scopes keep the same names.
    from_ref = collect_markers_for_text(path.read_text(), ".astro")
    assert _scopes(from_ref["complexity"]) == _scopes(markers["complexity"])
    assert _scopes(markers["complexity"]) == [
        (4, "?:", "label"),
        (7, "if", "(component)"),
        (10, "?:", "(component)"),
        (13, "&&", "map(ƒ)"),
    ]
    assert _lines(markers["todo_count"]) == [(9, "TODO")]


def test_astro_template_only_and_embedded_script(tmp_path) -> None:
    path = tmp_path / "Panel.ASTRO"
    path.write_text("""<!-- const ignored = () => a && b -->
<Panel data-values={values.map(v => v ?? "missing")} />
<style define:vars={{ tone: accent ?? "red" }}>.panel { color: red }</style>
<script type="application/ld+json">{"example": "v => v || fallback"}</script>
<script>
  const handle = (value: any) => value || "default";
  // TODO: wire up
  if (document.body) handle(1);
</script>
""")
    markers = collect_markers(str(path))
    # The whole file is the component: a <script>'s module-level branch counts on it too.
    assert _scopes(markers["complexity"]) == [
        (2, "??", "map(ƒ)"),
        (3, "??", "(component)"),
        (6, "||", "handle"),
        (8, "if", "(component)"),
    ]
    assert _lines(markers["ts_any_usage_count"]) == [(6, "any")]
    assert _lines(markers["todo_count"]) == [(7, "TODO")]


def test_astro_inline_script_counts_on_the_component(tmp_path) -> None:
    script = "<p>Hi</p>\n<script>\n  if (el) {\n    for (const k of ks) {\n      if (k) go();\n    }\n  }\n</script>\n"
    files = []
    for name, text in [("plain", script), ("todo", "{/* TODO: copy */}\n" + script)]:
        (tmp_path / name).mkdir()
        (tmp_path / name / "Head.astro").write_text(text)
        files.append(scan_codebase(tmp_path / name, verbose=False).children[0])
    plain, todo = files
    # The stored nesting is the deepest block the overlay marks, on the one component scope.
    marks = collect_markers(str(tmp_path / "plain" / "Head.astro"))["max_nesting_depth"]
    assert [child.name for child in plain.children] == ["(component)"]
    assert plain.children[0].metrics.max_nesting_depth == max(m["amount"] for m in marks) == 3
    # A comment in the template adds no function.
    assert todo.metrics.function_count == plain.metrics.function_count == 1


def test_change_lens_names_astro_scopes() -> None:
    parsed = parse_text("""---
function label(name: string) {
  return name ? name : "empty";
}
---
<p>{label("x")}</p>
""", "src/pages/index.astro")
    assert parsed.reason is None
    # Every scope nests in the file's component, as a function nested in a .tsx component does.
    assert parsed.owner[3] == "(component).label"


# Each source holds exactly the code an Astro compiler would hand to TypeScript, marked by «».
# The scanner must find those regions and nothing else, whatever the text around them holds.
REGIONS = {
    "braces in strings": '<p>{«a ? "}" : \'{\'»}</p>',
    "template literal holes": "<p>{«`${a}}` + `{${b ? `}` : c}`»}</p>",
    "regex with a quote and brace": "<p>{«s.replace(/['}]/g, \"\")»}</p>",
    "comment with a brace": "<p>{«a /* x } */ + b»}</p>",
    "line comment with a brace": "<p>{«a // }\n + b»}</p>",
    "regex with a class": "<p>{«s.split(/[/}]/)»}</p>",
    "escaped quote": '<p>{«"a\\"}" + b»}</p>',
    "escaped backtick": "<p>{«`\\`}` + c»}</p>",
    "code after an html comment": "<!-- c -->{«x»}",
    "quoted value on a component": '<Card title="a {no} b" a={«1»} />',
    "valueless and stray attributes": '<input disabled a={«b»} "x" / c={«d»} />',
    "object literal attribute": '<p style={«{ color: "red", top: 0 }»} />',
    "nested template literal": "<p>{«`a ${`}`} b`»}</p>",
    "dollar and brace in template text": "<p>{«`$a` + `a{` + c»}</p>",
    "escaped backslash": '<p>{«"a\\\\" + b»}</p>',
    "plain and escaped regex": "<p>{«s.split(/a/) + s.split(/\\/}/)»}</p>",
    "frontmatter with tabs": "--- \t\n«const a = 1;\n»--- \t\n<p>{«a»}</p>",
    "frontmatter with dashes inside": "---\n«// ---\nconst t = `\n----\n`;\n»---\n<p>{«t»}</p>",
    "comment-only expressions": "{«// note\n»}{«//\n»}<p>{«/* TODO */»}</p>",
    "apostrophe in JSX text": "{«ok && <p>Don't {x}</p>»}",
    "html comment": "<!-- note: {not code} --><p>{«a»}</p>",
    "empty html comment": "<!----><p>{«a»}</p><!-- b -->",
    "url in JSX text": "{«ok && <a>https://x.dev/{y}</a>»}",
    "attribute forms": '<a x="{no}" y={«b»} {«...rest»} {«c»} z=plain>t</a>',
    "style body and define:vars": "<style define:vars={«{ c }»}>a { b: c }</style>",
    "script kinds": '<script type="application/ld+json">{"a": 1}</script><script type=module>«x()»</script>'
                    '<script type=application/ld+json>{"b": 2}</script><script type="module">«y()»</script>',
    "frontmatter": "---\n«const a = { b: 1 };\n»---\n<p>{«a.b»}</p>",
}


@pytest.mark.parametrize("name", REGIONS)
def test_scanner_finds_exactly_the_code_regions(name: str) -> None:
    src, expected = _unmark(REGIONS[name])
    regions = astro_regions(src)
    found = []
    for start, end, kind in regions:
        text = src[start:end]
        found.append(text[1:-1] if kind == "expression" else text)
    assert found == expected
    # Each region parses clean in place: programs as TS, expressions as one TSX expression.
    roots = parse_regions(src, regions, TYPESCRIPT_LANGUAGE, TSX_LANGUAGE)
    assert [root.has_error for root in roots] == [False] * len(regions)


@pytest.mark.parametrize("src", [
    b"<p>{a", b"<p>{`a", b"<p>{`${a", b"<p>{`$", b"<p>{'a", b"<p>{(/a", b"<p>{(/", b"<p>{a /",
    b"<p>{a /* x", b"<p>{a // x", b"<a ", b"<a b", b"<a b=", b'<a b="x', b"<a b=c", b"---\nx", b"<!-- x", b"<script>x",
])
def test_scanner_reads_a_file_cut_mid_edit(src: bytes) -> None:
    # A file saved mid-edit ends inside an expression, a string or a tag: the open region runs to the end.
    regions = astro_regions(src)
    assert all(0 <= start <= end <= len(src) for start, end, _ in regions)
    assert len(list(parse_regions(src, regions, TYPESCRIPT_LANGUAGE, TSX_LANGUAGE))) == len(regions)


def test_astro_component_scope_matches_a_ts_function(tmp_path) -> None:
    # The component is the file's function: its nesting matches the same body in a .ts function.
    body = "if (a) {\n  if (b) {\n    go();\n  }\n}\n"
    ts = tmp_path / "f.ts"
    ts.write_text(f"function f() {{\n{body}}}\n")
    expected = TreeSitterAnalyzer().analyze_file(str(ts)).function_list[0].max_nesting_depth

    astro = tmp_path / "C.astro"
    astro.write_text(f"---\n{body}---\n<ul>{{a && <li>{{b ? 1 : 2}}</li>}}</ul>\n")
    [component] = TreeSitterAnalyzer().analyze_file(str(astro)).function_list
    assert (component.name, component.origin_type, component.start_line) == ("(component)", "component", 1)
    assert component.max_nesting_depth == expected == 2


SVELTE = """<script lang="ts">
  let { items, open = false } = $props();
  const n = $derived(items.length ?? 0);
</script>
<div class="box {open ? 'on' : 'off'}" onclick={() => open = !open}>
{#if n > 2}
  {#each items.filter((i) => i.ok) as item, i (item.id)}<p>{item.name || i}</p>{/each}
{:else if n}
  <span>{@html items[0]}</span>
{:else}<p>none</p>{/if}
</div>
<style>.box { color: red; }</style>
"""

VUE = """<script setup lang="ts">
const props = defineProps<{ items: string[] }>();
const open = ref(false);
</script>
<template>
  <ul v-if="props.items.length > 0" :class="{ on: open }" @click="open = !open; save()">
    <li v-for="(item, i) in props.items" :key="i">{{ item || 'empty' }}</li>
  </ul>
  <p v-else-if="open">{{ /* TODO: empty state */ }}</p>
</template>
"""


@pytest.mark.parametrize(
    ("name", "source", "complexity"),
    [
        (
            "List.svelte",
            SVELTE,
            # Template blocks are decisions on the component, as the compiled render function's ifs and loops are.
            [(3, "??"), (5, "?:"), (6, "{#if}"), (7, "{#each}"), (7, "||"), (8, "{:else if}")],
        ),
        ("List.vue", VUE, [(6, "v-if"), (7, "v-for"), (7, "||"), (9, "v-else-if")]),
    ],
    ids=["svelte", "vue"],
)
def test_svelte_and_vue_count_template_blocks_on_the_component(tmp_path, name, source, complexity) -> None:
    path = tmp_path / name
    path.write_text(source)

    tree = scan_codebase(tmp_path, verbose=False)
    file = next(node for node in tree.children if node.name == name)
    assert [child.name for child in file.children] == ["(component)"]
    assert file.metrics.complexity == 1 + len(complexity)
    markers = collect_markers(str(path))
    assert _scopes(markers["complexity"]) == [(line, note, "(component)") for line, note in complexity]
    assert len(markers.get("todo_count", [])) == file.metrics.todo_count == (1 if name.endswith(".vue") else 0)


SFC_REGIONS = {
    "svelte scripts": (".svelte", '<script lang="ts">«let a = 1;»</script><script context="module">«export const b = 2;»</script>'
                       '<script type="application/ld+json">{"x": 1}</script>'),
    "svelte blocks": (".svelte", "{#if «a > 1»}x{:else if «b»}y{:else}z{/if}{#each «items.filter(f)» as item, i (item.id)}"
                      "{«item.name»}{/each}{#await «load()» then v}{«v»}{/await}{@html «raw»}{@«const t = a * 2»}"),
    "svelte attributes": (".svelte", "<div class=\"box {«open ? 'on' : 'off'»}\" onclick={«() => open = !open»} {«...rest»} {«hidden»}>"),
    "svelte snippets and comments": (".svelte", "{#snippet row(item)}<td>{«item»}</td>{/snippet}<!-- {not} -->{@render «row(x)»}"),
    "vue scripts": (".vue", '<script>«export default {}»</script><script setup lang="ts">«const a = 1»</script>'
                    '<script lang="coffee">x</script>'),
    "vue template": (".vue", "<template><ul v-if=\"«a > 0»\" :class=\"«{ on: a }»\" @click=\"«a++; save()»\">"
                     "<li v-for=\"(x, i) in «xs»\" :key=\"«i»\">{{« x || 'none' »}}</li></ul><p v-else>{not code}</p>"
                     "<C #default=\"{ row }\" v-slot:item=\"{ it }\" title=\"{{ plain }}\" /></template>"),
}


@pytest.mark.parametrize("name", SFC_REGIONS)
def test_svelte_and_vue_scanners_find_exactly_the_code_regions(name: str) -> None:
    suffix, marked = SFC_REGIONS[name]
    src, expected = _unmark(marked)
    found = []
    regions = REGION_SCANNERS[suffix](src)
    for start, end, kind in regions:
        text = src[start:end]
        found.append(text if kind == "body" else text[1:-1])
    assert found == expected
    roots = parse_regions(src, regions, TYPESCRIPT_LANGUAGE, TSX_LANGUAGE)
    assert [root.has_error for root in roots] == [False] * len(regions)
