import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, describe, expect, it, vi } from "vitest";
import type * as ReportBuilder from "../../src/analysis/report-builder";
import { createEngineSession, requireTypescript } from "../../src/srcly/session";
import { linksOf, otherInputs } from "../../src/srcly/fingerprint";
import { routesOp } from "../../src/srcly/ops/routes";
import { statusOp } from "../../src/srcly/ops/status";
import { ENGINE_PACKAGE_DIR } from "../../src/srcly/typescript-choice";
import { solidRoute } from "./engine-process";

const buildReport = vi.hoisted(() => vi.fn());
vi.mock("../../src/analysis/report-builder", async (importOriginal) => {
  const original = await importOriginal<typeof ReportBuilder>();
  buildReport.mockImplementation(original.buildReport);
  return { ...original, buildReport };
});

const temporary: string[] = [];
afterAll(() => {
  for (const dir of temporary) fs.rmSync(dir, { recursive: true, force: true });
});

function session(root: string) {
  return createEngineSession({ root, source: path.join(root, "src"), tsconfig: null, typescriptFrom: ENGINE_PACKAGE_DIR });
}

describe("project admission", () => {
  const project = (files: Record<string, string>) => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-admission-"));
    temporary.push(root);
    for (const [name, text] of Object.entries(files)) {
      fs.mkdirSync(path.dirname(path.join(root, name)), { recursive: true });
      fs.writeFileSync(path.join(root, name), text);
    }
    return root;
  };
  const members = (root: string) => requireTypescript(session(root).tier1(), "the test").program.getSourceFiles().filter((file) => !file.isDeclarationFile).map((file) => path.relative(root, file.fileName)).sort();
  const strict = JSON.stringify({ compilerOptions: { strict: true }, include: ["src"] });

  it("reads a jsconfig.json and every JavaScript root, the root-only .mjs included", () => {
    const root = project({ "jsconfig.json": strict, "src/a.js": "export const a = 1;\n", "src/b.mjs": "export const b = 2;\n", "src/c.cjs": "module.exports = 3;\n", "src/d.jsx": "export const d = <i />;\n" });
    expect(members(root)).toEqual(["src/a.js", "src/b.mjs", "src/c.cjs", "src/d.jsx"]);
  }, 60_000);

  it("reads .mts and .cts roots, and no declaration file as a root", () => {
    const root = project({ "tsconfig.json": strict, "src/a.mts": "export const a = 1;\n", "src/b.cts": "export const b = 2;\n", "src/c.d.mts": "export declare const c: number;\n" });
    expect(members(root)).toEqual(["src/a.mts", "src/b.cts"]);
  }, 60_000);

  it("prefers a folder's tsconfig.json to its jsconfig.json", () => {
    const root = project({ "tsconfig.json": strict, "jsconfig.json": JSON.stringify({ include: ["other"] }), "src/a.ts": "export const a = 1;\n", "other/b.js": "export const b = 2;\n" });
    expect(members(root)).toEqual(["src/a.ts"]);
  }, 60_000);

  it("opens a loose jsconfig, and says its types prove nothing about null", () => {
    const root = project({ "jsconfig.json": JSON.stringify({ include: ["src"] }), "src/a.js": "export const a = 1;\n" });
    const built = session(root).tier1();
    expect(members(root)).toEqual(["src/a.js"]);
    expect(built.generation).toMatchObject({ nullProof: false, tsconfig: path.join(root, "jsconfig.json") });
  }, 60_000);

  it("keeps the null proof of a strict config", () => {
    const root = project({ "tsconfig.json": strict, "src/a.ts": "export const a = 1;\n" });
    expect(session(root).tier1().generation.nullProof).toBe(true);
  }, 60_000);

  it("analyzes a folder with no project config, and writes none", () => {
    const root = project({ "src/a.js": "export const a = 1;\n", "src/b.jsx": "export const b = 2;\n", "src/skip.test.js": "export const c = 3;\n", "dist/out.js": "export const d = 4;\n" });
    const before = fs.readdirSync(root).sort();
    expect(members(root)).toEqual(["src/a.js", "src/b.jsx"]);
    expect(session(root).tier1().generation).toMatchObject({ nullProof: false, tsconfig: "" });
    expect(fs.readdirSync(root).sort()).toEqual(before);
  }, 60_000);

  it("still names a config it cannot read: a broken config is not a missing one", () => {
    const root = project({ "jsconfig.json": "{ nope", "src/a.js": "export const a = 1;\n" });
    expect(() => session(root).tier1()).toThrow(expect.objectContaining({ code: "no-tsconfig" }));
  }, 60_000);

  it("names the refusal when a folder has no project and no source", () => {
    const root = project({ "src/notes.md": "hi\n" });
    expect(() => session(root).tier1()).toThrow(expect.objectContaining({ code: "no-tsconfig" }));
  }, 60_000);
});

