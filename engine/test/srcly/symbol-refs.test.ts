import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { symbolRefsOp } from "../../src/srcly/ops/symbol-refs";
import { createEngineSession } from "../../src/srcly/session";

const root = path.join(__dirname, "__fixtures__", "symbol-refs");

describe("symbolRefs binds every identifier with the checker", () => {
  const result = symbolRefsOp(createEngineSession({ root, source: ".", tsconfig: null, typescriptFrom: root }), { files: ["src/use.tsx"] });
  const use = result.files[0];
  const lines = use.refs.map((ref) => ({ ...ref, to: ref.target === null ? null : result.targets[ref.target] }));
  const at = (line: number, text: string) => {
    const column = (source[line - 1].indexOf(text) ?? -1) + 1;
    const hit = lines.find((ref) => ref.line === line && ref.column === column);
    if (!hit) throw new Error(`no ref at ${line}:${column} (${text})`);
    return hit;
  };
  const source = fs.readFileSync(path.join(root, "src/use.tsx"), "utf8").split("\n");

  it("answers ok for the files asked, with import clauses marked as names, not uses", () => {
    expect(result.outcome).toBe("ok");
    expect(result.files.map((f) => f.file)).toEqual(["src/use.tsx"]);
    // Import clause names only locate a symbol: each is marked, none is a use.
    expect(lines.filter((ref) => ref.line <= 2).every((ref) => ref.clause)).toBe(true);
  });

  it("splits a name's type and value by position, typeof included", () => {
    expect(at(7, "Row").to).toMatchObject({ file: "src/m.ts", name: "Row", line: 2, meaning: "value", scope: "module" });
    expect(at(7, "Row").kind).toBe("type");
    expect(at(8, "Row").to).toMatchObject({ name: "Row", line: 1, meaning: "type" });
    expect(at(9, "Row").to).toMatchObject({ name: "Row", line: 1, meaning: "type" });
  });

  it("binds a member call through a parameter's type, and leaves an any receiver unbound", () => {
    expect(at(12, "bump")).toMatchObject({ kind: "call", to: { name: "bump", line: 6, meaning: "value", scope: "member" } });
    expect(at(13, "bump")).toMatchObject({ kind: "call", target: null, unbound: "any" });
    expect(at(14, "Store")).toMatchObject({ kind: "instantiate", to: { name: "Store", line: 4 } });
    expect(at(14, "m.Store").to).toMatchObject({ file: "src/m.ts", name: "*" });
  });

  it("follows a default import to the function by its own name, and never to the type of the same name", () => {
    expect(at(15, "A()")).toMatchObject({ kind: "call", to: { name: "A", line: 11, meaning: "value" } });
    // `import A` imports the default export, a function: as a type it binds nothing (#486 bound it to `A@type`).
    expect(at(15, "A =")).toMatchObject({ kind: "type", target: null, unbound: "unresolved" });
  });

  it("binds `implements` and an interface's `extends` to the type side of a split name", () => {
    expect(at(27, "Model")).toMatchObject({ kind: "implements", to: { name: "Model", line: 16, meaning: "type" } });
    expect(at(30, "Model")).toMatchObject({ kind: "extends", to: { name: "Model", line: 16, meaning: "type" } });
  });

  it("binds a union member to every class's own member, and a call through `satisfies` stays a call", () => {
    const union = at(34, "bump");
    expect(union).toMatchObject({ kind: "call", to: { name: "bump", line: 6 } });
    expect((union.also ?? []).map((i) => result.targets[i])).toMatchObject([{ name: "bump", line: 21 }]);
    expect(at(34, "bump()")).toMatchObject({ kind: "call" });
  });

  it("locates an import clause's name without making it a use", () => {
    expect(at(1, "Other")).toMatchObject({ clause: true, to: { name: "Other", line: 20, column: 14 } });
    expect(at(34, "bump()").clause).toBeUndefined();
    // A type-only clause names the type side of a split name, like its uses.
    expect(at(36, "Row")).toMatchObject({ clause: true, to: { name: "Row", line: 1, meaning: "type" } });
    expect(at(36, "Imported")).toMatchObject({ clause: true, to: { name: "Row", line: 1, meaning: "type" } });
  });

  it("anchors an anonymous default function where tree-sitter names it, after `default`", () => {
    expect(at(39, "anon()")).toMatchObject({ kind: "call", to: { file: "src/anon.ts", name: "default", line: 1, column: 16 } });
  });

  it("adds the member a known object runs to the one its declared type names, and none for a receiver known by type alone", () => {
    const known = symbolRefsOp(createEngineSession({ root, source: ".", tsconfig: null, typescriptFrom: root }), { files: ["src/known.ts"] });
    const text = fs.readFileSync(path.join(root, "src/known.ts"), "utf8").split("\n");
    const calls = known.files[0].refs.filter((r) => r.kind === "call").map((r) => {
      const own = r.own === undefined ? null : known.targets[r.own];
      return [text[r.line - 1].trim(), known.targets[r.target!].line, own && `${own.line}:${own.column}`];
    });
    const column = (line: number, name: string, nth = 0) => `${line}:${text[line - 1].split(name).slice(0, nth + 1).join(name).length + 1}`;
    expect(calls).toEqual([
      ["JOB.run();", 4, column(7, "run")],
      ['JOB["run"]();', 4, column(7, "run")],
      ["JOB.next!.run();", 4, column(7, "run", 1)],
      ["JOBS.first.run();", 4, column(8, "run")],
      ["JOBS.again.run();", 4, column(7, "run")],
      ["made.bump();", 9, "6:3"],
      ["job.run();", 4, null],
      ["later.run();", 4, null],
      ["TABLE.run();", 24, column(24, "run")],
      ['SORT.compare("a", "b");', 25, column(25, "compare")],
      // `super.run()` is the base class's, whatever overrides it.
      ["super.run();", 32, "32:3"],
      // A member that the program replaces may run another function: only its type is known.
      ["HOOKS.open();", 45, null],
      ["HOOKS.close();", 45, null],
      ["HOOKS.keep();", 45, column(45, "keep", 1)],
    ]);
    // Each function names every declared member that a call through a type can bind to, those of the types above included.
    const place = (i: number) => `${known.targets[i].name}:${known.targets[i].line}`;
    expect(known.implementations.map((i) => [place(i.member), i.of.map(place)])).toEqual([
      ["run:7", ["run:4"]],
      ["run:7", ["run:4"]],
      ["run:8", ["run:4"]],
      ["run:10", ["run:4"]],
      ["name:30", ["name:3"]],
      ["at:31", ["at:27"]],
      ["run:32", ["run:4"]],
      ["run:35", ["run:32", "run:4"]],
      // A class that inherits what its interface asks for: the base's own member runs.
      ["name:43", ["name:3"]],
      ["run:40", ["run:4"]],
      // Each stands for its own signature in the type written beside it.
      ["open:45", ["open:45"]],
      ["close:45", ["close:45"]],
      ["keep:45", ["keep:45"]],
    ]);
  });

  it("binds a forward reference to a block-local alias", () => {
    expect(at(20, "Local").to).toMatchObject({ file: "src/use.tsx", name: "Local", line: 23, meaning: "type", scope: "local" });
  });
});

