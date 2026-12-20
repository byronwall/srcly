import { describe, expect, it } from "vitest";
import { parseLocation, toSearch } from "../navigation/location";
import { CALM_FILL, lensCutoffs, tileLook } from "./colors";
import { SIGNAL_FILL } from "../viz/signal/cutoffs";
import { folderLabel } from "./labels";
import { bandRect, flooredWeights, layoutEdits, MIN_TILE_AREA, MIN_TILE_SIDE } from "./layout";
import touched from "./fixture.json";
import net from "./fixture.net.json";
import type { ChangeLensPayload, LensChunk } from "./types";
import { DEFAULT_LENS, parseLens, serializeLens, type LensState } from "./urlState";

const chunk = (over: Partial<LensChunk>): LensChunk => ({
  id: "a.ts::f",
  path: "a.ts",
  kind: "function",
  name: "f",
  startLine: 1,
  endLine: 9,
  status: "modified",
  match: "exact",
  added: 1,
  deleted: 0,
  netAdded: 1,
  netDeleted: 0,
  touches: [],
  firstTouched: null,
  lastTouched: null,
  metrics: { complexity: { before: 4, after: 9 } },
  measured: true,
  buckets: [],
  fileClass: "code",
  hunks: [],
  ...over,
});

const area = (r: { x0: number; y0: number; x1: number; y1: number }) => (r.x1 - r.x0) * (r.y1 - r.y0);

describe("only-edits packing", () => {
  it("raises small values to one floor and leaves large ones alone", () => {
    const w = flooredWeights([1, 1, 2000], 100_000, 1_000);
    expect(w[2]).toBe(2000);
    expect(w[0]).toBe(w[1]);
    // The floor is 1% of the total it helps make: 2000 / 98.
    expect(w[0]).toBeCloseTo(2000 / 98, 3);
  });

  it("gives every weight the same share when the floors do not all fit", () => {
    expect(flooredWeights([1, 5, 400], 3_000, 1_500)).toEqual([400, 400, 400]);
  });

  it("keeps a one-line edit clickable beside a 2,000-line one, in the same file", () => {
    const big = chunk({ id: "src/worker.ts::retryJob", path: "src/worker.ts", name: "retryJob", added: 1500, deleted: 500 });
    const small = chunk({ id: "src/worker.ts::parseArgs", path: "src/worker.ts", name: "parseArgs", added: 1, deleted: 0 });
    const other = chunk({ id: "docs/a.md::## Use", path: "docs/a.md", name: "## Use", added: 1, deleted: 1 });
    const layout = layoutEdits([big, small, other], { width: 1000, height: 600 });
    const tile = (id: string) => layout.chunks.find((t) => t.chunk.id === id)!;
    for (const t of layout.chunks) {
      expect(area(t.rect)).toBeGreaterThan(MIN_TILE_AREA * 0.6);
      expect(Math.min(t.rect.x1 - t.rect.x0, t.rect.y1 - t.rect.y0)).toBeGreaterThanOrEqual(MIN_TILE_SIDE);
    }
    expect(area(tile(big.id).rect)).toBeGreaterThan(area(tile(small.id).rect) * 20);
    expect(layout.groups.map((g) => `${g.kind}:${g.path}`).sort()).toEqual(["file:docs/a.md", "file:src/worker.ts", "folder:docs", "folder:src"]);
  });

  it("collapses a group in place and zooms to a scope", () => {
    const chunks = (touched as ChangeLensPayload).chunks;
    const size = { width: 1200, height: 700 };
    const open = layoutEdits(chunks, size);
    const folded = layoutEdits(chunks, size, "", new Set(["src/worker.ts"]));
    const rect = (l: typeof open, path: string) => l.groups.find((g) => g.path === path)!.rect;
    expect(rect(folded, "src/worker.ts")).toEqual(rect(open, "src/worker.ts"));
    expect(rect(folded, "config")).toEqual(rect(open, "config"));
    expect(folded.chunks.some((t) => t.chunk.path === "src/worker.ts")).toBe(false);
    expect(folded.groups.find((g) => g.path === "src/worker.ts")!.chunkIds.length).toBe(4);

    const zoomed = layoutEdits(chunks, size, "src/util");
    expect(new Set(zoomed.chunks.map((t) => t.chunk.path))).toEqual(new Set(["src/util/text.ts"]));
  });

  it("places a band by its lines and keeps a one-line band visible", () => {
    const tile = { x0: 0, y0: 0, x1: 100, y1: 204 };
    expect(bandRect(tile, 101, 150, 200)).toEqual({ x0: 2, y0: 102, x1: 98, y1: 152 });
    const thin = bandRect(tile, 2000, 2000, 2000);
    expect(thin.y1 - thin.y0).toBe(4);
    expect(thin.y1).toBe(202);
  });
});

