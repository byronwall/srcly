import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { abort, isFetching, refresh } from "../../examples/state-signals/src/review/self-bump";
import { Loader } from "../../examples/state-signals/src/review/stale-exits";
import * as panel from "../../examples/state-signals/src/review/call-receivers";
import * as resume from "../../examples/state-signals/src/review/resume";
import { builtinLibraryModels, standardMemberModel } from "../../src/analysis/library-models";
import { stateFilePaths, stateSignalsOp } from "../../src/srcly/ops/state-signals";
import { createEngineSession } from "../../src/srcly/session";
import { stateSignalsRead } from "../../src/srcly/state-signals";
import { chooseTypescript } from "../../src/srcly/typescript-choice";

// Golden fixtures: trimmed copies of the three files where TASK-0102's explicit
// models found real bugs. Each expectation is the hit findings.md names, not
// whatever the op prints today.
const root = fileURLToPath(new URL("../../examples/state-signals", import.meta.url));
const source = path.join(root, "src");
const result = stateSignalsOp(createEngineSession({ root, source, tsconfig: null, typescriptFrom: chooseTypescript(root, source).from }), {});

describe("stateSignals", () => {
  it("skips a test folder at the top of the scanned folder as it does one below it (#1011)", () => {
    for (const rel of ["test/setup.ts", "tests/setup.ts", "src/test/setup.ts", "a/tests/b/c.ts"]) expect(stateSignalsRead(rel), rel).toBe(false);
    for (const rel of ["src/testing.ts", "latest/a.ts", "contest/b.ts", "src/app.ts"]) expect(stateSignalsRead(rel), rel).toBe(true);
  });

  it("lists every file it read, hits or not", () => {
    expect(result.outcome).toBe("ok");
    expect(result.files).toEqual(expect.arrayContaining(["src/saver.ts", "src/state/scanStore.ts", "src/state/file-session.ts", "src/services/scanJobs.ts", "src/App.tsx"]));
  });

  it("uses native Windows containment and keeps the Program's spelling in results", () => {
    const { includes, rel } = stateFilePaths("C:\\Work\\Repo", ["src\\SAVER.ts"], false, path.win32);
    expect(includes("C:/work/repo/src/saver.ts")).toBe(true);
    expect(rel("c:\\work\\repo\\src\\saver.ts")).toBe("src/saver.ts");
    expect(stateFilePaths("/Work", undefined, false, path.posix).rel("/work/src/Case.ts")).toBe("src/Case.ts");
    expect(stateFilePaths("/Work", undefined, true, path.posix).includes("/work/src/Case.ts")).toBe(false);
    const all = stateFilePaths("C:\\Work\\Repo", undefined, false, path.win32);
    expect(all.includes("C:/work/repo2/src/saver.ts")).toBe(false);
    expect(all.includes("D:/work/repo/src/saver.ts")).toBe(false);
    expect(all.includes("C:\\work\\repo\\node_modules\\lib\\src.ts")).toBe(false);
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
    expect(result.counts.stuck).toBe(result.tokens.flatMap((t) => t.findings).filter((f) => f.stuck).length);
  });

  it("Rule B: reports the flags still set after cancellation, including rejected and skipped work", async () => {
    const fail = () => Promise.reject(new Error("offline"));
    async function* stream() {
      yield await fail();
    }
    const pending = [resume.request(fail), resume.consume(stream()), resume.always(fail)];
    resume.schedule(false);
    resume.capture();
    resume.oldValue();
    resume.cancel();
    expect((await Promise.allSettled(pending)).map((r) => r.status)).toEqual(["rejected", "rejected", "rejected"]);
    const actual = Object.entries(resume.flags()).filter(([, set]) => set).map(([key]) => key);
    expect(actual).toEqual(["rejected", "iterating", "skipped", "unrelated", "post"]);
    const findings = result.tokens.filter((t) => t.file.endsWith("/resume.ts")).flatMap((t) => t.findings);
    expect(findings.filter((f) => f.stuck && f.missing.some((m) => m.name === "cancel")).map((f) => f.slot).sort()).toEqual(actual.sort());
  });

  it("Rule B: a stale exit that leaves before the flag is cleared keeps it on", async () => {
    const loader = new Loader();
    const send = async () => {};
    const pending = [loader.load(send, send), loader.save(send), loader.sync(send)];
    loader.cancel();
    loader.close();
    await Promise.all(pending);
    expect([loader.loading, loader.saving, loader.syncing]).toEqual([true, true, false]);
    const findings = result.tokens.filter((t) => t.file === "src/review/stale-exits.ts").flatMap((t) => t.findings);
    expect(findings.map((f) => [f.slot, f.writer.name, f.stuck, f.missing.map((m) => m.name)])).toEqual([
      ["this.loading", "load", true, ["cancel"]],
      ["this.saving", "save", true, ["cancel"]],
    ]);
  });

  it("Rule B: every way out counts: fall-through, a return after the next await, a compound test, a later set; a finally that clears does", () => {
    const token = result.tokens.find((t) => t.file === "src/review/flow.ts");
    expect(token?.findings.map((f) => [f.slot, f.writer.name, f.stuck, f.missing.some((m) => m.name === "stop")])).toEqual([
      ["a", "fallsThrough", true, true],
      ["b", "afterAwait", true, true],
      ["c", "compound", true, true],
      ["d", "setAgain", true, true],
    ]);
  });

  it("Rule B: a rejected await, a conditional clear, a second bump, a return before the cleanup callback, a switch or labeled break; a flag set after its guard is not stuck", () => {
    const token = result.tokens.find((t) => t.file === "src/review/flow-more.ts");
    expect(token?.findings.map((f) => [f.slot, f.writer.name, f.stuck])).toEqual([
      ["f1", "rejected", true],
      ["f2", "maybeClear", true],
      ["f3", "rebump", true],
      ["f4", "beforeHandoff", true],
      ["f5", "switchBreak", true],
      ["f6", "handedOn", true],
      ["f7", "outerBreak", true],
      ["f8", "setAfter", false],
    ]);
  });

  it("Rule B: a base class's bump supersedes its subclass's work on the same object", () => {
    const token = result.tokens.find((t) => t.file === "src/review/subclass.ts");
    expect(token?.findings.map((f) => [f.slot, f.writer.name, f.stuck, f.missing.map((m) => m.name)])).toEqual([["this.busy", "run", true, ["cancel"]]]);
  });

  it("Rule B: two instances of one class are two objects", () => {
    const token = result.tokens.find((t) => t.file === "src/review/instances.ts");
    expect(token?.bumpers.map((b) => b.name)).toEqual(["cancelPanel"]);
    expect(token?.findings.map((f) => [f.slot, f.writer.name, f.stuck])).toEqual([["this.busy", "work", true]]);
  });

  it("Rule A: a namespace member's alias keeps its fields apart, and an alias that names itself does not stop the run", () => {
    const panel = result.clusters.find((c) => c.file === "src/review/ns-state.ts");
    expect(panel?.slots).toEqual(["panel.open", "panel.pinned", "panel.width"]);
    expect(result.files).toContain("src/review/unfinished.ts");
  });

  it("Rule B: a writer that bumps its own token is checked, and is not in its own missing list", async () => {
    const pending = refresh(async () => []);
    abort();
    await pending;
    expect(isFetching()).toBe(true);
    const token = result.tokens.find((t) => t.file === "src/review/self-bump.ts");
    const stuck = token?.findings.filter((f) => f.stuck) ?? [];
    expect(stuck.map((f) => [f.slot, f.writer.name, f.missing.map((m) => m.name)])).toEqual([["fetching", "refresh", ["abort"]]]);
  });

  it("Rule B: a fresh instance's token and a comparison inside a callback are not guards", () => {
    expect(result.tokens.filter((t) => t.file === "src/review/receivers.ts")).toEqual([]);
  });

  it("Rule A: a local const alias writes the object it copies", () => {
    const panel = result.clusters.find((c) => c.file === "src/review/alias-panel.ts");
    expect(panel?.slots).toEqual(["panel.open", "panel.pinned", "panel.width"]);
    expect(panel?.writers.map((w) => w.name).sort()).toEqual(["hide", "pin", "show"]);
  });

  it("binds aliases before reassignment and folds nested fields through their original receiver", () => {
    const cluster = result.clusters.find((c) => c.file.endsWith("/snapshot-alias.ts"));
    expect(cluster?.slots).toEqual(["first.a", "first.b", "first.c", "this.inner", "this.ready", "this.size"]);
    expect(cluster?.writers.map((w) => w.name).sort()).toEqual(["direct", "indirect", "writeFirst", "writeSaved"]);
  });

  it("checks each cancellation against the same instance at runtime", async () => {
    const missing = [];
    for (const cancel of [panel.external, panel.viaParameter, panel.viaHelper, panel.wrongReceiver, panel.shadow, panel.conditional]) {
      const pending = panel.start();
      cancel();
      await pending;
      if (panel.isBusy()) missing.push(cancel === panel.viaParameter ? "cancel" : cancel.name);
    }
    const abort = panel.makeAbort();
    const pending = panel.start();
    abort();
    await pending;
    if (panel.isBusy()) missing.push("makeAbort");
    expect(missing).toEqual(["cancel", "wrongReceiver", "shadow", "conditional", "makeAbort"]);
    const findings = result.tokens.filter((t) => t.file.endsWith("/call-receivers.ts")).flatMap((t) => t.findings);
    expect(findings.filter((f) => f.stuck).flatMap((f) => f.missing.map((b) => b.name)).sort()).toEqual(missing.sort());
  });

  it("Rule C: draftably's file session sets status to 6 values from 7 functions", () => {
    const session = result.statuses.find((s) => s.file === "src/state/file-session.ts");
    expect([session?.cell, session?.values.length, session?.writers]).toEqual(["status", 6, 7]);
  });

  it("Rule C: top-level code in another file is a writer at its own file and line", () => {
    const phase = result.statuses.find((s) => s.file === "src/review/connection.ts");
    expect(phase?.values.find((v) => v.value === "booting")?.writers).toEqual([{ name: "<module>", line: 3, file: "src/review/boot.ts" }]);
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

  it("Rule D: reports each write marked @late in the fixtures, and no other", () => {
    for (const file of ["src/review/late-solid.tsx", "src/review/late-react.tsx"]) {
      const marked = fs.readFileSync(path.join(root, file), "utf8").split("\n").flatMap((text, i) => (text.includes("// @late") ? [i + 1] : []));
      expect(marked.length).toBeGreaterThan(3);
      expect(result.lateAnswers.filter((x) => x.file === file).flatMap((x) => x.lines).sort((a, b) => a - b), file).toEqual(marked);
    }
    expect(result.lateAnswers.filter((x) => x.checked).map((x) => x.slot)).toEqual(["b", "problem"]);
  });
});
