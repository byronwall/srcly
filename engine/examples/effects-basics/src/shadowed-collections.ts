// A first-party class named `Map`: only TypeScript's lib `Map` is known to be fresh, so who owns this one's entries is not known.
class Map<K, V> extends globalThis.Map<K, V> {}

export function shadowedMapThenSet(key: string) {
  const entries = new Map<string, number>();
  entries.set(key, 1);
  return entries;
}
