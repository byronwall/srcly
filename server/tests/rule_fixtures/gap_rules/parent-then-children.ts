// parent-then-children: a create of one model, then creates of another model in
// a loop or Promise.all, outside a transaction. A line that ends in "flagged" is
// a finding; every other write pair here is a skip case.

export async function createDocWithTags(input: Input) {
  const doc = await prisma.doc.create({ data: { title: input.title } }); // flagged
  for (const tag of input.tags) {
    await prisma.docTag.create({ data: { docId: doc.id, tag } });
  }
  return doc;
}

export async function createListWithItems(input: Input) {
  const [list] = await db.insert(lists).values({ name: input.name }).returning(); // flagged
  await Promise.all(input.items.map((item) => db.insert(items).values({ listId: list.id, ...item })));
}

export async function createInBatch(input: Input) {
  const team = await prisma.team.create({ data: { name: input.name } }); // flagged
  await Promise.all([
    prisma.member.create({ data: { teamId: team.id, userId: input.owner } }),
    prisma.invite.createMany({ data: input.invites }),
  ]);
}

// Skip: a transaction wraps both writes.
export async function inTransaction(input: Input) {
  await prisma.$transaction(async (tx) => {
    const doc = await tx.doc.create({ data: { title: input.title } });
    for (const tag of input.tags) await tx.docTag.create({ data: { docId: doc.id, tag } });
  });
}

// Skip: a batch helper wraps them.
export async function inHelper(input: Input) {
  await withTransaction(async () => {
    const doc = await prisma.doc.create({ data: { title: input.title } });
    for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
  });
}

// Skip: the writes sit in branches that cannot both run.
export async function eitherOr(input: Input) {
  if (input.single) {
    await prisma.doc.create({ data: { title: input.title } });
  } else {
    for (const tag of input.tags) await prisma.docTag.create({ data: { tag } });
  }
}

// Skip: the children are the same model as the parent.
export async function sameModel(input: Input) {
  await prisma.doc.create({ data: { title: input.title } });
  for (const copy of input.copies) await prisma.doc.create({ data: copy });
}

// Skip: the loop comes before the parent.
export async function childrenFirst(input: Input) {
  for (const tag of input.tags) await prisma.tag.upsert({ where: { name: tag }, create: { name: tag }, update: {} });
  await prisma.doc.create({ data: { title: input.title } });
}

// Skip: one write per item, no parent before the loop.
export async function onlyLoop(input: Input) {
  for (const tag of input.tags) {
    const doc = await prisma.doc.create({ data: { title: tag } });
    await prisma.docTag.create({ data: { docId: doc.id, tag } });
  }
}

// Skip: the loop's rows do not point at the first row.
export async function unrelated(input: Input) {
  const run = await prisma.embeddingRun.create({ data: { model: input.model } });
  for (const chunk of input.chunks) await prisma.docSection.create({ data: { text: chunk } });
  return run;
}

// Skip: two handlers in one component are two functions.
export function Editor() {
  const save = async () => prisma.doc.create({ data: { title: "x" } });
  const tagAll = async (tags: string[]) => {
    for (const tag of tags) await prisma.docTag.create({ data: { tag } });
  };
  return { save, tagAll };
}

// A parent per outer item, children in an inner loop.
export async function migrate(recipes: RecipeInput[]) {
  for (const input of recipes) {
    const recipe = await prisma.recipe.create({ data: { name: input.name } }); // flagged
    for (const step of input.steps) await prisma.stepGroup.create({ data: { recipeId: recipe.id, ...step } });
  }
}

// Skip: both writes once in the same loop pass (no extra loop for the child).
export async function samePass(recipes: RecipeInput[]) {
  for (const input of recipes) {
    const recipe = await prisma.recipe.create({ data: { name: input.name } });
    await prisma.stepGroup.create({ data: { recipeId: recipe.id } });
  }
}