describe("engine session", () => {
  it("answers routes from tier 1 without building the legacy report", () => {
    const engine = session(solidRoute);
    const result = routesOp(engine, {});
    expect(result.routes.map((route) => route.pathPattern)).toEqual(["/records"]);
    expect(buildReport).not.toHaveBeenCalled();
    engine.tier1().fullReport();
    expect(buildReport).toHaveBeenCalledTimes(1);
  }, 60_000);

  it("changes programHash when a source file's mtime changes, and refresh bumps the generation", () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-session-"));
    temporary.push(root);
    fs.cpSync(solidRoute, root, { recursive: true });
    const engine = session(root);
    const first = engine.tier1();
    expect(engine.currentHash()).toBe(first.generation.programHash);

    const file = path.join(root, "src/components/MetricCard.tsx");
    const later = new Date(Date.now() + 60_000);
    fs.utimesSync(file, later, later);
    expect(engine.currentHash()).not.toBe(first.generation.programHash);

    engine.refresh();
    const second = engine.tier1();
    expect(second.generation.id).toBe(first.generation.id + 1);
    expect(second.generation.programHash).toBe(engine.currentHash());
  }, 60_000);

  it("release drops tier 1 and keeps the generation when the sources still hash the same", () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-session-"));
    temporary.push(root);
    fs.cpSync(solidRoute, root, { recursive: true });
    const engine = session(root);
    const first = engine.tier1();
    const routes = routesOp(engine, {});

    engine.release();
    expect(engine.built()).toBe(false);
    const rebuilt = engine.tier1();
    expect(rebuilt).not.toBe(first);
    expect(rebuilt.generation).toEqual(first.generation);
    expect(routesOp(engine, {})).toEqual(routes);

    // A file changed while released: the rebuild is a new generation.
    const later = new Date(Date.now() + 60_000);
    fs.utimesSync(path.join(root, "src/components/MetricCard.tsx"), later, later);
    engine.release();
    expect(engine.tier1().generation.id).toBe(first.generation.id + 1);
  }, 60_000);
});

