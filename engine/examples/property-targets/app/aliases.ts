export const SHORT_UNITS: Record<string, string> = { m: "minutes" };

// @excluded parser effect
export function parseShortUnit(text: string): { unit: string; n: number } | null {
  const match = /^(\d+)([a-z])$/.exec(text.trim());
  if (!match) return null;
  const unit = SHORT_UNITS[match[2]!];
  if (!unit) return null;
  const n = Number(match[1]);
  return Number.isNaN(n) ? null : { unit, n };
}