// A transaction around the children only does not hold the parent.
export async function childOnlyTransaction(input: Input) {
  const doc = await prisma.doc.create({ data: { title: input.title } }); // flagged
  await prisma.$transaction(input.tags.map((tag) => prisma.docTag.create({ data: { docId: doc.id, tag } })));
}

// A transaction callback that writes the parent through the root client.
export async function mixedClients(input: Input) {
  await prisma.$transaction(async (tx) => {
    const doc = await prisma.doc.create({ data: { title: input.title } }); // flagged
    for (const tag of input.tags) await tx.docTag.create({ data: { docId: doc.id, tag } });
  });
}

// Skip: the loop's `doc` is a parameter for existing documents, not the new one.
export async function shadowed(input: Input, existingDocs: Doc[]) {
  const doc = await prisma.doc.create({ data: { title: input.title } });
  await Promise.all(existingDocs.map((doc) => prisma.docTag.create({ data: { docId: doc.id, tag: "old" } })));
  return doc;
}

// Two parents in one function, each with its own children.
export async function twoParents(input: Input) {
  const doc = await prisma.doc.create({ data: { title: input.title } }); // flagged
  for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
  const team = await prisma.team.create({ data: { name: input.name } }); // flagged
  for (const user of input.users) await prisma.member.create({ data: { teamId: team.id, userId: user } });
}

// Switch fallthrough runs both cases; a break keeps them apart.
export async function bySwitch(kind: string, input: Input) {
  let doc = input.existing;
  switch (kind) {
    case "new":
      doc = await prisma.doc.create({ data: { title: input.title } }); // flagged
    case "tag":
      for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
  }
  switch (kind) {
    case "new":
      doc = await prisma.doc.create({ data: { title: input.title } });
      break;
    case "tag":
      for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
  }
}

// Skip: the create branch returns before the tag loop.
export async function earlyReturn(input: Input) {
  let doc = input.existing;
  if (!doc) {
    doc = await prisma.doc.create({ data: { title: input.title } });
    return doc;
  }
  for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
}

// Round 2: the root client inside a nested callback of a transaction is not in it.
export async function nestedRootClient(inputs: Input[]) {
  await prisma.$transaction(async (tx) => {
    await Promise.all(
      inputs.map(async (input) => {
        const doc = await prisma.doc.create({ data: { title: input.title } }); // flagged
        for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
      }),
    );
  });
}

// A short Drizzle client name: the parent on the root client, the children on `t`.
export async function shortClient(input: Input) {
  await db.transaction(async (t) => {
    const [list] = await db.insert(lists).values({ name: input.name }).returning(); // flagged
    for (const item of input.items) await t.insert(items).values({ listId: list.id, ...item });
  });
}

// Skip: both on the short client.
export async function shortClientBoth(input: Input) {
  await db.transaction(async (t) => {
    const [list] = await t.insert(lists).values({ name: input.name }).returning();
    for (const item of input.items) await t.insert(items).values({ listId: list.id, ...item });
  });
}

// An async forEach inside a transaction is not awaited.
export async function forEachInTransaction(input: Input) {
  await prisma.$transaction(async (tx) => {
    const doc = await tx.doc.create({ data: { title: input.title } }); // flagged
    input.tags.forEach(async (tag) => {
      await tx.docTag.create({ data: { docId: doc.id, tag } });
    });
  });
}

// Skip: a loop variable or destructured parameter named like the parent.
export async function loopShadow(input: Input, existingDocs: Doc[], pairs: { doc: Doc }[]) {
  const doc = await prisma.doc.create({ data: { title: input.title } });
  for (const doc of existingDocs) await prisma.docTag.create({ data: { docId: doc.id, tag: "old" } });
  await Promise.all(pairs.map(({ doc }) => prisma.docTag.create({ data: { docId: doc.id, tag: "pair" } })));
  return doc;
}

