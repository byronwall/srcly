import { describe, expect, it } from "vitest";
import { naLegendLabel } from "./dataflowNa";

const file = (reason?: string) => ({ metrics: { na_reasons: reason ? { dataflow_dropped_promises: reason } : null } });
const id = "dataflow_dropped_promises";

describe("data-flow N/A legend", () => {
  it("says calculating while a check runs, even beside files with no reason", () => {
    const root = { children: [file(), file("Calculating: the data-flow check is running")] };
    expect(naLegendLabel(id, root)).toBe("N/A · calculating");
  });
  it("tells to run the check only when files are not checked", () => {
    expect(naLegendLabel(id, { children: [file(), file("Not checked yet: run the data-flow check")] })).toContain("run the data-flow check");
  });
  it("is plain N/A for files the check does not cover", () => {
    expect(naLegendLabel(id, { children: [file(), file()] })).toBe("N/A");
    expect(naLegendLabel(id, { children: [file("No JSX in this file")] })).toBe("N/A");
  });
});