// #1028: the hash reruns the build's own config resolution and root list, so it changes exactly when a fresh build would.
describe("the Program hash follows what the build reads", () => {
  const files: Record<string, string> = {
    "tsconfig.base.json": JSON.stringify({ compilerOptions: { strict: true, target: "ES2022", module: "ESNext", moduleResolution: "Bundler", jsx: "preserve" } }),
    "tsconfig.json": JSON.stringify({ extends: "./tsconfig.base.json", include: ["src"], exclude: ["src/**/*.test.ts"] }),
    "src/app.ts": '/// <reference path="./types.d.ts" />\nexport const app = (n: Count) => n;\n',
    "src/types.d.ts": "type Count = number;\n",
  };
  const built = () => {
    const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "srcly-key-")));
    temporary.push(root);
    for (const [name, text] of Object.entries(files)) {
      fs.mkdirSync(path.dirname(path.join(root, name)), { recursive: true });
      fs.writeFileSync(path.join(root, name), text);
    }
    const engine = session(root);
    const hash = engine.tier1().generation.programHash;
    const write = (name: string, text: string) => {
      fs.mkdirSync(path.dirname(path.join(root, name)), { recursive: true });
      fs.writeFileSync(path.join(root, name), text);
    };
    return { root, engine, hash, write };
  };

  it.each([
    ["a new file in a new folder", "src/routes/users/page.ts", "export const page = 1;\n"],
    ["the first .tsx in a .ts-only project", "src/View.tsx", "export const View = () => <div />;\n"],
    ["a nearer tsconfig the build now finds", "src/tsconfig.json", JSON.stringify({ extends: "../tsconfig.base.json", compilerOptions: { strict: false } })],
    ["a file added beside one that nothing imports (#796)", "src/orphan.ts", "export const orphan = 1;\n"],
  ])("changes for %s", (_case, name, text) => {
    const { engine, hash, write } = built();
    write(name, text);
    expect(engine.currentHash()).not.toBe(hash);
  }, 60_000);

  it("changes for an edit to the config a tsconfig extends", () => {
    const { engine, hash, write } = built();
    write("tsconfig.base.json", JSON.stringify({ compilerOptions: { strict: false, target: "ES2022", module: "ESNext", moduleResolution: "Bundler", jsx: "preserve" } }));
    expect(engine.currentHash()).not.toBe(hash);
  }, 60_000);

  it("changes for an edit to a .d.ts the Program reads", () => {
    const { engine, hash, write } = built();
    write("src/types.d.ts", "type Count = number | bigint;\n");
    expect(engine.currentHash()).not.toBe(hash);
  }, 60_000);

  it("changes for a package's types, and lists them with no file of TypeScript's own (#1146)", () => {
    const { root, engine, write } = built();
    write("node_modules/dep/package.json", JSON.stringify({ name: "dep", version: "1.0.0", types: "index.d.ts" }));
    write("node_modules/dep/index.d.ts", "export declare const size: number;\n");
    write("src/app.ts", 'import { size } from "dep";\nexport const app = size;\n');
    engine.refresh();
    const { generation, inputs } = engine.tier1();
    expect(statusOp({ generation: 1, programHash: generation.programHash, inputs }, null, true).declarations).toEqual(
      ["node_modules/dep/index.d.ts", "node_modules/dep/package.json", "tsconfig.json", "tsconfig.base.json"].map((file) => path.join(root, file)),
    );
    write("node_modules/dep/index.d.ts", "export declare const size: number | null;\n");
    expect(engine.currentHash()).not.toBe(generation.programHash);
  }, 60_000);

  it("changes when a package names other types", () => {
    const { engine, write } = built();
    write("node_modules/dep/package.json", JSON.stringify({ name: "dep", types: "index.d.ts" }));
    write("node_modules/dep/index.d.ts", "export declare const size: number;\n");
    write("node_modules/dep/other.d.ts", "export declare const size: number | null;\n");
    write("src/app.ts", 'import { size } from "dep";\nexport const app = size;\n');
    engine.refresh();
    const { programHash } = engine.tier1().generation;
    write("node_modules/dep/package.json", JSON.stringify({ name: "dep", types: "other.d.ts" }));
    expect(engine.currentHash()).not.toBe(programHash);
  }, 60_000);

  it("changes when an install adds a package that was missing, at the config or at the workspace root", () => {
    const { root, write } = built();
    write("app/tsconfig.json", JSON.stringify({ extends: "../tsconfig.base.json", include: ["src"] }));
    write("app/src/app.ts", 'import { size } from "late";\nexport const app = size;\n');
    const engine = createEngineSession({ root: path.join(root, "app"), source: path.join(root, "app/src"), tsconfig: null, typescriptFrom: ENGINE_PACKAGE_DIR, installMarkers: [".modules.yaml"] });
    for (const marker of ["app/node_modules/.modules.yaml", "node_modules/.modules.yaml"]) {
      engine.refresh();
      const { generation, inputs } = engine.tier1();
      expect(engine.currentHash()).toBe(generation.programHash);
      // The extended config is outside the root, so a scan of the root does not see it.
      expect(otherInputs(inputs)).toEqual(expect.arrayContaining([path.join(root, marker), path.join(root, "tsconfig.base.json")]));
      write(marker, "layoutVersion: 5\n");
      expect(engine.currentHash()).not.toBe(generation.programHash);
    }
  }, 60_000);

  it("changes when a package link leads to another folder, and lists the link (#1216)", () => {
    const { root, engine, write } = built();
    // As pnpm lays out two versions: the entry file is one inode, so its size and time say nothing.
    for (const version of ["1", "2"]) {
      write(`store/dep@${version}/node_modules/dep/package.json`, JSON.stringify({ name: "dep", version, types: "index.d.ts" }));
      write(`store/dep@${version}/node_modules/dep/size.d.ts`, `export declare const size: number${version === "2" ? " | null" : ""};\n`);
    }
    write("store/dep@1/node_modules/dep/index.d.ts", 'export * from "./size";\n');
    fs.linkSync(path.join(root, "store/dep@1/node_modules/dep/index.d.ts"), path.join(root, "store/dep@2/node_modules/dep/index.d.ts"));
    const link = path.join(root, "node_modules/dep");
    const point = (version: string) => {
      fs.rmSync(link, { force: true });
      fs.mkdirSync(path.dirname(link), { recursive: true });
      fs.symlinkSync(path.join(root, `store/dep@${version}/node_modules/dep`), link);
    };
    point("1");
    write("src/app.ts", 'import { size } from "dep";\nexport const app = size;\n');
    engine.refresh();
    const { generation, inputs } = engine.tier1();
    expect(engine.currentHash()).toBe(generation.programHash);
    expect(statusOp({ generation: 1, programHash: generation.programHash, inputs }, null, true).declarations).toContain(link);
    point("2");
    expect(engine.currentHash()).not.toBe(generation.programHash);
    point("1");
    expect(engine.currentHash()).toBe(generation.programHash);
    // The link moved between two imports of the build: no target is right.
    const real = (version: string, file: string) => path.join(root, `store/dep@${version}/node_modules/dep/${file}`);
    expect(linksOf(new Map([[path.join(link, "index.d.ts"), real("1", "index.d.ts")], [path.join(link, "size.d.ts"), real("2", "size.d.ts")]]))).toEqual([[link, "moved"]]);
  }, 60_000);

  it("keeps the hash for files the build does not read: an excluded test, a .d.ts nothing references", () => {
    const { root, engine, hash, write } = built();
    write("src/app.test.ts", 'import { app } from "./app";\napp(1);\n');
    write("src/globals.d.ts", "declare const BUILD: string;\n");
    expect(engine.currentHash()).toBe(hash);
    // A fresh build reads neither file, so the same hash is right.
    const fresh = session(root).tier1();
    expect(fresh.generation.programHash).toBe(hash);
    expect(fresh.program.getSourceFiles().map((file) => path.basename(file.fileName))).not.toEqual(expect.arrayContaining(["app.test.ts"]));
    expect(fresh.program.getSourceFiles().map((file) => path.basename(file.fileName))).not.toEqual(expect.arrayContaining(["globals.d.ts"]));
  }, 60_000);
});
