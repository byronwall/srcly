from pathlib import Path

from app.services.symbols import path
from app.services.symbols.index import build_symbol_index


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_a_tool_with_an_inline_handler_maps_and_ranks_what_it_calls(tmp_path: Path):
    write(
        tmp_path,
        "src/tools.ts",
        "import { cleanPath } from './paths';\n"
        "import { agentContext } from './shared';\n"
        "export function registerTools(tools: any) {\n"
        '  tools.write("notes_save", { title: "Save" }, async (input: any) => {\n'
        "    const ctx = agentContext();\n"
        "    return save(cleanPath(input.path), ctx);\n"
        "  });\n"
        "}\n"
        "function save(p: string, ctx: string) { return p + ctx; }\n",
    )
    write(
        tmp_path,
        "src/paths.ts",
        "export function cleanPath(p: string) { return trimDots(p); }\n"
        "function trimDots(p: string) { return p.replace(/\\.+/g, '.'); }\n",
    )
    write(tmp_path, "src/shared.ts", "export function agentContext() { return 'agent'; }\n")
    idx = build_symbol_index(tmp_path, use_cache=False)

    # The handler is an inline arrow: the registration call is the entry, its calls the first hop.
    out = path.build(idx, "notes_save", "Which function trims the dots the agent sends?")
    assert "Entry: the `notes_save` registration (src/tools.ts:4-7)" in out
    calls = out.split("## Calls")[1].split("## Chains")[0]
    assert all(f in calls for f in ("agentContext", "cleanPath", "save", "\n  trimDots"))
    # "agent" says who asks, so agentContext does not outrank the function the question is about.
    assert "best match the question: trimDots, cleanPath\n" in out

    # The map rows still print when no function matches the question.
    out = path.build(idx, "notes_save", "zebra")
    assert "No function matches the question's words" in out and "cleanPath" in out
    assert path.build(idx, "notes_nothing").startswith("No function named 'notes_nothing'")
