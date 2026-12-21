import { describe, expect, it } from "vitest";
import type { FileExportsResult, RoutesResult } from "../../../dataflow/contract.generated";
import type { FlowMap } from "../../../symbols/contract";
import { filterStarts, startPoints } from "./startPoints";

const routes = [{ key: "r1", pathPattern: "/users/:id", file: "routes/users.tsx" }] as RoutesResult["routes"];
const flows = {
  flows: [
    { name: "zeta", file: "b.ts", line: 3, functions: 2 },
    { name: "alpha", file: "a.ts", line: 9, functions: 40 },
  ],
} as FlowMap;
const ex = (traceable: boolean) => ({ traceable });
const exportsResult = {
  files: [
    { file: "small.ts", exports: [ex(true)] },
    { file: "types.ts", exports: [ex(false)] },
    { file: "big.ts", exports: [ex(true), ex(true), ex(false)] },
  ],
} as unknown as FileExportsResult;

describe("start points", () => {
  it("keeps the server's order for routes and entries, and ranks files by traceable exports", () => {
    const s = startPoints(routes, flows, exportsResult);
    expect(s.routes.map((r) => (r as { label: string }).label)).toEqual(["/users/:id"]);
    expect(s.entries.map((e) => (e as { name: string }).name)).toEqual(["zeta", "alpha"]);
    expect(s.files).toEqual([
      { kind: "file", file: "big.ts", exports: 2 },
      { kind: "file", file: "small.ts", exports: 1 },
    ]);
  });
  it("is empty while nothing has loaded", () => {
    expect(startPoints(undefined, undefined, undefined)).toEqual({ routes: [], entries: [], files: [] });
  });
  it("filters on name or file, every word, keeping order", () => {
    const all = startPoints(routes, flows, exportsResult).entries;
    expect(filterStarts(all, "").length).toBe(2);
    expect(filterStarts(all, "A.TS ALP").map((s) => (s as { name: string }).name)).toEqual(["alpha"]);
    expect(filterStarts(all, "nothing")).toEqual([]);
  });
});
