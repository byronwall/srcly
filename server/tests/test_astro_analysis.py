from app.services.analysis import scan_codebase
from app.services.markers import collect_markers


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
    assert collect_markers(str(path))["complexity"] == [
        {"line": 4, "end_line": 4, "note": "?:"},
        {"line": 11, "end_line": 11, "note": "&&"},
    ]


def test_astro_template_only_and_embedded_script(tmp_path) -> None:
    path = tmp_path / "Panel.ASTRO"
    path.write_text("""<!-- const ignored = () => a && b -->
<Panel data-values={values.map(v => v ?? "missing")} />
<style>.panel { color: red }</style>
<script type="application/ld+json">{"example": "v => v || fallback"}</script>
<script>
  const handle = (value: any) => value || "default";
</script>
""")
    markers = collect_markers(str(path))
    assert markers["complexity"] == [
        {"line": 2, "end_line": 2, "note": "??"},
        {"line": 6, "end_line": 6, "note": "||"},
    ]
    assert markers["ts_any_usage_count"] == [{"line": 6, "end_line": 6, "note": "any"}]
