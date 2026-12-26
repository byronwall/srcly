from app.services.findings.async_loops import check_source

SOURCE = b"""
export async function rollup() {
  const docs = await prisma.doc.findMany();
  for (const doc of docs) {                       // 4: flagged, [db]
    await prisma.snapshot.upsert({ where: { id: doc.id } });
  }
  let cursor = await first();
  while (cursor) {                                // pagination: the header reads the awaited value
    const page = await next(cursor);
    cursor = page.nextCursor;
  }
  for (let i = 0; i < 3; i++) {                   // retry: the exit is guarded by the result
    const res = await send();
    if (res.ok) break;
  }
  await prisma.$transaction(async (tx) => {
    for (const id of ids) await tx.item.update({ where: { id } });   // ordered inside a transaction
  });
  for (const chunk of chunks) await Promise.all(chunk.map(save));    // a chunked batch
  for (const id of ids) {                         // 20: flagged
    await notify(id);
  }
}
"""


def test_await_in_loop_flags_independent_awaits_only() -> None:
    found = check_source("x.ts", SOURCE, "srcly-async")
    assert [(f.line, f.message.startswith("[db]")) for f in found] == [(4, True), (20, False)]


SERIAL = b"""
async function save(rows: Row[], tx: Prisma.TransactionClient, db) {
  for (const row of rows) await addContact(row.id, row, tx);   // a transaction client as an argument
  for (const row of rows) await addContact(row.id, row, db);   // 4: flagged, `db` is no transaction client
  for (let i = 0; i < rows.length; i += SIZE) {                // chunked on purpose
    await writeMany(rows.slice(i, i + SIZE));
  }
  for (const c of candidates) {                                // stops at the first hit
    if (await probe(c)) return c;
  }
  for (const row of rows) {                                    // 11: flagged, the break belongs to the switch
    switch (row.kind) { case "a": await a(row); break; default: await b(row); }
  }
  // srcly: serial - the API allows one request at a time
  for (const row of rows) await rateLimited(row);
  for (const row of rows) await plain(row);                    // 16: flagged
}
function js(rows, tx) {
  return async () => { for (const row of rows) await write(tx, row); };   // an untyped `tx`
}
"""


def test_await_in_loop_leaves_loops_that_are_serial_on_purpose() -> None:
    found = check_source("x.ts", SERIAL, "srcly-async")
    assert [f.line for f in found] == [4, 11, 16]
    assert "mark the loop `// srcly: serial`" in found[0].message


EDGES = b"""
const save = async tx => { for (const row of rows) await saveRow(tx, row); };
withClient(async (client: TransactionClient) => { for (const row of rows) await saveRow(client, row); });
async function shadow(rows: Row[], tx: Tx) {
  if (rows.length) { const tx = globalDb; for (const row of rows) await saveRow(tx, row); }   // 5: flagged, a local `tx`
}
const one = 1;
async function steps(rows: Row[]) {
  for (let i = 0; i < rows.length; i += one) await db.load(rows[i]);   // 9: flagged, the step is one
  for (let i = 1; i < rows.length; i *= 2) await db.load(rows[i]);     // 10: flagged, not a chunk
  for (const group of groups) {                                        // returns from an inner loop
    const list = await load(group);
    for (const item of list) if (item.ok) return item;
  }
  search: for (const row of rows) {                                    // a labeled break out of a switch
    switch (await kind(row)) { case "hit": break search; }
  }
  for (const row of rows) {                                            // 18: flagged, the break leaves the block only
    skip: { if (row.skip) break skip; await plain(row); }
  }
  console.log("// srcly: serial");
  for (const row of rows) await plain(row);                            // 22: flagged, a string is no mark
  /* the API allows one request at a time
     srcly: serial */
  for (const row of rows) await rateLimited(row);
}}
async function more(rows: Row[], tx: Tx, db: PrismaClient | Prisma.TransactionClient = prisma, opts: Opts) {
  for (const row of rows) await saveRow(db, row);                      // 28: flagged, `db` can be the plain client
  for (const tx of ids) await loadById(tx);                            // 29: flagged, the loop variable is no client
  if (opts.a) { const tx = 1; } else { for (const row of rows) await saveRow(tx, row); }   // a sibling block's `tx`
  const step = opts.step ?? 1;
  for (let i = 0; i < rows.length; i += step) await db.load(rows[i]);  // 32: flagged, the step can be one
  for (let i = 0; i < rows.length; i += 1.0) await db.load(rows[i]);   // 33: flagged
  search: { for (const row of rows) { if (await probe(row)) break search; } }   // leaves the loop through the block
  for (const row of rows) switch (row.kind) { case "a": await a(row); break; }   // 35: flagged, the switch's break
}
async function last(rows: Row[], step = 1, tx?: Tx) {
  for (let i = 0; i < rows.length; i += step) await db.load(rows[i]);            // 38: flagged, the default step is one
  for (let i = 0; i < rows.length; i += (opts.step ?? 1)) await db.load(rows[i]);   // 39: flagged
  for (const row of rows) await saveRow(row, tx);                                // 40: flagged, `tx` is optional
  for (const row of rows) { const g = function* () { if (row.ok) return; yield row; }; await db.load(g); }   // 41: flagged
}
db.transaction(async (t) => { for (const row of rows) await t.insert(items).values(row); });   // the transaction's own client
loader.batch(async (c) => { for (const row of rows) await c.load(row); });                     // 44: flagged, no transaction
prisma.$transaction(async ({ row: table, user }) => { for (const r of rows) { await table.create(r); await user.update(r); } });   // delegates of the transaction's client
loader.batch(async ({ row }) => { for (const r of rows) await row.create(r); });               // 46: flagged, no transaction
function outer(rows: Row[], tx: Tx) { return async () => { if (rows.length) { var tx = prisma; } for (const row of rows) await saveRow(tx, row); }; }   // 47: flagged, a function-scoped `var tx`
"""


