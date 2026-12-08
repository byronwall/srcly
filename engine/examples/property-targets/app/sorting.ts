export type Row = { name: string; size: number | null };

// @property comparator @finding
export const compareKeys = (a: string | number | null, b: string | number | null) => {
  if (a === b) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a).localeCompare(String(b));
};

// @property idempotent @no-finding points
export function sortRows(rows: Row[]): Row[] {
  return [...rows].sort((a, b) => compareKeys(a.size, b.size) || compareKeys(a.name, b.name));
}

// @property comparator @finding
function byName(a: string, b: string): number {
  const left = a.trim().toLowerCase();
  const right = b.trim().toLowerCase();
  if (!left || !right) return left ? -1 : right ? 1 : 0;
  return left < right ? -1 : left > right ? 1 : 0;
}

// @no-property: a comparator whose body is one expression is a key chain.
function compareRows(a: Row, b: Row): number {
  return byName(a.name, b.name);
}

// @property idempotent @no-finding points
export const sortByName = (rows: Row[]) => rows.toSorted(compareRows);

// @property comparator @no-finding tested
export function compareSize(a: Row, b: Row): number {
  if (a.size === null && b.size === null) return 0;
  if (a.size === null) return 1;
  if (b.size === null) return -1;
  return a.size - b.size;
}

export const bySize = (rows: Row[]) => rows.toSorted(compareSize);

// @property comparator @no-finding sorted
function byLength(a: Row, b: Row): number {
  if (a.name.length === b.name.length) return 0;
  if (!a.name) return 1;
  return a.name.length < b.name.length ? -1 : 1;
}
export const byNameLength = (rows: Row[]) => rows.toSorted(byLength);

// @no-property: two parameters of one type, but it returns a label, not an order.
export function compareLabel(a: number, b: number): string {
  if (a === b) return "same";
  return a < b ? "less" : "more";
}

// @no-property: a comparator's signature, but nothing sorts with it: a scorer.
export function scoreMatch(query: string, text: string): number {
  if (!query) return 0;
  if (text.startsWith(query)) return 2;
  return text.includes(query) ? 1 : 0;
}
