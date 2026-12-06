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