describe("symbolRefs names the default export a reference sits in", () => {
  const result = symbolRefsOp(createEngineSession({ root, source: ".", tsconfig: null, typescriptFrom: root }), { files: ["src/page.tsx", "src/anon.ts"] });
  const sourceOf = (file: string, line: number, text: string) => {
    const column = fs.readFileSync(path.join(root, file), "utf8").split("\n")[line - 1].indexOf(text) + 1;
    const ref = result.files.find((f) => f.file === file)?.refs.find((r) => r.line === line && r.column === column);
    if (!ref) throw new Error(`no ref at ${file}:${line}:${column} (${text})`);
    return ref.source === null ? null : result.targets[ref.source];
  };

  it("puts a call inside `export default () => …` in the declaration `default`, not in the module", () => {
    expect(sourceOf("src/page.tsx", 2, "Store")).toMatchObject({ file: "src/page.tsx", name: "default", line: 2, column: 16, scope: "module" });
  });

  it("anchors a constructor at its keyword, after a modifier, and binds `super()` to the base class", () => {
    expect(sourceOf("src/page.tsx", 7, "Store")).toMatchObject({ file: "src/page.tsx", name: "constructor", line: 5, column: 11, scope: "member" });
    const ref = result.files.find((f) => f.file === "src/page.tsx")?.refs.find((r) => r.line === 6 && r.column === 5);
    expect(ref).toMatchObject({ kind: "instantiate", endColumn: 10 });
    expect(result.targets[ref!.target!]).toMatchObject({ file: "src/m.ts", name: "Store", line: 4 });
  });

  it("does the same for an anonymous default function", () => {
    expect(sourceOf("src/anon.ts", 2, "one")).toMatchObject({ file: "src/anon.ts", name: "default", line: 1, column: 16 });
  });
});

