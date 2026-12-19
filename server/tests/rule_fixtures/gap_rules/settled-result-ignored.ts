// settled-result-ignored: Promise.allSettled as a statement, and an item writes
// to a database or calls an outside service. A line that ends in "flagged" is a
// finding; every other allSettled here is a skip case.

export async function archiveAll(ids: string[]) {
  await Promise.allSettled(ids.map((id) => prisma.doc.update({ where: { id }, data: { archived: true } }))); // flagged
  return { ok: true };
}

export async function notifyAll(urls: string[]) {
  void Promise.allSettled(urls.map((url) => fetch(url, { method: "POST" }))); // flagged
}

export async function removeRows(rows: Row[]) {
  await Promise.allSettled([db.delete(rows), stripe.customers.del(rows[0].customer)]); // flagged
}

export async function quietCatch(ids: string[]) {
  // an empty .catch does not handle the failure
  await Promise.allSettled(ids.map((id) => prisma.doc.delete({ where: { id } }).catch(() => {}))); // flagged
}

// Skip: the result is read.
export async function readResults(ids: string[]) {
  const results = await Promise.allSettled(ids.map((id) => prisma.doc.delete({ where: { id } })));
  return results.filter((r) => r.status === "rejected").length;
}

// Skip: returned to the caller, who reads it.
export function returned(ids: string[]) {
  return Promise.allSettled(ids.map((id) => prisma.doc.delete({ where: { id } })));
}

// Skip: no item writes or calls out.
export async function pureWork(items: Item[]) {
  await Promise.allSettled(items.map((item) => render(item)));
}

// Skip: each item has its own try that logs.
export async function ownTry(ids: string[]) {
  await Promise.allSettled(
    ids.map(async (id) => {
      try {
        await prisma.doc.update({ where: { id }, data: { seen: true } });
      } catch (error) {
        logger.error("mark seen failed", { id, error });
      }
    }),
  );
}

// Skip: each item's .catch logs.
export async function ownCatch(urls: string[]) {
  await Promise.allSettled(urls.map((url) => fetch(url).catch((error) => console.warn(url, error))));
}

export async function warmCaches(urls: string[]) {
  // Skip: best effort, so a lost failure is fine here.
  await Promise.allSettled(urls.map((url) => fetch(url)));
}

// Result thrown away through a cleanup chain or a comma.
export async function cleanupChain(urls: string[]) {
  await Promise.allSettled(urls.map((url) => fetch(url))).finally(() => setBusy(false)); // flagged
  await Promise.allSettled(urls.map((url) => fetch(url))).then(() => done()); // flagged
  (Promise.allSettled(urls.map((url) => fetch(url))), done()); // flagged
}

// Skip: the result reaches a callback that reads it.
export async function thenReads(urls: string[]) {
  await Promise.allSettled(urls.map((url) => fetch(url))).then((results) => report(results));
}

// The batch built in a local const first.
export async function viaConst(urls: string[]) {
  const jobs = urls.map((url) => fetch(url, { method: "POST" }));
  await Promise.allSettled(jobs); // flagged
}

// A try that the rejection never reaches: `return` without `await` leaves it first.
export async function returnInTry(rows: Row[]) {
  await Promise.allSettled( // flagged
    rows.map(async (row) => {
      try {
        return db.update(row);
      } catch (error) {
        logError(error);
      }
    }),
  );
}

// Skip: `return await` keeps the rejection inside the try.
export async function returnAwaitInTry(rows: Row[]) {
  await Promise.allSettled(
    rows.map(async (row) => {
      try {
        return await db.update(row);
      } catch (error) {
        logError(error);
      }
    }),
  );
}

// Skip: each service call has its own logging .catch, through parentheses, `!` or a const alias.
export async function ownCatches(urls: string[], data: Data) {
  await Promise.allSettled([stripe.customers.create(data).catch(logError)]);
  await Promise.allSettled(urls.map((url) => (fetch(url)).catch(logError)));
  await Promise.allSettled(urls.map((url) => fetch(url)!.catch(logError)));
  await Promise.allSettled(
    urls.map((url) => {
      const job = fetch(url);
      return job.catch(logError);
    }),
  );
}

// Skip: no item promise does the work. The fetch is awaited before the batch
// starts, the function is never called, and `client` is not a database name.
export async function notItems(url: string, client: Cache) {
  await Promise.allSettled([await fetch(url)]);
  await Promise.allSettled([async () => fetch(url)]);
  await Promise.allSettled([client.cache.update({ id: 1 })]);
}

// Skip: a bare arrow parameter reads the results too.
export async function bareParam(url: string) {
  await Promise.allSettled([fetch(url)]).then(results => report(results));
}

// A catch on the batch does not handle the items; the settled array is still thrown away.
export async function catchOnBatch(url: string) {
  await Promise.allSettled([fetch(url)]).catch(logError); // flagged
}

// Skip: a Drizzle query handled after its builder steps, by .catch or an awaited try.
export async function drizzleHandled(rows: Row[]) {
  await Promise.allSettled(rows.map((row) => tx.insert(table).values(row).catch(logError)));
  await Promise.allSettled(
    rows.map(async (row) => {
      try {
        await tx.insert(table).values(row);
      } catch (error) {
        logError(error);
      }
    }),
  );
}

// Skip: either arm of an awaited conditional is inside the try.
export async function conditionalAwait(rows: Row[]) {
  await Promise.allSettled(
    rows.map(async (row) => {
      try {
        await (row.isNew ? db.user.create(row) : db.user.update(row));
      } catch (error) {
        logError(error);
      }
    }),
  );
}

