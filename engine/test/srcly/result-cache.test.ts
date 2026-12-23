import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { hashProgramInputs } from "../../src/srcly/fingerprint";
import { BUILTIN_MODELS_DIR } from "../../src/analysis/library-models";
import { engineFingerprint, engineRoots, ResultCache } from "../../src/srcly/result-cache";
import { solidRoute, startEngine } from "./engine-process";

// T11: a second process with the same Program answers from disk before it builds.
describe("the result cache across engine processes", () => {
  it("serves routes and graphs before tier 1 builds, keeps generations consistent, and misses once a source changes", async () => {
    // A copy: this test edits and adds sources, and other test files read the example at the same time.
    // It stays inside engine/ so that the example's imports resolve from engine/node_modules.
    const tmp = fileURLToPath(new URL("../../tmp/", import.meta.url));
    fs.mkdirSync(tmp, { recursive: true });
    const root = fs.mkdtempSync(path.join(tmp, "result-cache-"));
    fs.cpSync(solidRoute, root, { recursive: true });
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-result-cache-"));
    const env = { SRCLY_DATAFLOW_CACHE_DIR: dir };
    // First process: builds, and writes what it answers.
    const first = startEngine(root, [], env);
    await first.request(1, "hello", { protocol: 2 });
    const routes = (await first.request(2, "routes")).result as { programHash: string; generation: number };
    const graph = (await first.request(3, "routeGraph", { route: "/records" })).result as { nodes: unknown[]; generation: number };
    await first.request(4, "routeSurface", { route: "/records" });
    await first.close();
    expect(fs.existsSync(path.join(dir))).toBe(true);

    // Second process: ready at once, and the same answers, as generation 1 of this process.
    const second = startEngine(root, [], env);
    await second.request(1, "hello", { protocol: 2 });
    const status = (await second.request(2, "status")).result as { built: boolean; generation: number; programHash: string; stale: boolean };
    expect(status).toMatchObject({ built: true, generation: 1, programHash: routes.programHash, stale: false });
    const served = (await second.request(3, "routeGraph", { route: "/records" })).result as { nodes: unknown[]; generation: number; programHash: string };
    // Served from disk, not built again: a build reports progress. No clock, which a loaded machine stretches.
    expect(second.frames.filter((f) => f.id === 3 && f.progress !== undefined)).toEqual([]);
    expect(served.nodes).toEqual(graph.nodes);
    expect(served).toMatchObject({ generation: 1, programHash: routes.programHash });
    const stale = await second.request(4, "routeGraph", { route: "/records", expectedGeneration: 7 });
    expect(stale).toMatchObject({ ok: false, error: { code: "stale-generation" } });
    // A query the cache never saw builds tier 1 and answers live, still generation 1.
    const live = (await second.request(5, "anchorGraph", { file: "src/components/ViewerCard.tsx", name: "ViewerCard", line: 3, direction: "forward" })).result as { generation: number };
    expect(live.generation).toBe(1);
    await second.close();

    // A changed source: the hash differs, so nothing is served before the build.
    const file = path.join(root, "src/components/MetricCard.tsx");
    const original = fs.readFileSync(file, "utf8");
    fs.writeFileSync(file, `${original}\n// touched\n`);
    try {
      const third = startEngine(root, [], env);
      await third.request(1, "hello", { protocol: 2 });
      const cold = (await third.request(2, "status")).result as { built: boolean };
      expect(cold.built).toBe(false);
      await third.close();
    } finally {
      fs.writeFileSync(file, original);
    }

    // A new file that nothing imports (#796): a running session reads stale, and the cache misses.
    const fourth = startEngine(root, [], env);
    await fourth.request(1, "hello", { protocol: 2 });
    await fourth.request(2, "anchorGraph", { file: "src/components/ViewerCard.tsx", name: "ViewerCard", line: 3, direction: "forward" });
    expect((await fourth.request(2, "status")).result).toMatchObject({ built: true, stale: false });
    const orphan = path.join(root, "src/components/Orphan.tsx");
    fs.writeFileSync(orphan, "export const Orphan = () => null;\n");
    try {
      expect((await fourth.request(3, "status")).result).toMatchObject({ stale: true });
      await fourth.close();
      const fifth = startEngine(root, [], env);
      await fifth.request(1, "hello", { protocol: 2 });
      expect(((await fifth.request(2, "status")).result as { built: boolean }).built).toBe(false);
      await fifth.close();
    } finally {
      fs.rmSync(orphan, { force: true });
    }
    fs.rmSync(dir, { recursive: true, force: true });
    fs.rmSync(root, { recursive: true, force: true });
  }, 120_000);
});

describe("the result cache across engine builds", () => {
  it("misses for a different engine, so an upgrade never serves what an older engine computed", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-result-cache-"));
    const file = path.join(solidRoute, "src/components/MetricCard.tsx");
    const inputs = { files: [file], tsconfigs: [], typescript: "5.0.0" };
    const params = { route: "/records" };
    new ResultCache(dir, solidRoute, "engine-a").put("routeGraph", params, { nodes: ["old"] }, inputs, hashProgramInputs(inputs));
    expect(new ResultCache(dir, solidRoute, "engine-a").get("routeGraph", params)).toEqual({ nodes: ["old"] });
    expect(new ResultCache(dir, solidRoute, "engine-b").get("routeGraph", params)).toBeNull();
    // The real fingerprint is stable within one build.
    expect(engineFingerprint()).toBe(engineFingerprint());
    fs.rmSync(dir, { recursive: true, force: true });
  });

  it("misses when only a model row changes, so a corrected row never serves an old trace", () => {
    expect(engineRoots()).toContain(BUILTIN_MODELS_DIR);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "srcly-result-cache-"));
    const models = path.join(dir, "models");
    fs.mkdirSync(models);
    fs.writeFileSync(path.join(models, "rows.json"), '{"rows":[]}');
    const before = engineFingerprint([models]);
    expect(engineFingerprint([models])).toBe(before);
    fs.writeFileSync(path.join(models, "rows.json"), '{"rows":[{"name":"x"}]}');
    expect(engineFingerprint([models])).not.toBe(before);
    fs.rmSync(dir, { recursive: true, force: true });
  });
});
