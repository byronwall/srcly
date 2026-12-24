import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, describe, expect, it } from "vitest";
import { gesturesOp } from "../../src/srcly/ops/gestures";
import { createEngineSession } from "../../src/srcly/session";
import { chooseTypescript } from "../../src/srcly/typescript-choice";

const fixture = fileURLToPath(new URL("../../examples/gestures", import.meta.url));
const temp = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-gestures-"));
afterAll(() => fs.rmSync(temp, { recursive: true, force: true }));

const scan = (root: string, params = {}) => gesturesOp(createEngineSession({ root, source: root, tsconfig: null, typescriptFrom: chooseTypescript(root, root).from }), params);

/** `@gesture` claims with the line of the element or listener under them (examples/gestures/README.md). */
const claims = () => ["src/app.tsx", "src/shapes.tsx"].flatMap(claimsOf);
function claimsOf(file: string) {
  const lines = fs.readFileSync(path.join(fixture, file), "utf8").split("\n");
  return lines.flatMap((text, i) => {
    const claim = /@gesture (.+) -> (.+)$/.exec(text);
    if (!claim) return [];
    let line = i + 1;
    while (lines[line]!.includes("@gesture")) line += 1;
    return [`${file}:${line + 1} ${claim[1]} -> ${claim[2]!.split(", ").sort().join(", ")}`];
  });
}

const base = scan(fixture);
type Result = typeof base;
const key = (g: Result["gestures"][number]) => `${g.component} ${g.words ?? ""} ${g.do}`;

/** The gestures whose fingerprint one edit moves, and the functions it changes. */
let copies = 0;
function edit(file: string, from: string, to: string) {
  const root = path.join(temp, String((copies += 1)));
  fs.cpSync(fixture, root, { recursive: true });
  const target = path.join(root, "src", file);
  const text = fs.readFileSync(target, "utf8");
  expect(text.split(from).length, `${from} in ${file}`).toBeGreaterThan(1);
  fs.writeFileSync(target, text.replaceAll(from, to));
  const after = scan(root);
  const was = new Map(base.gestures.map((g) => [key(g), g.fingerprint]));
  const hashes = new Map(base.functions.map((f) => [f.id, f.hash]));
  expect(after.gestures.map(key).sort()).toEqual([...was.keys()].sort());
  return {
    gestures: after.gestures.filter((g) => was.get(key(g)) !== g.fingerprint).map((g) => g.do).sort(),
    components: [...new Set(after.gestures.filter((g) => was.get(key(g)) !== g.fingerprint).map((g) => g.component))],
    functions: after.functions.filter((f) => hashes.get(f.id) !== f.hash).map((f) => f.id),
  };
}

describe("gestures on the annotated fixture", () => {
  it("finds every claimed gesture with what it writes, and no other", () => {
    const found = base.gestures.map((g) => `${g.file}:${g.line} ${g.do} -> ${[...new Set(g.effects.map((e) => e.target))].sort().join(", ") || "nothing read"}`);
    expect(found.sort()).toEqual(claims().sort());
  });

  it("says where a gesture is drawn, on what, and when it acts", () => {
    const row = base.gestures.find((g) => g.component === "Row" && g.do === "double-click")!;
    expect(base.gestures.find((g) => g.do === "key Home")!.effects).toMatchObject([{ target: "opened", value: "next", via: 'go({ to: "next" })' }]);
    expect(row).toMatchObject({ file: "src/app.tsx", element: "li", item: "Item", hint: "Click picks, Cmd-click opens", effects: [{ target: "opened", value: "item.id", when: ["props.item.folder"] }] });
    expect(base.gestures.filter((g) => g.element === "Button").map((g) => [g.component, g.words])).toEqual([["List", "Show all"], ["List", "Close"]]);
    expect(base.gestures.find((g) => g.do === "alt-click")!.modifiers).toEqual(["alt", "cmd"]);
  });

  it("reads only the named components", () => {
    expect(new Set(scan(fixture, { components: ["Row"] }).gestures.map((g) => g.component))).toEqual(new Set(["Row"]));
  });
});

describe("fingerprints", () => {
  it("move for the gesture whose branch changed, and only for it", () => {
    expect(edit("app.tsx", "return props.onOpen(props.item);", "return props.onPick(props.item);").gestures).toEqual(["cmd-click"]);
    expect(edit("app.tsx", 'key === "ArrowUp") setIndex(moved(index(), -1))', 'key === "ArrowUp") setIndex(moved(index(), -2))').gestures).toEqual(["key ArrowUp"]);
  });

  it("move for a change in a helper or a constant that no effect names, and say which", () => {
    expect(edit("helpers.ts", "[...list, id]", "[id]")).toEqual({ gestures: ["alt-click"], functions: ["src/helpers.ts::toggled"], components: ["Row"] });
    expect(edit("helpers.ts", "STEP = 1", "STEP = 10")).toEqual({ gestures: ["key ArrowDown", "key ArrowUp"], functions: ["src/helpers.ts::STEP"], components: ["List"] });
  });

  it.each([
    ["Reducer", "shapes.tsx", "step * 2", "step * 3"],
    ["OwnHook", "shapes.tsx", "${key}:${next}", "${key}=${next}"],
    ["Namespace", "shapes-lib.ts", "LARGE = 40", "LARGE = 50"],
    ["Method", "shapes-lib.ts", "this.size + 1", "this.size + 2"],
    ["Static", "shapes-lib.ts", "/box/", "/boxes/"],
    ["Ref", "shapes.tsx", '"/ref"', '"/other"'],
    ["Ref", "shapes.tsx", '"/far"', '"/farther"'],
    ["OwnHook", "shapes.tsx", 'useSaved("k")', 'useSaved("key")'],
    ["Default", "shapes.tsx", '"/default"', '"/other"'],
    ["Tabs", "shapes.tsx", '"/one"', '"/first"'],
    ["Pick", "shapes.tsx", "props.onPick(home)", 'props.onPick("/away")'],
    ["Ctrl", "shapes.tsx", "event.metaKey || event.ctrlKey", "event.metaKey"],
  ])("move for %s, and only for it", (component, file, from, to) => {
    expect(edit(file, from, to).components).toEqual([component]);
  });

  it("move for Control and Command together when either runs something else", () => {
    expect(edit("shapes.tsx", '"/plain"', '"/other"').gestures).toEqual(["click", "cmd-click"]);
  });

  it("move for a call nobody recognised", () => {
    expect(edit("app.tsx", "event.preventDefault()", "event.stopPropagation()").gestures).toEqual(["right-click"]);
  });

  it("stay for a rename, a comment, a type and a moved line", () => {
    expect(edit("app.tsx", "press", "handlePress").gestures).toEqual([]);
    expect(edit("helpers.ts", "toggled(list: string[], id: string)", "toggled(\n  // the ids\n  list: readonly string[], id: string)").gestures).toEqual([]);
    expect(edit("helpers.ts", "other", "each").gestures).toEqual([]);
  });
});
