import { describe, expect, it } from "vitest";
import { autoExpandPaths, flattenExplorerTree, getVirtualTreeRange } from "./explorerTree";

describe("flattenExplorerTree", () => {
  it("sorts folders first and reveals descendants only when expanded", () => {
    const tree = {
      name: "root",
      path: "/root",
      type: "folder",
      children: [
        { name: "z.ts", path: "/root/z.ts", type: "file" },
        {
          name: "src",
          path: "/root/src",
          type: "folder",
          children: [{ name: "a.ts", path: "/root/src/a.ts", type: "file" }],
        },
      ],
    };

    const collapsed = flattenExplorerTree(tree, {
      isExpanded: (node) => node.path === "/root",
      getValue: (node) => node.name,
      direction: "asc",
    });
    expect(collapsed.map((row) => row.node.name)).toEqual(["root", "src", "z.ts"]);

    const expanded = flattenExplorerTree(tree, {
      isExpanded: () => true,
      getValue: (node) => node.name,
      direction: "desc",
    });
    expect(expanded.map((row) => row.node.name)).toEqual(["root", "src", "a.ts", "z.ts"]);

    const rootless = flattenExplorerTree(tree, {
      isExpanded: () => true,
      getValue: (node) => node.name,
      direction: "asc",
      includeRoot: false,
    });
    expect(rootless.map((row) => [row.node.name, row.depth, row.parent?.name])).toEqual([
      ["src", 0, "root"],
      ["a.ts", 1, "src"],
      ["z.ts", 0, "root"],
    ]);
  });

  it("keeps a childless root as its only row when the root is hidden", () => {
    const rows = flattenExplorerTree(
      { name: "a.ts", path: "/a.ts", type: "file" },
      { isExpanded: () => true, getValue: (node) => node.name, direction: "asc", includeRoot: false }
    );
    expect(rows.map((row) => row.node.name)).toEqual(["a.ts"]);
  });
});

describe("getVirtualTreeRange", () => {
  it("keeps a bounded window and spacer sizes around the viewport", () => {
    expect(getVirtualTreeRange(320, 160, 100, 32, 2)).toEqual({
      start: 8,
      end: 17,
      top: 256,
      bottom: 2656,
    });
  });

  it("keeps the remaining rows visible when filtering shrinks the list", () => {
    expect(getVirtualTreeRange(3200, 400, 5)).toEqual({
      end: 5,
      start: 0,
      top: 0,
      bottom: 0,
    });
  });
});

describe("autoExpandPaths", () => {
  const folder = (name: string, loc: number, children: any[]) => ({ name, path: `/${name}`, type: "folder", metrics: { loc }, children });
  const file = (name: string) => ({ name, path: `/${name}`, type: "file" });

  it("opens the largest folders first while rows fit the budget", () => {
    const big = folder("big", 100, [file("b1"), file("b2"), file("b3")]);
    const small = folder("small", 5, [file("s1"), file("s2")]);
    const root = folder("root", 105, [big, small]);
    expect([...autoExpandPaths(root, 5)]).toEqual(["/root", "/big"]);
    expect([...autoExpandPaths(root, 10)].sort()).toEqual(["/big", "/root", "/small"]);
    expect([...autoExpandPaths(root, 2)]).toEqual(["/root"]);
    // "big" doesn't fit, so "small" stays closed too rather than opening out of order.
    expect([...autoExpandPaths(root, 4)]).toEqual(["/root"]);
  });
});

describe("flattenExplorerTree groupRepeats", () => {
  it("folds three or more same-named scopes into one summary row and keeps them reachable", () => {
    const leaf = (name: string, i: number, loc: number) => ({ name, path: `/r/a.ts::fn::${name}#${i}`, type: "function", metrics: { loc, complexity: i } });
    const fn = {
      name: "fn",
      path: "/r/a.ts::fn",
      type: "function",
      children: [
        { name: "(body)", path: "/r/a.ts::fn::(body)", type: "function_body" },
        leaf("object", 1, 2),
        leaf("object", 2, 3),
        leaf("object", 3, 4),
        leaf("helper", 9, 10),
        leaf("map(ƒ)", 1, 1),
        leaf("map(ƒ)", 2, 1),
      ],
    };
    const opts = { getValue: (n: { name: string }) => n.name, direction: "asc" as const, includeRoot: false, groupRepeats: true };
    const collapsed = flattenExplorerTree(fn, { ...opts, isExpanded: () => false });
    expect(collapsed.map((r) => `${r.node.type}:${r.node.name}`)).toEqual([
      "function_body:(body)",
      "function:helper",
      "function:map(ƒ)",
      "function:map(ƒ)",
      "group:object",
    ]);
    const group = collapsed[4].node as unknown as { children: unknown[]; metrics: Record<string, number>; path: string };
    expect(group.children).toHaveLength(3);
    expect(group.metrics).toEqual({ loc: 9, complexity: 3 });

    const open = flattenExplorerTree(fn, { ...opts, isExpanded: (n) => n.path === group.path });
    expect(open.slice(4).map((r) => [r.node.path, r.depth])).toEqual([
      [group.path, 0],
      ["/r/a.ts::fn::object#1", 1],
      ["/r/a.ts::fn::object#2", 1],
      ["/r/a.ts::fn::object#3", 1],
    ]);
  });
});
