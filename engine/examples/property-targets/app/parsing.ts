const UNITS: Record<string, number> = { h: 60, m: 1 };
const PRIORITY = /^priority:\s*(p[123])\s*$/m;
const WORDS = /\w+/g;
const COUNTS: Record<string, number> = { a: 0 };

export function recordCount(key: string) {
  COUNTS[key] = (COUNTS[key] ?? 0) + 1;
}

// @property parser @finding
export function parseDuration(text: string): number | null {
  const parts = text.trim().split(/\s+/);
  // A standard function's argument is a read: UNITS stays a constant.
  const known = Object.keys(UNITS);
  let total = 0;
  for (const part of parts) {
    const unit = known.includes(part.slice(-1)) ? UNITS[part.slice(-1)] : undefined;
    const amount = Number(part.slice(0, -1));
    if (!unit || Number.isNaN(amount)) return null;
    total += amount * unit;
  }
  return total > 0 ? total : null;
}

// A closed set of results is a classification, not a decoded value.
// @no-property
export const parsePriority = (markdown: string): "p1" | "p2" | "p3" => {
  const found = PRIORITY.exec(markdown)?.[1];
  if (found === "p1" || found === "p3") return found;
  return found === "p2" ? "p2" : "p2";
};

// @no-property: text in, text out is a transform, not a parse.
export function shout(text: string): string {
  return text.includes("!") ? text.toUpperCase() : text.split(" ").join("! ");
}

// @no-property: a string in and a number out, but it never splits or matches its input.
export function weightOf(text: string): number {
  if (!text) return 0;
  return text.length > 10 ? 2 : text.length > 5 ? 1 : 0;
}

// @excluded parser effect
export function parseLogged(text: string): string[] {
  const parts = text.split(",");
  if (parts.length > 3) console.log("long list");
  return parts.filter((part) => part && part.trim());
}

// @excluded parser effect
export function wordsOf(text: string): string[] {
  const out: string[] = [];
  for (let match = WORDS.exec(text); match; match = WORDS.exec(text)) out.push(match[0]);
  return out;
}

// @excluded parser effect
export function parseCounted(text: string): number[] {
  const keys = text.split(",");
  return keys.map((key) => (key && COUNTS[key] !== undefined ? COUNTS[key] : -1));
}

const ALIASES: Record<string, string> = { h: "hours" };

export function learnAlias(short: string, long: string): void {
  const table = ALIASES;
  table[short] = long;
}

// The table is written through an alias in `learnAlias`: not a constant.
// @excluded parser effect
export function parseAlias(text: string): { unit: string; n: number } | null {
  const match = /^(\d+)([a-z]+)$/.exec(text.trim());
  if (!match) return null;
  const unit = ALIASES[match[2]!];
  if (!unit) return null;
  const n = Number(match[1]);
  if (Number.isNaN(n)) return null;
  return { unit, n };
}

const LIMITS = { max: 10 };

export function widen(by: number): void {
  Object.assign(LIMITS, { max: LIMITS.max + by });
}

// `Object.assign` writes its first argument.
// @excluded parser effect
export function parseLimited(text: string): number | null {
  const parts = text.split("/");
  if (parts.length !== 2) return null;
  const n = Number(parts[0]);
  if (Number.isNaN(n)) return null;
  return n > LIMITS.max ? null : n;
}

// Nothing in the program calls it.
// @property parser @no-finding unused
export function parseUnused(text: string): { key: string; value: number } | null {
  const parts = text.split("=");
  if (parts.length !== 2) return null;
  const value = Number(parts[1]);
  if (Number.isNaN(value)) return null;
  return parts[0] ? { key: parts[0], value } : null;
}

// A body that catches every throw: "never throws" holds by construction.
// @no-property
export function parseSettings(text: string): { width: number; height: number } | null {
  try {
    const [width, height] = text.split("x").map(Number);
    if (!width || !height) return null;
    return width > 0 && height > 0 ? { width, height } : null;
  } catch {
    return null;
  }
}

// @no-property: it only searches its input: a position, not a decoded value.
export function hashAt(text: string): number {
  return text.indexOf("#");
}

// @no-property: it only slices its input into pieces of text.
export function ends(text: string): [string, string] {
  return [text.slice(0, 1), text.slice(-1)];
}

// @property parser
export function parseClock(text: string): number {
  return Number(text.slice(0, 2)) * 60 + Number(text.slice(3, 5));
}

const isSpace = (char: string) => char === " " || char === "\t";

// It never splits or matches: a loop reads its input by index and tests each character.
// @property parser @no-finding unused
export function quotedWords(text: string): string[] {
  const words: string[] = [];
  let i = 0;
  while (i < text.length) {
    const char = text[i]!;
    if (isSpace(char)) {
      i += 1;
      continue;
    }
    const quoted = char === '"';
    let word = "";
    if (quoted) i += 1;
    while (i < text.length && (quoted ? text[i] !== '"' : !isSpace(text.charAt(i)))) {
      if (text[i] === "\\") i += 1;
      word += text[i];
      i += 1;
    }
    words.push(word);
    i += 1;
  }
  return words;
}

// @no-property: the loop finds a position, not a decoded value.
export function closingQuote(text: string): number {
  for (let i = 0; i < text.length; i++) {
    if (text[i] === "\\") i += 1;
    else if (text[i] === '"') return i;
    else if (text[i] === "\n") return -1;
  }
  return -1;
}

// Two tests look for one delimiter. Copying a character out (`push`) and reading a fixed one test nothing.
// @no-property
export function aroundColon(text: string): { before: string[]; after: number } | null {
  const before: string[] = [];
  for (let i = 0; i < text.length; i++) {
    if (text[0] === "#") return null;
    if (text[i] === ":" && text[i + 1] !== ":") return { before, after: i + 1 };
    before.push(text[i]!);
  }
  return null;
}
