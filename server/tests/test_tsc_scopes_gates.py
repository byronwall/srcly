"""tsc's coverage (``typescript.tsc_scopes``) read through the project's own TypeScript, then by ``ToolRun.coverage``.

Expected states come from what tsc does, not from srcly: with ``strict`` off, strictNullChecks is off, so tsc never
reports TS2564; ``noImplicitReturns`` unset means no TS7030; ``allowUnreachableCode`` unset gives only an editor hint,
no TS7027; ``noUnusedLocals`` alone reports unused locals but not unused parameters (TS6133 partial); a
``// @ts-nocheck`` file, a ``.js`` file without ``checkJs`` (and no ``// @ts-check``) and a ``.d.ts`` file under
``skipLibCheck`` get only what the parser reports. ``verbatimModuleSyntax`` turns on isolatedModules' codes.
"""

import json
from pathlib import Path

import pytest

from app.services.dataflow.availability import locate_node
from app.services.findings import typescript
from app.services.findings.model import ToolRun


def _tsc() -> Path:
    lib = typescript._shipped_typescript()
    if locate_node() is None or lib is None:
        pytest.skip("needs Node and srcly's bundled TypeScript")
    return lib.parent.parent / "bin" / "tsc"


def _scopes(root: Path, options: dict, files: dict[str, str | bytes]):
    (root / "tsconfig.json").write_text(json.dumps({"compilerOptions": options}), encoding="utf-8")
    listed = []
    for name, text in files.items():
        (root / name).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        listed.append(str(root / name))
    scopes = typescript.tsc_scopes(root / "tsconfig.json", _tsc(), "tsconfig.json", listed)
    assert scopes is not None
    run = ToolRun(id="tsc:tsconfig.json", tool="tsc", label="tsc (tsconfig.json)", source="project", root=str(root),
                  extensions=[".ts", ".js"], files=listed, scopes=scopes)
    return lambda name, rule: run.coverage(run.scope_index(str(root / name)), rule)


def test_tsc_coverage_follows_the_resolved_options_and_each_files_check_mode(tmp_path: Path):
    root = tmp_path.resolve()
    at = _scopes(root, {"strict": False, "noUnusedLocals": True, "skipLibCheck": True}, {
        "a.ts": "export const a = 1;\n",
        "lib.d.ts": "export declare const d: number;\n",
        "c.js": "module.exports = 1;\n",
        "e.js": "// @ts-check\nmodule.exports = 1;\n",
        "n.ts": "#!/usr/bin/env node\n\n/* a header\n   over two lines */\n// a note\n// @ts-nocheck\nexport const n = 1;\n",
        "late.ts": "export const x = 1;\n// @ts-nocheck\n",
        "one.ts": "/* one line */ \n//   @ts-nocheck\nexport const o = 1;\n",
        "first.ts": "// @ts-nocheck\nexport const f = 1;\n",
        "tight.ts": "//@ts-nocheck\nexport const t = 1;\n",
        "bom.ts": "\ufeff// @ts-nocheck\nexport const b = 1;\n",
        "empty.ts": "/**/\n// @ts-nocheck\nexport const e = 1;\n",
        "doc.ts": "/**\n * Generated.\n */\n// @ts-nocheck\nexport const d = 1;\n",
        # A Latin-1 byte in a leading comment is no reason to fail the run.
        "latin.js": b"// caf\xe9\nmodule.exports = 1;\n",
    })
    # A plain .ts file: every code tsc runs, the gated ones by their option.
    assert at("a.ts", "TS2322") == ("measured", "")
    state, why = at("a.ts", "TS6133")
    assert state == "partial" and "noUnusedLocals" in why and "parameters" in why
    state, why = at("a.ts", "TS2564")
    assert state == "off" and "strictNullChecks is off" in why
    state, why = at("a.ts", "TS7030")
    assert state == "off" and "noImplicitReturns is off" in why
    state, why = at("a.ts", "TS7027")
    assert state == "off" and "allowUnreachableCode is not false" in why
    assert at("a.ts", "TS6138")[0] == "measured"  # noUnusedLocals is on
    assert at("a.ts", "TS6205")[0] == "off"  # noUnusedParameters is off
    # Syntax only: the nocheck file (after a shebang, a block comment and a plain comment), JavaScript without
    # checkJs, and a declaration file under skipLibCheck. Each says why.
    nocheck = [(n, "@ts-nocheck") for n in ("n.ts", "one.ts", "first.ts", "tight.ts", "bom.ts", "empty.ts", "doc.ts")]
    for name, word in (*nocheck, ("c.js", "checkJs"), ("lib.d.ts", "skipLibCheck")):
        assert at(name, "TS1109") == ("measured", ""), name
        # The checker reports TS1003 too, and it does not run here.
        state, why = at(name, "TS1003")
        assert state == "partial" and word in why, (name, why)
        # TS1254 is the checker's, though a TS1xxx: tsc reports it on a declaration file only without skipLibCheck (#1201).
        for code in ("TS2322", "TS1254"):
            state, why = at(name, code)
            assert state == "off" and word in why, (name, code, why)
    # `// @ts-check` turns a .js file on; a pragma after code is not a pragma.
    assert at("e.js", "TS2322") == ("measured", "")
    assert at("late.ts", "TS2322") == ("measured", "")
    assert at("latin.js", "TS2322")[0] == "off"


