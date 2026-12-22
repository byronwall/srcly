/** Dates follow the same rule as formatMoney: one format on every screen. */
export function shortDate(iso: string): string {
  return iso.slice(0, 10);
}

export function daysBetween(a: string, b: string): number {
  return Math.round((Date.parse(b) - Date.parse(a)) / 86_400_000);
}
