import pytest

from app.services.analysis import scan_codebase
from app.services.markers import collect_markers, collect_markers_for_text
from app.services.typescript.template_regions import astro_regions


def _lines(markers: list[dict]) -> list[tuple[int, str]]:
    return [(m["line"], m["note"]) for m in markers]


def _scopes(markers: list[dict]) -> list[tuple[int, str, str]]:
    return [(m["line"], m["note"], m["scope"]["name"]) for m in markers]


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


# Each source holds exactly the code an Astro compiler would hand to TypeScript, marked by «».
# The scanner must find those regions and nothing else, whatever the text around them holds.
REGIONS = {
    "braces in strings": '<p>{«a ? "}" : \'{\'»}</p>',
    "template literal holes": "<p>{«`${a}}` + `{${b ? `}` : c}`»}</p>",
    "regex with a quote and brace": "<p>{«s.replace(/['}]/g, \"\")»}</p>",
    "comment with a brace": "<p>{«a /* } */ + b»}</p>",
    "apostrophe in JSX text": "{«ok && <p>Don't {x}</p>»}",
    "html comment": "<!-- {not code} --><p>{«a»}</p>",
    "url in JSX text": "{«ok && <a>https://x.dev/{y}</a>»}",
    "attribute forms": '<a x="{no}" y={«b»} {«...rest»} {«c»} z=plain>t</a>',
    "style body and define:vars": "<style define:vars={«{ c }»}>a { b: c }</style>",
    "script kinds": '<script type="application/ld+json">{"a": 1}</script><script type=module>«x()»</script>',
    "frontmatter": "---\n«const a = { b: 1 };\n»---\n<p>{«a.b»}</p>",
}


@pytest.mark.parametrize("name", REGIONS)
def test_scanner_finds_exactly_the_code_regions(name: str) -> None:
    marked = REGIONS[name].encode()
    src, expected = b"", []
    for i, part in enumerate(marked.split("«".encode())):
        if i == 0:
            src += part
            continue
        code, rest = part.split("»".encode())
        expected.append(code)
        src += code + rest
    found = []
    for start, end, kind in astro_regions(src):
        text = src[start:end]
        found.append(text[1:-1] if kind == "expression" else text)
    assert found == expected

