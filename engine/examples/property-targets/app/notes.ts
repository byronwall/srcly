export type Note = { title: string; body: string };

/** The inverse of `render`, under another name: paired by its types. */
// @property round-trip partner=render @finding
export function parseNotes(text: string): Note[] {
  const notes: Note[] = [];
  for (const block of text.split(/^## /m)) {
    if (!block.trim()) continue;
    const [title, ...rest] = block.split("\n");
    if (!title) continue;
    notes.push({ title: title.trim(), body: rest.join("\n").trim() });
  }
  return notes;
}

export function render(notes: Note[]): string {
  return notes.map((note) => `## ${note.title}\n${note.body}`).join("\n\n");
}
