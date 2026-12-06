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
