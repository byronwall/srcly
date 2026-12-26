import { describe, expect, it } from "vitest";
import { nameScanRoot, summarizeScope, topWitness } from "./explorerScope";

describe("nameScanRoot", () => {
  it("names the scan root after its folder", () => {
    expect(nameScanRoot({ name: "root", path: "/Users/me/Projects/srcly" }).name).toBe("srcly");
    expect(nameScanRoot({ name: "root", path: "C:\\code\\app\\" }).name).toBe("app");
  });

  it("leaves other names, a bare filesystem root, and no tree alone", () => {
    expect(nameScanRoot({ name: "client", path: "/r/client" }).name).toBe("client");
    expect(nameScanRoot({ name: "root", path: "/" }).name).toBe("root");
    expect(nameScanRoot(null)).toBeNull();
  });
});

describe("topWitness", () => {
  it("comes from the worst file still in the scope, not from the folder's unfiltered max (#1095)", () => {
    const witness = (file: string) => ({ path: `/r/${file}::f`, name: "f", start_line: 1, end_line: 2 });
    const file = (name: string, complexity: number) => ({ name, path: `/r/${name}`, type: "file", metrics: { complexity, complexity_witness: witness(name) } });
    // `big.ts` is filtered out; the folder's metrics still name it.
    const folder = { name: "r", path: "/r", type: "folder", children: [file("small.ts", 3)], metrics: { complexity: 40, complexity_witness: witness("big.ts") } };
    const summary = summarizeScope(folder, { id: "complexity" } as any);
    expect(topWitness(summary, "complexity")?.path).toBe("/r/small.ts::f");
  });
});
