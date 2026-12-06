// silent-catch-effect: an empty catch with no comment around a database write or
// outside call. A line that ends in "flagged" is a finding; every other catch here
// is a skip case.

export async function archive(id: string) {
  try {
    await prisma.doc.update({ where: { id }, data: { archived: true } });
  } catch {} // flagged
  return { ok: true };
}

export async function ping(url: string) {
  await fetch(url, { method: "POST" }).catch(() => {}); // flagged
}

export async function removeRow(id: string) {
  await db.delete(rows).where(eq(rows.id, id)).catch(() => null); // flagged
}

// A (req, res) handler: the catch sends nothing and nothing after it does.
export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  try {
    await prisma.dataroomDocument.delete({ where: { id: req.query.id as string } });
    return res.status(204).end();
  } catch (error) {} // flagged
}

// Skip: the catch logs.
export async function logged(id: string) {
  try {
    await prisma.doc.delete({ where: { id } });
  } catch (error) {
    console.error("delete failed", error);
  }
}

// Skip: the catch shows a toast or sets error state.
export async function shown(id: string) {
  try {
    await fetch(`/api/docs/${id}`, { method: "DELETE" });
  } catch {
    toast.error("Could not delete");
  }
  try {
    await fetch(`/api/docs/${id}`, { method: "PATCH" });
  } catch (e) {
    setError(String(e));
  }
}

// Skip: a comment says why.
export async function explained(id: string) {
  try {
    await prisma.view.create({ data: { docId: id } });
  } catch {
    // a duplicate view is fine
  }
  await prisma.view.create({ data: { docId: id } }).catch(() => {}); // views are best effort
}

// Skip: the try only reads or computes.
export async function readsOnly(id: string) {
  try {
    return JSON.parse(await readCache(id));
  } catch {}
  try {
    await prisma.doc.findUnique({ where: { id } });
  } catch {}
}

// Skip: the null from the catch is checked.
export async function deleteOrThrow(id: string) {
  const deleted = await prisma.doc.delete({ where: { id } }).catch(() => null);
  if (!deleted) throw new Error("Not found");
}

// Skip: cleanup after a failure; the first error still goes out.
export async function cleanupAfterFailure(input: Input) {
  const run = await prisma.run.create({ data: input });
  try {
    await work(run.id);
  } catch (error) {
    await prisma.run.delete({ where: { id: run.id } }).catch(() => {});
    throw error;
  } finally {
    try {
      await fetch(`/api/runs/${run.id}/release`, { method: "POST" });
    } catch {}
  }
}

// Skip: the write is in a function the try only defines.
export function defines() {
  try {
    const later = () => prisma.doc.create({ data: { title: "x" } });
    register(later);
  } catch {}
}

// Round 1: only a rejection that reaches the catch counts.
export async function notReaching(url: string, ids: string[]) {
  try {
    void fetch(url);
  } catch {}
  try {
    ids.forEach(async (id) => {
      await prisma.doc.delete({ where: { id } });
    });
  } catch {}
}

export async function returnedNotAwaited(url: string) {
  try {
    return fetch(url);
  } catch {}
}

export async function throughMap(ids: string[]) {
  try {
    await Promise.all(ids.map(async (id) => prisma.doc.delete({ where: { id } })));
  } catch {} // flagged
}

// A handler that answered before the try, or answers in finally, does not hang.
export async function answeredEarly(req: Request, res: Response) {
  res.sendStatus(202);
  try {
    await prisma.job.create({ data: { id: req.body.id } });
  } catch {} // flagged
}

export async function answersInFinally(req: Request, res: Response) {
  try {
    await prisma.job.create({ data: { id: req.body.id } });
  } catch {} finally { // flagged
    res.end();
  }
}

// Codex round 2 repros.
export async function returnAwaited(url: string) {
  try {
    return await fetch(url);
  } catch {} // flagged
}

export async function inTransaction(id: string) {
  try {
    await prisma.$transaction(async (tx) => {
      await tx.doc.delete({ where: { id } });
    });
  } catch {} // flagged
}

export async function settledInside(url: string) {
  try {
    const [r] = await Promise.allSettled([fetch(url)]);
    console.log(r);
  } catch {}
}

export async function innerCatch(url: string) {
  try {
    await fetch(url).catch(() => {}); // best effort
  } catch {}
}

export async function handsOff(req: Request, res: Response, next: () => void) {
  try {
    await prisma.job.create({ data: { id: req.body.id } });
  } catch {} // flagged
  next();
}

export function explained(url: string) {
  void fetch(url).catch((_) => {});
  // Best effort. The next sync retries this.
}

export function stringIsNotComment(url: string) {
  fetch(url).catch((_) => {}); const home = "https://x"; // flagged
  return home;
}

// Codex round 3 repros: the parsed handler decides, not the word "throw".
export async function logsInstead(url: string) {
  try {
    await fetch(url).catch((err) => {
      console.error(err); // log instead of rethrowing
    });
  } catch {}
}

export async function rejectsAgain(url: string) {
  try {
    await fetch(url).catch((err) => Promise.reject(err));
  } catch {} // flagged
}

// Flow pass: the open findings from #662.
// Skip: the inner try logs the failure before the outer catch can see it.
export async function innerTryLogs(url: string) {
  try {
    await (async () => {
      try {
        await fetch(url);
      } catch (error) {
        logError(error);
      }
    })();
  } catch {}
}

// An awaited argument rejects before allSettled runs.
export async function awaitedBeforeSettled(url: string) {
  try {
    await Promise.allSettled([await fetch(url)]);
  } catch {} // flagged
}

// An early next() on another path does not answer this request.
export async function earlyNext(req: Request, res: Response, next: () => void) {
  if (!req.body) return next();
  try {
    await prisma.job.create({ data: { id: req.body.id } });
  } catch {} // flagged
}

// A best-effort note about the next statement does not explain the catch above it.
export async function noteForNext(url: string) {
  try {
    await fetch(url, { method: "POST" });
  } catch {} // flagged
  // best effort: warm the cache
  void warm(url);
}

// Skip: awaiting an array does not wait for its promises.
export async function awaitsArray(ids: string[]) {
  try {
    await ids.map((id) => prisma.doc.delete({ where: { id } }));
  } catch {}
}

// Skip: the fetch in the callback is detached; the catch only sees `load`.
export function detachedInThen(url: string) {
  load(url).then(() => { void fetch(url); }).catch(() => {});
}

// A fallback in a catch that does not rethrow is no cleanup.
export async function silentFallback(id: string) {
  try {
    await primary(id);
  } catch {
    await prisma.job.create({ data: { id } }).catch(() => {}); // flagged
  }
}

// A service call whose method is named `get` is no sync Drizzle query.
export function pingSync(url: string) {
  axios.get(url).catch(() => {}); // flagged
}

// A lazy assignment is still awaited inside the try.
let pending: Promise<Response> | undefined;
export async function loadOnce(url: string) {
  try {
    await (pending ??= fetch(url));
  } catch {} // flagged
}
export async function loadAgain(url: string) {
  try {
    await (pending = fetch(url));
  } catch {} // flagged
}
