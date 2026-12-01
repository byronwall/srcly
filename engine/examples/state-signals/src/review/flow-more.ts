// More ways out (Codex round 2 on the shared index). `halt` supersedes each one.
// STUCK: `rejected` (the catch clears only while current; a rejected await
// reaches it with the flag set), `maybeClear` (the stale clear runs only when
// `canClear`), `rebump` (bumping again does not make an old request current),
// `beforeHandoff` (returns before it schedules the callback that clears),
// `switchBreak` (a stale case breaks before the clear).
// Not stuck: `handedOn` (the callback clears on both branches, and every path
// reaches it).
let gen = 0;
let f1 = false;
let f2 = false;
let f3 = false;
let f4 = false;
let f5 = false;
let f6 = false;

export async function rejected(get: () => Promise<void>) {
  const id = ++gen;
  f1 = true;
  try {
    await get();
    f1 = false;
  } catch {
    if (id === gen) f1 = false;
  }
}

export async function maybeClear(get: () => Promise<void>, canClear: boolean) {
  const id = ++gen;
  f2 = true;
  await get();
  if (id !== gen) {
    canClear && (f2 = false);
    return;
  }
  f2 = false;
}

export async function rebump(get: () => Promise<void>) {
  const id = ++gen;
  f3 = true;
  await get();
  if (id !== gen) {
    gen++;
    if (id === gen) f3 = false;
    return;
  }
  f3 = false;
}

export async function beforeHandoff(ready: () => Promise<boolean>, get: () => Promise<void>) {
  const id = ++gen;
  f4 = true;
  if (!(await ready())) return;
  void get().then(() => {
    if (id === gen) f4 = false;
    else f4 = false;
  });
}

export async function switchBreak(get: () => Promise<void>, mode: string) {
  const id = ++gen;
  f5 = true;
  await get();
  if (id !== gen) {
    switch (mode) {
      case "keep":
        break;
      default:
        f5 = false;
    }
    return;
  }
  f5 = false;
}

export function handedOn(get: () => Promise<void>) {
  const id = ++gen;
  f6 = true;
  void get().then(() => {
    if (id !== gen) {
      f6 = false;
      return;
    }
    f6 = false;
  });
}

export function halt() {
  gen++;
}

export const moreFlags = () => [f1, f2, f3, f4, f5, f6];
