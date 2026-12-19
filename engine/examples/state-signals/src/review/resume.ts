// The test runs each writer, cancels before it resumes, then reads its flag.
let version = 0;
let rejected = false;
let iterating = false;
let skipped = false;
let unrelated = false;
let post = false;
let safe = false;

export function cancel() {
  version++;
}

export async function request(get: () => Promise<void>) {
  const id = ++version;
  rejected = true;
  try {
    await get();
    rejected = false;
  } finally {
    if (id === version) rejected = false;
  }
}

export async function consume(stream: AsyncIterable<number>) {
  const id = ++version;
  iterating = true;
  try {
    for await (const value of stream) {
      if (value) break;
    }
    iterating = false;
  } finally {
    if (id === version) iterating = false;
  }
}

export function schedule(ready: boolean) {
  const id = ++version;
  skipped = true;
  const cleanup = () => {
    if (id === version) skipped = false;
    else skipped = false;
  };
  return ready && Promise.resolve().then(cleanup);
}

export function capture() {
  const id = ++version;
  unrelated = true;
  version++;
  if (id !== version) {
    const next = ++version;
    return next;
  }
  unrelated = false;
}

export function oldValue() {
  let id = version;
  post = true;
  id = version++;
  if (id !== version) return;
  post = false;
}

export async function always(get: () => Promise<void>) {
  const id = ++version;
  safe = true;
  try {
    await get();
    if (id === version) safe = false;
  } finally {
    safe = false;
  }
}

export const flags = () => ({ rejected, iterating, skipped, unrelated, post, safe });
