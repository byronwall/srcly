import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { propertyTargetsOp } from "../../src/srcly/ops/property-targets";
import { createEngineSession } from "../../src/srcly/session";
import { chooseTypescript } from "../../src/srcly/typescript-choice";

// The fixture states its claims in comments on the line above each function
// (examples/property-targets/README.md): `@property <shape> [partner=<name>]`,
// `@excluded <shape> <effect|frontier>`, `@no-property`. Targets and
// exclusions are exhaustive: one the op reports with no claim fails.
const root = fileURLToPath(new URL("../../examples/property-targets", import.meta.url));

type Claim = { file: string; name: string; kind: "property" | "excluded" | "none"; shape?: string; partner?: string; why?: string };

function claims(): Claim[] {
  const out: Claim[] = [];
  const walk = (dir: string) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.name.endsWith(".ts")) {
        const file = path.relative(root, full).split(path.sep).join("/");
        const lines = fs.readFileSync(full, "utf8").split("\n");
        lines.forEach((line, index) => {
          const claim = /^\s*\/\/ @(property|excluded|no-property)\b(.*)$/.exec(line);
          if (!claim) return;
          const name = /(?:function|const)\s+(\w+)/.exec(lines[index + 1] ?? "")?.[1];
          if (!name) throw new Error(`${file}:${index + 1}: a claim must sit on the line above a function`);
          const words = claim[2]!.trim().split(/\s+/);
          if (claim[1] === "no-property") out.push({ file, name, kind: "none" });
          else if (claim[1] === "excluded") out.push({ file, name, kind: "excluded", shape: words[0], why: words[1] });
          else out.push({ file, name, kind: "property", shape: words[0], partner: words.find((w) => w.startsWith("partner="))?.slice("partner=".length) });
        });
      }
    }
  };
  walk(root);
  return out;
}

describe("propertyTargets on the annotated fixture", () => {
  // No `src/`: the server's engine reads the whole root, as here.
  const session = createEngineSession({ root, source: root, tsconfig: null, typescriptFrom: chooseTypescript(root, root).from });
  const result = propertyTargetsOp(session, {});
  const all = claims();

  it("finds every claimed target and no other", () => {
    const expected = all.filter((c) => c.kind === "property").map((c) => `${c.file} ${c.name} ${c.shape} ${c.partner ?? "-"}`).sort();
    const actual = result.targets.map((t) => `${t.file} ${t.name} ${t.shape} ${t.partner?.name ?? "-"}`).sort();
    expect(actual).toEqual(expected);
  });

  it("excludes every claimed impure shape for the claimed reason, and no other", () => {
    const expected = all.filter((c) => c.kind === "excluded").map((c) => `${c.file} ${c.name} ${c.shape} ${c.why}`).sort();
    const actual = result.excluded.map((e) => `${e.file} ${e.name} ${e.shape} ${e.why}`).sort();
    expect(actual).toEqual(expected);
  });

  it("gives a near miss no shape", () => {
    const near = all.filter((c) => c.kind === "none").map((c) => c.name);
    expect(near.length).toBeGreaterThan(5);
    const shaped = new Set([...result.targets.flatMap((t) => [t.name, t.partner?.name]), ...result.excluded.map((e) => e.name)]);
    expect(near.filter((name) => shaped.has(name))).toEqual([]);
  });

  it("names what a finding needs: evidence, nullable comparators, the span", () => {
    const keys = result.targets.find((t) => t.name === "compareKeys")!;
    expect(keys).toMatchObject({ nullable: true, evidence: expect.stringMatching(/^passed to `\.sort` at app\/sorting\.ts:\d+$/) });
    expect(result.targets.find((t) => t.name === "byName")!.evidence).toMatch(/^called by `compareRows`, which is passed to `\.toSorted`/);
    const title = result.targets.find((t) => t.name === "parseTitle")!;
    expect(title.partner).toMatchObject({ name: "formatTitle", file: "app/title.ts" });
    // The encoder takes the decoded value's fields one by one; the other pair takes the value.
    expect(title.call).toBe("formatTitle(p.description, p.tags)");
    expect(result.targets.find((t) => t.name === "decodeRange")!.call).toBe("encodeRange(p)");
    expect(title.endLine).toBeGreaterThan(title.line);
    expect(result.files).toContain("scripts/cli.ts");
  });

  it("pairs an inverse by its types, and lists the code that uses each target", () => {
    expect(result.targets.find((t) => t.name === "parseNotes")).toMatchObject({ shape: "round-trip", partner: { name: "render" }, call: "render(p)" });
    expect(result.targets.find((t) => t.name === "collapseBlankLines")!.callers).toEqual([{ name: "renderNote", file: "app/use.ts", line: 7, depth: 1 }]);
    // Both halves count: `editTitle` calls each half of the title pair.
    expect(result.targets.find((t) => t.name === "parseTitle")!.callers.map((c) => c.name)).toEqual(["editTitle"]);
    expect(result.targets.find((t) => t.name === "parseUnused")!.callers).toEqual([]);
    // A depth-2 caller names the depth-1 caller it goes through.
    expect(result.targets.find((t) => t.name === "parseDuration")!.callers).toEqual([
      { name: "minutes", file: "app/use.ts", line: 17, depth: 1 },
      { name: "seconds", file: "app/use.ts", line: 19, depth: 2, via: "app/use.ts:17" },
    ]);
  });
});
