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
