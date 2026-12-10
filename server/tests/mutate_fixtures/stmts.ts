// The statement and literal operators (tests/test_mutate.py lists the mutants each line must give).
const BARE = /^[a-z0-9]+$/;
const LIMIT = 3;

export async function save(store: Store, key: string, items: Item[]): Promise<string | boolean> {
  console.log("saving", key);
  await store.flush();
  store.write(key, items);
  try {
    store.commit();
  } catch (e) {
    store.rollback();
    throw e;
  }
  if (!BARE.test(key) || items.length > LIMIT) {
    throw new Error(`bad key ${key}`);
  }
  return items.some((i) => i.ok) && key !== "" && true;
}
