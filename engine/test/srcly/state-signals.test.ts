import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { builtinLibraryModels, standardMemberModel } from "../../src/analysis/library-models";
import { stateSignalsOp } from "../../src/srcly/ops/state-signals";
import { createEngineSession } from "../../src/srcly/session";
import { chooseTypescript } from "../../src/srcly/typescript-choice";

// Golden fixtures: trimmed copies of the three files where TASK-0102's explicit
// models found real bugs. Each expectation is the hit findings.md names, not
// whatever the op prints today.
const root = fileURLToPath(new URL("../../examples/state-signals", import.meta.url));
const source = path.join(root, "src");
const result = stateSignalsOp(createEngineSession({ root, source, tsconfig: null, typescriptFrom: chooseTypescript(root, source).from }), {});

describe("stateSignals", () => {
  it("lists every file it read, hits or not", () => {
    expect(result.outcome).toBe("ok");
    expect(result.files).toEqual(expect.arrayContaining(["src/saver.ts", "src/state/scanStore.ts", "src/state/file-session.ts", "src/services/scanJobs.ts", "src/App.tsx"]));
  });

  it("narrows to files however the path is spelled", () => {
    const one = stateSignalsOp(createEngineSession({ root, source, tsconfig: null, typescriptFrom: chooseTypescript(root, source).from }), { files: ["./src/saver.ts"] });
    expect(one.files).toEqual(["src/saver.ts"]);
  });

  it("Rule A: explorEDA's saver is one cluster of 5 slots written by 3 functions", () => {
    const saver = result.clusters.find((c) => c.file === "src/saver.ts");
    expect(saver?.slots).toEqual(["this.failure", "this.inFlight", "this.onDisk", "this.pending", "this.writing"]);
    expect(saver?.writers.map((w) => w.name).sort()).toEqual(["cancel", "start", "write"]);
  });

  it("binds through the checker: the view's Cancel guard tests the store's slots", () => {
    const store = result.clusters.find((c) => c.file === "src/state/scanStore.ts");
    expect(store?.guards).toContainEqual({ file: "src/App.tsx", line: expect.any(Number), slots: ["clientStage", "scan"] });
  });

  it("binds class fields once: a base class, its subclass and a busy flag the stale path clears", () => {
    const store = result.clusters.find((c) => c.file === "src/state/upload-store.ts");
    expect(store?.slots).toEqual(["this.failed", "this.sending", "this.sent"]);
    expect(store?.writers.map((w) => w.name).sort()).toEqual(["begin", "finish"]);
    const findings = result.tokens.filter((t) => t.file === "src/state/upload-store.ts").flatMap((t) => t.findings);
    expect(findings.map((f) => [f.slot, f.writer.name, f.stuck])).toEqual([["this.holding", "hold", true]]);
  });

  it("Rule B: scanStore's activityLoading stays on when start supersedes the refetch", () => {
    const token = result.tokens.find((t) => t.file === "src/state/scanStore.ts");
    expect(token?.token).toBe("activeRequest");
    const stuck = token?.findings.filter((f) => f.stuck) ?? [];
    expect(stuck.map((f) => [f.slot, f.writer.name])).toEqual([["activityLoading", "setActivityWindow"]]);
    expect(stuck[0].missing.map((m) => m.name)).toContain("start");
    expect(result.counts.stuck).toBe(2);
  });

  it("Rule C: draftably's file session sets status to 6 values from 7 functions", () => {
    expect(result.statuses.map((s) => [s.file, s.cell, s.values.length, s.writers])).toEqual([["src/state/file-session.ts", "status", 6, 7]]);
  });

  it("value flow never reads a mutates row: it keeps the row it had before (a wildcard, or none)", () => {
    const models = builtinLibraryModels();
    const rows = models.rows().filter((row) => row.model === "mutates");
    expect(rows.length).toBeGreaterThan(0);
    for (const row of rows) {
      const [owner, name] = row.member!.split(".");
      expect(standardMemberModel(models, { owner, name })?.model).not.toBe("mutates");
    }
  });
});
