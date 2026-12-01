// Rule B over each way out of the work (Codex round 1 on the shared index).
// `stop` supersedes every loader below and never touches their flags.
// STUCK: `fallsThrough` (clears only when a result came back), `afterAwait`
// (the current proof ends at the next await), `compound` (the stale branch
// clears only when `canClear`), `setAgain` (an early clear is not the last write).
// Not stuck: `inFinally` (a finally always clears).
let run = 0;
let a = false;
let b = false;
let c = false;
let d = false;
let e = false;

export async function fallsThrough(get: () => Promise<string | null>) {
  const id = ++run;
  a = true;
  const result = await get();
  if (result) {
    if (id === run) a = false;
  }
}

export async function afterAwait(get: () => Promise<string | null>) {
  const id = ++run;
  b = true;
  await get();
  if (id !== run) {
    b = false;
    return;
  }
  const more = await get();
  if (!more) return;
  if (id === run) b = false;
}

export async function compound(get: () => Promise<void>, canClear: boolean) {
  const id = ++run;
  c = true;
  await get();
  if (id !== run && canClear) {
    c = false;
    return;
  }
  if (id === run) c = false;
}

export async function setAgain(get: () => Promise<boolean>) {
  const id = ++run;
  d = false;
  d = true;
  const ok = await get();
  if (!ok) return;
  if (id !== run) {
    d = false;
    return;
  }
  d = false;
}

export async function inFinally(get: () => Promise<void>) {
  const id = ++run;
  e = true;
  try {
    await get();
    if (id === run) e = false;
  } finally {
    e = false;
  }
}

export function stop() {
  run++;
}

export const flags = () => [a, b, c, d, e];