// A handler on one path only leaves the other path unhandled.
export async function handlerOnOnePath(urls: string[], debug: boolean) {
  await Promise.allSettled( // flagged
    urls.map((url) => {
      const job = fetch(url);
      if (debug) return job.catch(logError);
      return job;
    }),
  );
}

// The batch const is the one in scope, not a same-name const in a sibling block.
export async function shadowedBatch(urls: string[], ids: string[], flag: boolean) {
  if (flag) {
    const jobs = ids.map((id) => prisma.doc.delete({ where: { id } }));
    await Promise.all(jobs);
  }
  const jobs = urls.map((url) => render(url));
  await Promise.allSettled(jobs);
}

// An async function called in place supplies the item.
export async function invokedInPlace(url: string) {
  await Promise.allSettled([(async () => { await fetch(url); })()]); // flagged
}

// Skip: a detached promise cannot change the item's status.
export async function detached(urls: string[]) {
  await Promise.allSettled(
    urls.map(async (url) => {
      void fetch(url, { method: "POST" });
      return render(url);
    }),
  );
}

// Skip: a trailing best-effort comment, and a local Map named db.
export async function trailingAndMap(url: string, key: string) {
  await Promise.allSettled([fetch(url)]); // best effort
  const db = new Map<string, number>();
  await Promise.allSettled([db.delete(key)]);
}

// Round 3: a constructed client is still a database or a service.
export async function constructedClients(row: Row) {
  const prisma = new PrismaClient();
  await Promise.allSettled([prisma.user.update(row)]); // flagged
}

// A short-circuit callback still returns the write.
export async function shortCircuit(rows: Row[]) {
  await Promise.allSettled(rows.map((row) => row.dirty && db.user.update(row))); // flagged
}

// A string on the same line is no best-effort comment.
export async function stringAfter(url: string) {
  await Promise.allSettled([fetch(url)]); logger.info("best effort mailer started"); // flagged
}

// An unused .then parameter does not read the results.
export async function unusedParam(url: string) {
  await Promise.allSettled([fetch(url)]).then((_results) => done()); // flagged
}

// An item stored in a const first.
export async function constItem(url: string) {
  const job = fetch(url);
  await Promise.allSettled([job]); // flagged
}

// An expression guard still throws the result away.
export async function guarded(url: string, enabled: boolean) {
  enabled && (await Promise.allSettled([fetch(url)])); // flagged
}

// `.catch(undefined)` lets the rejection through.
export async function absentHandler(url: string) {
  await Promise.allSettled([fetch(url).catch(undefined)]); // flagged
}

// Flow pass: the open findings from #659.
// A handler attached after an early return leaves that return unhandled.
export async function earlyReturnAlias(urls: string[], skip: boolean) {
  await Promise.allSettled( // flagged
    urls.map((url) => {
      const job = fetch(url);
      if (skip) return job;
      job.catch(logError);
      return job;
    }),
  );
}

// Skip: the handler is attached before every return.
export async function handlerFirst(urls: string[]) {
  await Promise.allSettled(
    urls.map((url) => {
      const job = fetch(url);
      job.catch(logError);
      return job;
    }),
  );
}

// A destructured binding takes one element of the array, not the Map beside it.
export async function destructuredClient(row: Row) {
  const [db, cache] = [prismaClient(), new Map<string, Row>()];
  await Promise.allSettled([db.user.update(row)]); // flagged
  return cache;
}

// Skip: the invoked function's promise has its own logging catch.
export async function invokedWithCatch(url: string) {
  await Promise.allSettled([(async () => { await fetch(url); })().catch(logError)]);
}

// Skip: an invoked function whose promise is dropped is not the item.
export async function invokedDropped(url: string) {
  await Promise.allSettled([
    (async () => {
      void (async () => { await fetch(url); })();
      return render(url);
    })(),
  ]);
}

// An expression guard without parentheses still throws the result away.
export async function bareGuard(url: string, ok: boolean) {
  ok && await Promise.allSettled([fetch(url)]); // flagged
}

// A named handler that does nothing is no handler.
const ignore = () => {};
export async function namedEmptyHandler(url: string) {
  await Promise.allSettled([fetch(url).catch(ignore)]); // flagged
}

// Skip: each item logs its failure, then rethrows it.
export async function logAndRethrow(urls: string[]) {
  await Promise.allSettled(urls.map((url) => fetch(url).catch((error) => { logger.error(error); throw error; })));
  await Promise.allSettled(
    urls.map(async (url) => {
      try {
        await fetch(url);
      } catch (error) {
        logger.error("sync failed", error);
        throw error;
      }
    }),
  );
}

// A handler that only clears state and rethrows tells nobody.
export async function cleanupAndRethrow(urls: string[], cache: Map<string, Response>) {
  await Promise.allSettled(urls.map((url) => fetch(url).catch((error) => { cache.delete(url); throw error; }))); // flagged
  await Promise.allSettled( // flagged
    urls.map(async (url) => {
      try {
        await fetch(url);
      } catch (error) {
        pending = undefined;
        setBusy(false);
        throw error;
      }
    }),
  );
}

// Skip: a cleanup and a log before the rethrow.
export async function cleanupLogAndRethrow(urls: string[], cache: Map<string, Response>) {
  await Promise.allSettled(urls.map((url) => fetch(url).catch((error) => { cache.delete(url); console.error(error); throw error; })));
}
