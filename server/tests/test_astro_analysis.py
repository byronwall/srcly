from app.services.analysis import scan_codebase
from app.services.markers import collect_markers


def _lines(markers: list[dict]) -> list[tuple[int, str]]:
    return [(m["line"], m["note"]) for m in markers]


def test_astro_scan_measures_frontmatter_and_nested_template_callbacks(tmp_path) -> None:
    path = tmp_path / "index.astro"
    path.write_text("""---
import { getGroups } from "./data";
function label(name: string) {
  return name ? name : "empty";
}
const groups = await getGroups();
---
<section>
  {groups.map((group) => <ul>
    {group.items.map((item) => <li>
      {item.visible && <span>{label(item.name)}</span>}
    </li>)}
  </ul>)}
</section>
""")

    tree = scan_codebase(tmp_path, verbose=False)
    file = next(node for node in tree.children if node.name == path.name)
    assert file.metrics.function_count == 3
    assert file.metrics.ts_import_coupling_count == 1
    assert file.metrics.complexity == 2
    assert file.metrics.component_loc is None
    assert _lines(collect_markers(str(path))["complexity"]) == [
        (4, "?:"),
        (11, "&&"),
    ]


def test_astro_template_only_and_embedded_script(tmp_path) -> None:
    path = tmp_path / "Panel.ASTRO"
    path.write_text("""<!-- const ignored = () => a && b -->
<Panel data-values={values.map(v => v ?? "missing")} />
<style define:vars={{ tone: accent ?? "red" }}>.panel { color: red }</style>
<script type="application/ld+json">{"example": "v => v || fallback"}</script>
<script>
  const handle = (value: any) => value || "default";
</script>
""")
    markers = collect_markers(str(path))
    assert _lines(markers["complexity"]) == [
        (2, "??"),
        (3, "??"),
        (6, "||"),
    ]
    assert _lines(markers["ts_any_usage_count"]) == [(6, "any")]
