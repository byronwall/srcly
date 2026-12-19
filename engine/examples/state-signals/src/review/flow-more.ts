// More ways out (Codex round 2 on the shared index). `halt` supersedes each one.
// STUCK: `rejected` (the catch clears only while current; a rejected await
// reaches it with the flag set), `maybeClear` (the stale clear runs only when
// `canClear`), `rebump` (bumping again does not make an old request current),
// `beforeHandoff` (returns before it schedules the callback that clears),
// `switchBreak` (a stale case breaks before the clear).
// STUCK: `handedOn` clears on both branches of a success callback, but
// rejection skips that callback altogether.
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
    // eslint-disable-next-line @typescript-eslint/no-unused-expressions -- the case under test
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

// A labeled break past the clear (`cleanup` wraps the switch and the clear), and a flag set only after its guard.
let f7 = false;
let f8 = false;

export async function outerBreak(get: () => Promise<void>, mode: string) {
  const id = ++gen;
  f7 = true;
  await get();
  if (id !== gen) {
    cleanup: {
      switch (mode) {
        case "keep":
          break cleanup;
      }
      f7 = false;
    }
    return;
  }
  f7 = false;
}

export async function setAfter(get: () => Promise<void>, ready: boolean) {
  const id = ++gen;
  await get();
  if (id === gen) f8 = false;
  if (ready) f8 = true;
}

export const lastFlags = () => [f7, f8];
