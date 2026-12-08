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
        "import { agentContext, limitArg, record, undo } from './shared';\n"
        "export function registerTools(tools: any) {\n"
        "  const log = (what: string) => record(what);\n"
        '  tools.write("notes_save", {\n'
        "    limit: limitArg(5),\n"
        "  }, async (input: any) => {\n"
        "    const ctx = agentContext();\n"
        '    log("saved");\n'
        "    return save(cleanPath(input.path), ctx);\n"
        "  });\n"
        "  const twin = (name: string) => tools.read(name, {}, async () => undo());\n"
        '  twin("notes_undo");\n'
        "}\n"
        "function save(p: string, ctx: string) { return p + ctx; }\n",
    )
    write(
        tmp_path,
        "src/paths.ts",
        "export function cleanPath(p: string) { return trimDots(p); }\n"
        "function trimDots(p: string) { return p.replace(/\\.+/g, '.'); }\n",
    )
    write(
        tmp_path,
        "src/shared.ts",
        "export function agentContext() { return 'agent'; }\n"
        "export function limitArg(n: number) { return n; }\n"
        "export function record(what: string) { return what; }\n"
        "export function undo() { return 1; }\n"
        "export function notes_undo() { return 0; }\n",
    )
    # Quotes the tool name in a hint, in a file that sorts before the registration.
    write(
        tmp_path,
        "src/a-hints.ts",
        "export function warn(x: string) { return say('call', 'notes_save', fmt(x)); }\n"
        "export function timed(x: string) { return measure('trimDots', { at: 1 }, () => fmt(x)); }\n"
        "function measure(label: string, attrs: object, run: () => string) { return run(); }\n"
        "function say(a: string, b: string, c: string) { return a + b + c; }\n"
        "function fmt(x: string) { return x; }\n",
    )
    # tools.read and tools.write register through the MCP SDK; measure() above has their shape but does not.
    write(
        tmp_path,
        "src/registry.ts",
        "export function makeTools(server: any) {\n"
        "  const register = (ro: boolean) => (name: string, spec: object, fn: any) => server.registerTool(name, spec, fn);\n"
        "  return { read: register(true), write: register(false) };\n"
        "}\n",
    )
    idx = build_symbol_index(tmp_path, use_cache=False)

    # The handler is an inline arrow: the registration call is the entry, its handler's calls the first hop.
    out = path.build(idx, "notes_save", "Which function trims the dots the agent sends?")
    assert "Entry: the `notes_save` registration (src/tools.ts:5-11)" in out
    calls = out.split("## Calls")[1].split("## Chains")[0]
    assert all(f in calls for f in ("agentContext", "cleanPath", "save", "\n  trimDots", "record"))
    assert "limitArg" not in calls and "fmt" not in calls  # not the input schema, not the hint
    # "agent" says who asks, so agentContext does not outrank the function the question is about.
    assert "best match the question: trimDots, cleanPath\n" in out

    # A local helper's calls count, and the chain says where the call is.
    out = path.build(idx, "notes_save", "What does it record?")
    assert "calls record at line 4 (in its local log):" in out

    # A name forwarded through a helper still finds its handler, ahead of a function of the same name.
    out = path.build(idx, "notes_undo")
    assert "Entry: the `notes_undo` registration (src/tools.ts:12-12, through twin)" in out
    assert "\nundo  src/shared.ts:4" in out and "Also found: notes_undo (src/shared.ts:5)" in out
    # A function of the name wins over a call that only labels something with it, even in MCP's shape.
    assert path.build(idx, "trimDots").splitlines()[1].startswith("Entry: trimDots (src/paths.ts:2)")

    # The map rows still print when no function matches the question.
    out = path.build(idx, "notes_save", "zebra")
    assert "No function matches the question's words" in out and "cleanPath" in out
    assert path.build(idx, "notes_nothing").startswith("No function named 'notes_nothing'")
    assert "Found by name" not in path.build(idx, "notes_nothing")


def test_a_tool_table_with_a_switch_registers_its_tools(tmp_path: Path):
    write(
        tmp_path,
        "src/server.ts",
        'const TOOLS = [{ name: "write_eda", description: "Save", inputSchema: { type: "object" } }, { name: "save_eda", inputSchema: {} }];\n'
        'const VIEWS = [{ name: "render", title: "Render" }];\n'
        "export async function callTool(name: string, args: any) {\n"
        "  switch (name) {\n"
        '    case "save_eda":\n'
        '    case "write_eda": {\n'
        "      const saved = save(args.text);\n"
        "      return saved;\n"
        "    }\n"
        '    case "render":\n'
        "      return draw();\n"
        "  }\n"
        "}\n"
        "export function handle(m: { method: string; params: any }) {\n"
        "  switch (m.method) {\n"
        '    case "tools/list":\n'
        "      return { tools: TOOLS, views: VIEWS };\n"
        '    case "tools/call":\n'
        "      return callTool(m.params.name, m.params.arguments);\n"
        "  }\n"
        "}\n"
        "function save(t: string) { return check(t); }\n"
        "function check(t: string) { return t.length > 0; }\n"
        'function draw() { return span("render", { at: 1 }, () => 1); }\n'
        "function span(label: string, attrs: object, run: () => number) { return run(); }\n",
    )
    # A CLI's own command switch, in a file that sorts first, has a case of the same name.
    write(tmp_path, "src/cli.ts", 'export function run(cmd: string) {\n  switch (cmd) {\n    case "write_eda":\n      return usage();\n  }\n}\nfunction usage() { return 0; }\n')
    # A tool's empty case right before `default:` runs the default's body.
    write(tmp_path, "src/alias.ts", 'const MORE = [{ name: "lint_eda", inputSchema: {} }];\nexport function more(name: string) {\n  switch (name) {\n    case "lint_eda":\n    default:\n      return lint();\n  }\n}\nfunction lint() { return 1; }\n')
    idx = build_symbol_index(tmp_path, use_cache=False)
    assert "\nlint  src/alias.ts:9" in path.build(idx, "lint_eda")

    # A tool object (name + inputSchema, what tools/list returns) and the case that runs it.
    out = path.build(idx, "write_eda", "where is the length tested")
    assert "Entry: the `write_eda` registration (src/server.ts:6-9, a switch case; declared at src/server.ts:1)" in out
    assert "\nsave  src/server.ts:22" in out and "\n  check  src/server.ts:23" in out
    assert "src/cli.ts" not in out  # the switch that dispatches the declared tools, not the CLI's
    assert "best match the question: check\n" in out
    # A case that falls through runs the next case's body.
    out = path.build(idx, "save_eda")
    assert "Entry: the `save_eda` registration (src/server.ts:5-5, a switch case" in out and "\nsave  src/server.ts:22" in out

    # A `{ name }` with no inputSchema does not make its case a tool's; the span stays a plain labelling call.
    out = path.build(idx, "render")
    assert out.splitlines()[1].startswith("Entry: the `render` registration (src/server.ts:24-24). ")
    assert not path.registrations(idx, path.CallGraph(idx), path.Source(tmp_path), "render")[0]["tool"]

    # A protocol method is not a tool either: its case is listed by name.
    out = path.build(idx, "tools/list")
    assert "## Found by name, not by call (1 place in 1 file: 1 switch case)" in out
    assert 'src/server.ts:16  switch case  case "tools/list":' in out