def test_await_in_loop_reads_bindings_exits_and_marks_exactly() -> None:
    assert [f.line for f in check_source("x.ts", EDGES, "srcly-async")] == [5, 9, 10, 18, 22, 28, 29, 32, 33, 35, 38, 39, 40, 41, 44, 46, 47]


DECIDED = b"""
async function viewAll(keys: string[]) {
  const queue = [...keys];
  const out = [];
  await Promise.all(Array.from({ length: 8 }, async () => {       // #1048: eight workers share the queue
    for (let key = queue.shift(); key; key = queue.shift()) { try { out.push(await view(key)); } catch {} }
  }));
  let next = 0;
  const worker = async () => { while (next < keys.length) { const i = next++; await view(keys[i]); } };
  await Promise.all([worker(), worker()]);
  await Promise.all(users.map(async (user) => {
    for (const post of user.posts) await read(post);              // 12: flagged, each user's posts run in turn
  }));
  const mine = [...keys];
  while (mine.length) { const key = mine.shift(); await view(key); }   // 15: flagged, no other worker takes from it
}
async function publish(root, files) {
  for (const [dest, text] of files) {                             // #1049: a conflict stops the later writes
    if (!await createOnce(root, dest, text) && await readLocal(root, dest) !== text) throw new Error("in use");
  }
}
async function history(rows, parents, listed) {
  let roots = 0;
  for (const [id, row] of rows) {                                 // #1064: each load moves the count that stops the scan
    if (roots >= limit || row.spawned) continue;
    const thread = await load(id);
    if (!thread) continue;
    if (thread.state !== "active") roots++;
  }
  for (const [id, parent] of parents) {                           // a loaded child makes the next one eligible
    if (listed.has(parent) && await load(id)) { listed.add(id); parents.delete(id); }
  }
  for (const [id, row] of rows) {                                 // 33: flagged, nothing reads the result
    if (listed.has(id)) continue;
    await load(id).catch(() => null);
  }
  let prev = null;
  for (const row of rows) prev = await save(row, prev);           // a chain: each save takes the last one's result
  let total = 0, failed = 0;
  for (const row of rows) {                                       // 40: flagged, a total that decides nothing
    const res = await count(row);
    if (!res.ok) { failed++; continue; }
    total += res.n;
  }
  for (const id of rows) {                                        // 45: flagged, each pass uses its own cache entry
    if (!cache.has(id)) cache.set(id, await read(id));
  }
}
"""


def test_await_in_loop_leaves_loops_whose_results_decide_later_passes() -> None:
    assert [f.line for f in check_source("x.ts", DECIDED, "srcly-async")] == [12, 15, 33, 40, 45]


FLUSHED = b"""
export async function helper(rows) {
  const batch = [];
  async function flush() {
    await Promise.all(batch.map(read));
    batch.length = 0;
  }
  for (const row of rows) {                       // 8: silent, the helper empties the full buffer
    batch.push(row);
    if (batch.length === 8) await flush();
  }
}
export async function inline(rows) {
  let batch = [];
  for (const row of rows) {                       // 15: silent
    batch.push(row);
    if (batch.length >= SIZE) { await save(batch); batch = []; }
  }
}
export async function kept(rows) {
  const batch = [];
  for (const row of rows) {                       // 22: flagged, nothing empties it
    batch.push(row);
    if (batch.length >= 8) await save(batch);
  }
}
export async function extra(rows) {
  const batch = [];
  for (const row of rows) {                       // 29: flagged, a second await on every pass
    batch.push(row);
    if (batch.length >= 8) { await save(batch); batch.length = 0; }
    await touch(row);
  }
}
export async function each(rows) {
  const batch = [];
  for (const row of rows) {                       // 37: flagged, "not empty" is true on every pass
    batch.push(row);
    if (batch.length > 0) { await save(batch); batch.length = 0; }
  }
}
export async function fresh(rows) {
  for (const row of rows) {                       // 43: flagged, the buffer is new on every pass
    const parts = [];
    parts.push(...row);
    if (parts.length >= 2) { await save(parts); parts.length = 0; }
  }
}
"""


def test_await_in_loop_leaves_a_loop_that_awaits_only_to_flush_a_full_buffer() -> None:
    assert [f.line for f in check_source("x.ts", FLUSHED, "srcly-async")] == [22, 29, 37, 43]
