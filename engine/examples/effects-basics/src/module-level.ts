// A module's top level is its own effects unit (`directEffects` on a source file).
// I/O there is an I/O site; a write there to the module's own state is its
// initialization, not an outside write. The same writes inside a function are.
export const cache = new Map<string, string>();
let loaded = false;
loaded = true;
console.log("module loaded");

export function remember(key: string, value: string) {
  cache.set(key, value);
  loaded = true;
}

export function isLoaded() {
  return loaded;
}