// Either arm's create reaches the loop.
export async function eitherArm(input: Input) {
  let doc;
  if (input.draft) {
    doc = await prisma.doc.create({ data: { title: input.title, draft: true } }); // flagged
  } else {
    doc = await prisma.doc.create({ data: { title: input.title } }); // flagged
  }
  for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
}

// Find or create.
export async function findOrCreate(input: Input, found: Doc | null) {
  const doc = found ?? (await prisma.doc.create({ data: { title: input.title } })); // flagged
  for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
}

// Codex round 3 repros.
export async function conditionalOverwrite(input: Input, existing: Doc, reuse: boolean) {
  let doc = await prisma.doc.create({ data: { title: input.title } }); // flagged
  if (reuse) doc = existing;
  for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
}

// Skip: an unconditional overwrite replaces the new row.
export async function overwrite(input: Input, existing: Doc) {
  let doc = await prisma.doc.create({ data: { title: input.title } });
  doc = existing;
  for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
}

export async function nullishAssign(input: Input) {
  let doc = await prisma.doc.findUnique({ where: { title: input.title } });
  doc ??= await prisma.doc.create({ data: { title: input.title } }); // flagged
  for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
}

// Skip: the only use of the new row is in a handler, not in the query.
export async function handlerOnly(input: Input, existing: Doc) {
  const doc = await prisma.doc.create({ data: { title: input.title } });
  for (const tag of input.tags) {
    await prisma.docTag.create({ data: { docId: existing.id, tag } }).catch(() => console.log(doc.id));
  }
}

// Flow pass: the open findings from #661.
// A transaction that does not wait for its children can commit before they fail.
export async function txDiscardsMap(input: Input) {
  await prisma.$transaction(async (tx) => {
    const doc = await tx.doc.create({ data: { title: input.title } }); // flagged
    input.tags.map(async (tag) => tx.docTag.create({ data: { docId: doc.id, tag } }));
  });
}

// Skip: a sync Drizzle transaction runs a sync forEach in place.
export function syncDrizzle(input: Input) {
  db.transaction((tx) => {
    const list = tx.insert(lists).values({ name: input.name }).returning().get();
    input.items.forEach((item) => tx.insert(items).values({ listId: list.id, ...item }).run());
  });
}

// A default client means a call without one runs outside a transaction.
export async function saveWithDefault(input: Input, tx = prisma) {
  const doc = await tx.doc.create({ data: { title: input.title } }); // flagged
  for (const tag of input.tags) await tx.docTag.create({ data: { docId: doc.id, tag } });
}

// An unrelated `.batch` is no transaction.
export async function loaderBatch(input: Input) {
  await loader.batch(async () => {
    const doc = await prisma.doc.create({ data: { title: input.title } }); // flagged
    for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
  });
}

// Skip: a typed transaction client parameter is the caller's transaction.
export async function saveInCallerTx(tx: Prisma.TransactionClient, input: Input) {
  const doc = await tx.doc.create({ data: { title: input.title } });
  for (const tag of input.tags) await tx.docTag.create({ data: { docId: doc.id, tag } });
}

// Skip: a failed root-client child rejects the transaction callback, which rolls the parent back.
export async function rootChildRollsBack(input: Input) {
  await prisma.$transaction(async (tx) => {
    const doc = await tx.doc.create({ data: { title: input.title } });
    for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
  });
}

// Skip: the middle case's break stops the fallthrough.
export async function middleBreak(kind: string, input: Input) {
  let doc = input.existing;
  switch (kind) {
    case "new":
      doc = await prisma.doc.create({ data: { title: input.title } });
    case "log":
      log(kind);
      break;
    case "tag":
      for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
  }
}

// The children in finally still run after the return.
export async function childrenInFinally(input: Input) {
  let doc = input.existing;
  try {
    doc = await prisma.doc.create({ data: { title: input.title } }); // flagged
    return doc;
  } finally {
    for (const tag of input.tags) await prisma.docTag.create({ data: { docId: doc.id, tag } });
  }
}
