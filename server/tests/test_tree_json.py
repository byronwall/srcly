"""The scan writes its tree as text (``tree_json``). Pydantic is the oracle: the text must be what the models write."""

import json
from pathlib import Path

import pytest

from app.models import Metrics, Node
from app.services import analysis, tree_json
from tree_helpers import serialize_tree

APP = """\
import { useState } from "react";
export function App({ a, b }: Props) {
  const [n, setN] = useState(0);
  const run = () => { if (a && b) { return n; } };
  return <div onClick={() => setN(n + 1)}>{n ? <b>100%</b> : null}</div>;
}
const o = { "50% \\"off\\"": () => 1, 'é\\u2028': () => 2 }; const p = { x: () => 1 }; const q = { x: () => 1 };
"""


def test_scan_json_is_what_pydantic_writes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(analysis, "MAX_ANALYSIS_WORKERS", 2)
    files = {
        "src/App.tsx": APP,
        "src/100% \"é\".ts": "export const f = (x: any) => x ? 1 : 2;\n",
        "src/deep/a.py": "import os\n\ndef f(x):\n    # TODO: 5%\n    def g(): return x and 1\n    return [g for _ in x if x]\n\nclass C:\n    def m(self): pass\n",
        "src/deep/none.py": "x = 1\n",
        "main.go": "package main\n\nfunc main() {\n\tif 1 > 0 {\n\t\tprintln(1)\n\t}\n}\n",
        "docs/a.md": "# A 100%\n\n> quote\n\n## B\n\n```py\nx = 1\n```\n",
        "docs/style.scss": ".a { .b { color: red; } }\n",
        "docs/broken.ipynb": "{ not json",
        "empty.ts": "",
        "conf.yaml": "a: 1\n",
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    data = analysis.scan_codebase_json(tmp_path, verbose=False)

    tree = Node.model_validate_json(data)
    assert data == serialize_tree(tree)
    assert tree.metrics.file_count == len(files)
    assert tree.metrics.analysis_failed_count == 1  # the notebook


@pytest.mark.parametrize("value", [None, 0, 3, 0.1, 1e-7, 1e16, 1e22, 2.5e-5, 123456789.125, float("inf"), float("nan")])
def test_float_fields_are_written_as_pydantic_writes_them(value: float | None) -> None:
    text = tree_json.write_metrics({"loc": 1, "complexity": value, "last_modified": value or 0})
    model = Metrics(loc=1, complexity=value, last_modified=value or 0)
    assert text == model.model_dump_json(by_alias=True)
    assert json.loads(text)["loc"] == 1
