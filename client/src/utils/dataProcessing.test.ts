import { describe, expect, it } from "vitest";
import { filterData, filterTree, findTreeNodeByPath } from "./dataProcessing";

const tree = {
  name: "repo",
  path: "/repo",
  type: "folder",
  children: [
    {
      name: "src",
      path: "/repo/src",
      type: "folder",
      children: [
        { name: "App.tsx", path: "/repo/src/App.tsx", type: "file" },
        { name: "Other.tsx", path: "/repo/src/Other.tsx", type: "file" },
      ],
    },
    { name: "empty", path: "/repo/empty", type: "folder", children: [] },
  ],
};

describe("filterTree", () => {
  it("combines search and exclusions without changing the source tree", () => {
    const result = filterTree(tree, "App", ["/repo/src/Other.tsx"]);
    expect(result.children[0].children.map((node: any) => node.name)).toEqual([
      "App.tsx",
    ]);
    expect(tree.children[0].children).toHaveLength(2);
    expect(findTreeNodeByPath(result, "/repo/src/App.tsx")?.name).toBe("App.tsx");
    expect(findTreeNodeByPath(result, "/repo/src/Other.tsx")).toBeNull();
  });

  it("retains empty folders for exclusions and reuses unchanged branches", () => {
    const result = filterTree(tree, "", ["/repo/src/App.tsx", "/repo/src/Other.tsx"]);
    expect(result.children.map((node: any) => node.name)).toEqual(["src", "empty"]);
    expect(result.children[1]).toBe(tree.children[1]);
    expect(result.children[0].children).toEqual([]);
    expect(tree.children[0].children).toHaveLength(2);
  });

  it("returns the original tree when no filter is active", () => {
    expect(filterTree(tree, "")).toBe(tree);
  });
});

describe("filterData", () => {
  const fn = (name: string, loc: number) => ({ name, path: `/r/a.ts::${name}`, type: "function", metrics: { loc } });
  const root = { name: "run", path: "/r/a.ts::run", type: "function", metrics: { loc: 30 }, children: [fn("a", 10), fn("b", 5)] };

  it("hides only the excluded scopes under a function or a file, as the sidebar does (#1097)", () => {
    const out = filterData(root, { excludedPaths: ["/r/a.ts::a"] });
    expect(out.children.map((c: any) => c.name)).toEqual(["b"]);
    expect(out.metrics.loc).toBe(20);
    expect(root.metrics.loc).toBe(30);
    expect(filterData(root, { excludedPaths: ["/elsewhere"] })).toBe(root);
    const file = { name: "a.ts", path: "/r/a.ts", type: "file", metrics: { loc: 40 }, children: [root] };
    const folder = { name: "r", path: "/r", type: "folder", metrics: { loc: 40 }, children: [file] };
    const inFile = filterData(folder, { excludedPaths: ["/r/a.ts::a"] }).children[0];
    expect(inFile.metrics.loc).toBe(30);
    expect(findTreeNodeByPath(inFile, "/r/a.ts::a")).toBeNull();
  });
});
