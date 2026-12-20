import { describe, expect, it } from "vitest";
import { metricIsNA, treemapRampPosition } from "./colors";

describe("treemapRampPosition", () => {
  const pos = (metricId: string, metrics: Record<string, number>) => treemapRampPosition(metricId, metrics);

  it("puts a metric's catalog midpoint at 0.5", () => {
    expect(pos("complexity", { complexity: 10 })).toBe(0.5);
  });

  it("spreads LOC across the scale instead of saturating at 50", () => {
    expect(pos("loc", { loc: 0 })).toBe(0);
    expect(pos("loc", { loc: 100 })).toBe(0.25);
    expect(pos("loc", { loc: 200 })).toBe(0.5);
    expect(pos("loc", { loc: 800 })).toBe(1);
    expect(pos("loc", { loc: 60 })).toBeLessThan(1);
  });

  it("reads scopes, which have no file count, by their own LOC", () => {
    expect(pos("loc", { loc: 200, file_count: 0 })).toBe(0.5);
  });

  it("reads a folder by its average file, not its summed LOC", () => {
    expect(pos("loc", { loc: 2000, file_count: 10 })).toBe(pos("loc", { loc: 200, file_count: 1 }));
    expect(pos("loc", { loc: 20_000, file_count: 40 })).toBeLessThan(1);
  });

  it("scales file size in bytes the same way", () => {
    expect(pos("file_size", { file_size: 10_000 })).toBe(0.5);
    expect(pos("file_size", { file_size: 100_000, file_count: 10 })).toBe(0.5);
    expect(pos("file_size", { file_size: 1_000 })).toBeLessThan(1);
  });

  it("gives component metrics and comment noise their own range", () => {
    expect(pos("component_loc", { component_loc: 150 })).toBe(0.5);
    expect(pos("component_hook_count", { component_hook_count: 5 })).toBe(0.5);
    expect(pos("comment_noise", { comment_noise: 1 })).toBe(0.5);
  });
});

describe("metricIsNA", () => {
  it("tells a missing value from a measured 0", () => {
    expect(metricIsNA("loc", { loc: 0 })).toBe(false);
    expect(metricIsNA("loc", { loc: null })).toBe(true);
    expect(metricIsNA("loc", {})).toBe(true);
    expect(metricIsNA("loc", undefined)).toBe(true);
  });
});
