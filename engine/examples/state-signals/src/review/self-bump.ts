// Rule B: a writer that bumps its own token (`const id = ++version`) is a guard
// user too. `abort` supersedes `refresh` and never clears `fetching`: STUCK.
// `refresh` is not in its own `missing` list: its next call sets the flag again.
let version = 0;
let fetching = false;
let rows: string[] = [];

export async function refresh(get: () => Promise<string[]>) {
  const id = ++version;
  fetching = true;
  const next = await get();
  if (id !== version) return;
  rows = next;
  fetching = false;
}

export function abort() {
  version++;
}

export const isFetching = () => fetching;
export const shown = () => rows;