describe("symbolRefs follows a workspace package's built .d.ts to its source", () => {
  const workspace = path.join(__dirname, "__fixtures__", "symbol-refs-workspace");
  const result = symbolRefsOp(createEngineSession({ root: workspace, source: ".", tsconfig: null, typescriptFrom: workspace }), { files: ["app/src/use.ts"] });
  const text = fs.readFileSync(path.join(workspace, "app/src/use.ts"), "utf8").split("\n");
  const at = (line: number, needle: string, offset = 0) => {
    const column = text[line - 1].indexOf(needle) + 1 + offset;
    const ref = result.files[0]?.refs.find((r) => r.line === line && r.column === column);
    if (!ref) throw new Error(`no ref at ${line}:${column} (${needle})`);
    return { ...ref, to: ref.target === null ? null : result.targets[ref.target] };
  };
  const lib = "packages/kit/src/index.ts";

  it("binds named, namespace, class-member, bracket and default uses to the source", () => {
    expect(at(6, "tick")).toMatchObject({ kind: "call", to: { file: lib, name: "tick", line: 1 } });
    expect(at(7, "tick")).toMatchObject({ kind: "call", to: { file: lib, name: "tick", line: 1 } });
    expect(at(8, "Runner")).toMatchObject({ kind: "instantiate", to: { file: lib, name: "Runner", line: 5 } });
    expect(at(8, "run")).toMatchObject({ kind: "call", to: { file: lib, name: "run", line: 6, scope: "member" } });
    expect(at(9, '"run"')).toMatchObject({ kind: "call", to: { file: lib, name: "run", line: 6 } });
    expect(at(10, "main")).toMatchObject({ kind: "call", to: { file: lib, name: "main", line: 11 } });
  });

  it("follows a declaration map over the conventional path", () => {
    expect(at(12, "run")).toMatchObject({ kind: "call", to: { file: "packages/kit/src/real.ts", name: "run", line: 1 } });
  });
});

describe("symbolRefs binds a file in the config that owns it, though a root config also includes it", () => {
  // #493: the root config includes every file and maps `~/*` to `shared/`; the app's own config maps it to its `src/`.
  const nested = path.join(__dirname, "__fixtures__", "symbol-refs-nested-app");
  const result = symbolRefsOp(createEngineSession({ root: nested, source: ".", tsconfig: null, typescriptFrom: root }), { files: ["apps/web/src/use.ts"] });

  it("resolves the app's `~/x` through the app's own paths", () => {
    const refs = result.files[0]?.refs ?? [];
    const use = refs.find((ref) => ref.line === 2 && ref.target !== null);
    expect(use && result.targets[use.target!]).toMatchObject({ file: "apps/web/src/x.ts", name: "where" });
  });
});

describe("symbolRefs answers past a name with no alias declaration", () => {
  it("binds `{ default: x }` of a dynamic import of an `export =` module, and the names beside it", () => {
    const result = symbolRefsOp(createEngineSession({ root, source: ".", tsconfig: null, typescriptFrom: root }), { files: ["src/dyn.ts"] });
    expect(result.outcome).toBe("ok");
    const called = result.files[0].refs.filter((ref) => ref.line === 3 && ref.kind === "call").map((ref) => ref.target === null ? null : result.targets[ref.target].name);
    expect(called).toContain("shown");
  });
});
