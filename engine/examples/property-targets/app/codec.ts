export type Range = { start: number; end: number };

// @property round-trip partner=encodeRange @no-finding tested
export function decodeRange(text: string): Range {
  const [start, end] = text.split("-");
  const from = Number(start) || 0;
  const to = end === undefined || end === "" ? from : Number(end) || from;
  return { start: from, end: to < from ? from : to };
}

export function encodeRange(range: Range): string {
  return range.start === range.end ? String(range.start) : `${range.start}-${range.end}`;
}

// @no-property: the names pair, but `encodeLevel` does not give back what `decodeLevel` reads (number → number).
export function decodeLevel(level: number): string {
  return level > 2 ? "high" : level > 1 ? "mid" : "low";
}

export function encodeLevel(level: number): number {
  return level < 0 ? 0 : level > 3 ? 3 : level;
}
