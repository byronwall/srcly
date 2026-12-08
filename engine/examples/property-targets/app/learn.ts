import { SHORT_UNITS as units } from "./aliases";

// Writes the table under a renamed import, through a local alias.
export function learnShortUnit(short: string, long: string): void {
  const table = units;
  table[short] = long;
}
