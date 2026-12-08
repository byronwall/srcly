import { collapseBlankLines, normalizeSpaces } from "./cleanup";
import { parseNotes, render } from "./notes";
import { parseDuration } from "./parsing";
import { formatTitle, parseTitle } from "./title";

// The callers that keep the targets above in use.
export function renderNote(text: string): string {
  return collapseBlankLines(text);
}

export function editTitle(value: string): string {
  const parsed = parseTitle(normalizeSpaces(value));
  return formatTitle(parsed.description, parsed.tags);
}

export const reflow = (text: string) => render(parseNotes(text));
export const minutes = (text: string) => parseDuration(text) ?? 0;
// Uses `parseDuration` through `minutes` (depth 2).
export const seconds = (text: string) => minutes(text) * 60;