describe("folder labels", () => {
  it("reads like `5 edited / 43 files · mostly tests`", () => {
    expect(folderLabel({ edited: 5, total: 43, classes: ["test", "test", "test", "code", "docs"] })).toBe("5 edited / 43 files · mostly tests");
  });
  it("names no class for code, or without a majority", () => {
    expect(folderLabel({ edited: 3, total: 60, classes: ["code", "code", "test"] })).toBe("3 edited / 60 files");
    expect(folderLabel({ edited: 2, total: 9, classes: ["test", "docs"] })).toBe("2 edited / 9 files");
  });
  it("leaves the total out when the scan does not know it", () => {
    expect(folderLabel({ edited: 1, total: null, classes: ["config"] })).toBe("1 edited · mostly config");
    expect(folderLabel({ edited: 1, total: 1, classes: ["code"] })).toBe("1 edited / 1 file");
  });
});

describe("URL state", () => {
  const state: LensState = { ...DEFAULT_LENS, window: "custom", mode: "net", layout: "repo", commit: "WORKTREE", chunk: "src/a b.ts::Foo.bar", base: "main", head: "feat/x", since: "2026-11-19T00:00:00.000Z", until: "", metric: "loc", color: "now" };

  it("survives the trip through the location's query string", () => {
    const search = toSearch({ repo: "/r", at: "src", view: "changes", changes: serializeLens(state) }, "?compare=a..b");
    const loc = parseLocation(search);
    expect(loc.view).toBe("changes");
    expect(parseLens(loc.changes)).toEqual(state);
    expect(new URLSearchParams(search).get("compare")).toBe("a..b");
  });

  it("keeps the changed-path receipt and selected source side across URL round trips", () => {
    const receipt: LensState = { ...state, chunk: null, changedPaths: true, changedPath: "scope/model.with spaces.json", pathSide: "base", pathLine: 42, committedOnly: true };
    const href = toSearch({ repo: "/r/scope", at: "config", view: "changes", changes: serializeLens(receipt) }, "?compare=a..b");
    const loc = parseLocation(href);
    expect(loc.at).toBe("config");
    expect(parseLens(loc.changes)).toEqual(receipt);
    expect(new URLSearchParams(href).get("cpath")).toBe("scope/model.with spaces.json");
  });

  it("keeps the default view a bare URL and drops its parameters in other views", () => {
    expect(serializeLens(DEFAULT_LENS)).toBe("");
    expect(parseLens(undefined)).toEqual(DEFAULT_LENS);
    expect(toSearch({ repo: "/r", at: "", view: "treemap", changes: serializeLens(state) }, "?cw=7d&cs=x")).toBe("?repo=%2Fr");
  });

  it("ignores custom refs outside a custom window, and unknown values", () => {
    expect(parseLens("cw=7d&cbase=main&cm=sideways&cl=grid&clens=sideways")).toEqual({ ...DEFAULT_LENS, window: "7d" });
  });
});