def test_a_comment_that_hides_type_errors_makes_their_codes_partial(tmp_path: Path):
    """TypeScript drops the type errors of the line after such a comment. It keeps parser errors and TS2578, an unused comment."""
    root = tmp_path.resolve()
    at = _scopes(root, {"strict": True, "noUnusedLocals": True}, {
        "line.ts": "// @ts-expect-error not declared\nexport const a = b;\n// @ts-ignore\nexport const c = d;\n",
        "jsx.tsx": "export const J = () => <>{/* @ts-ignore */}{b}</>;\n",
        "block.ts": "/**\n * Why.\n * @ts-expect-error\n */\nexport const a = b;\n",
        "about.ts": "// `@ts-expect-error` hides errors.\nexport const text = '@ts-ignore';\n",
    })
    state, why = at("line.ts", "TS2304")
    assert state == "partial" and why.startswith("2 @ts-expect-error or @ts-ignore comments hide")
    for name in ("jsx.tsx", "block.ts"):
        state, why = at(name, "TS2304")
        assert state == "partial" and why.startswith("1 @ts-expect-error or @ts-ignore comment hides"), name
    for code in ("TS1109", "TS2578"):
        assert at("line.ts", code) == ("measured", "")
    assert at("line.ts", "TS7030")[0] == "off"  # noImplicitReturns is still off
    assert "noUnusedLocals" in at("line.ts", "TS6133")[1]
    assert at("about.ts", "TS2304") == ("measured", "")


def test_tsc_coverage_reads_each_unused_option_and_verbatim_module_syntax(tmp_path: Path):
    root = tmp_path.resolve()
    (root / "one").mkdir()
    (root / "two").mkdir()
    (root / "three").mkdir()
    at = _scopes(root / "one", {"strict": True, "noUnusedParameters": True, "verbatimModuleSyntax": True}, {"a.ts": "export {};\n"})
    state, why = at("a.ts", "TS6133")
    assert state == "partial" and "noUnusedParameters" in why and "locals" in why
    assert at("a.ts", "TS2564")[0] == "measured"  # strict turns on strictNullChecks and strictPropertyInitialization
    assert at("a.ts", "TS1205")[0] == "measured"  # verbatimModuleSyntax implies isolatedModules
    assert at("a.ts", "TS1484")[0] == "measured"
    at = _scopes(root / "two", {}, {"a.ts": "export {};\n"})
    state, why = at("a.ts", "TS6133")
    assert state == "off" and "noUnusedLocals and noUnusedParameters are off" in why
    assert at("a.ts", "TS1205")[0] == "off"
    at = _scopes(root / "three", {"noUnusedLocals": True, "noUnusedParameters": True, "checkJs": True}, {"c.js": "module.exports = 1;\n"})
    assert at("c.js", "TS6133") == ("measured", "")
    assert at("c.js", "TS2322") == ("measured", "")


def test_tsc_coverage_is_unknown_without_node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.services.dataflow import availability

    root = tmp_path.resolve()
    tsc = _tsc()
    (root / "tsconfig.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(availability, "locate_node", lambda: None)
    assert typescript.tsc_scopes(root / "tsconfig.json", tsc, "tsconfig.json", []) is None
