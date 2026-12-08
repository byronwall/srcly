// @property idempotent @finding
export function normalizeSpaces(text: string): string {
  let out = "";
  let space = false;
  for (const char of text) {
    if (char === " " || char === "\t" || char === "\n") {
      space = out.length > 0;
      continue;
    }
    out += space ? ` ${char}` : char;
    space = false;
  }
  return out;
}

// @property idempotent @no-finding points
export function dedupeTags(tags: string[]): string[] {
  return [...new Set(tags.map((tag) => tag.toLowerCase()))];
}

// @no-property: a cleanup verb, but the result's type is not its input's.
export function cleanRows(rows: string[]): string {
  return rows.filter((row) => row && row.trim() && !row.startsWith("#")).join("\n");
}

// @no-property: a cleanup verb with two required parameters: f(f(x)) is not defined.
export function compactId(scope: string, name: string): string {
  return scope && name ? `${scope}:${name}` : scope || name || "?";
}

// No test names it, but test/use.test.ts names `renderNote`, which calls it: the finding says so.
// @property idempotent @finding
export function collapseBlankLines(text: string): string {
  const out: string[] = [];
  for (const line of text.split("\n")) {
    const blank = line.trim() === "";
    if (blank && out.length && out[out.length - 1] === "") continue;
    if (blank && !out.length) continue;
    out.push(blank ? "" : line);
  }
  return out.join("\n");
}