describe("tile state under a lens", () => {
  const delta = { metric: "complexity", color: "delta" } as const;
  const now = { metric: "complexity", color: "now" } as const;

  it("colors a modified chunk by its value or its change", () => {
    expect(tileLook(chunk({}), delta)).toMatchObject({ state: "value", value: 5 });
    expect(tileLook(chunk({}), now)).toMatchObject({ state: "value", value: 9 });
    // A pure rename is a move with no change, not an improvement.
    expect(tileLook(chunk({ status: "moved", match: "renamed-file", metrics: { complexity: { before: 5, after: 5 } } }), delta)).toMatchObject({ state: "moved", value: 0 });
  });

  it("reads an added chunk's value at head as a rise from nothing in a delta lens", () => {
    const added = chunk({ status: "added", match: "none", metrics: { complexity: { before: null, after: 12 } } });
    expect(tileLook(added, delta)).toMatchObject({ state: "added", value: 12 });
    expect(tileLook(added, now)).toMatchObject({ state: "added", value: 12 });
  });

  it("colors only the notable rises; a fall of any size stays calm", () => {
    const small = Array.from({ length: 40 }, (_, i) => chunk({ id: `s${i}`, metrics: { complexity: { before: 4, after: 5 } } }));
    const rose = chunk({ id: "rose", metrics: { complexity: { before: 3, after: 23 } } });
    const fell = chunk({ id: "fell", metrics: { complexity: { before: 30, after: 2 } } });
    const added = chunk({ id: "new", status: "added", match: "none", metrics: { complexity: { before: null, after: 15 } } });
    const all = [...small, rose, fell, added];
    const cutoffs = lensCutoffs(all, delta);
    expect(tileLook(rose, delta, cutoffs).fill).toBe(SIGNAL_FILL.red);
    expect([SIGNAL_FILL.red, SIGNAL_FILL.yellow]).toContain(tileLook(added, delta, cutoffs).fill);
    expect(tileLook(fell, delta, cutoffs)).toMatchObject({ fill: CALM_FILL, value: -28 });
    expect(tileLook(small[0], delta, cutoffs).fill).toBe(CALM_FILL);
    // Nothing rose past the floor: no color at all.
    const quiet = lensCutoffs([...small, fell], delta);
    expect([...small, fell].every((c) => tileLook(c, delta, quiet).fill === CALM_FILL)).toBe(true);
  });

  it("never draws a missing value as a number", () => {
    const cases = [
      chunk({ measured: false, metrics: {}, naReason: "config" }),
      chunk({ metrics: { loc: { before: 3, after: 4 } } }), // measured, but not for this metric
      chunk({ match: "uncertain", metrics: { complexity: { before: null, after: 4 } } }),
    ];
    for (const c of cases) expect(tileLook(c, delta)).toMatchObject({ state: "not-measured", value: null });
    expect(tileLook(chunk({ status: "deleted", metrics: { complexity: { before: 4, after: null } } }), now)).toMatchObject({ state: "deleted", value: null });
    expect(tileLook(chunk({ status: "reverted", metrics: { complexity: { before: 2, after: 2 } } }), delta)).toMatchObject({ state: "reverted", value: null });
  });
});

describe("the server's payload for the acceptance repo", () => {
  const t = touched as ChangeLensPayload;
  const n = net as ChangeLensPayload;

  it("keeps reverted work in touched mode only", () => {
    expect(t.chunks.filter((c) => c.status === "reverted").map((c) => c.id)).toEqual(["src/scheduler.ts::pickNext"]);
    expect(n.chunks.some((c) => c.id === "src/scheduler.ts::pickNext")).toBe(false);
    expect(n.chunks.every((c) => c.touches.length === 0)).toBe(true);
  });

  it("draws the pure rename as a move with no change, and the config hunk as not measured", () => {
    const rename = t.chunks.find((c) => c.id === "src/util/text.ts")!;
    expect(tileLook(rename, { metric: "complexity", color: "delta" })).toMatchObject({ state: "moved", value: 0 });
    const config = t.chunks.find((c) => c.path === "config/settings.yaml")!;
    expect(tileLook(config, { metric: "complexity", color: "now" })).toMatchObject({ state: "not-measured", value: null });
  });
});
