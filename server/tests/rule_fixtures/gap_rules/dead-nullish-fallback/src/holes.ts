// Holes found in review (#762, #672 to #675): each `??` or `?.` here runs. A line that ends in
// "flagged" keeps a proven case beside them.
import { editor } from "./editor";

type Entry = { status: "pending" | "done" };
declare function untrack<T>(fn: () => T): T;
declare const cache: Record<string, Entry>;
const passThrough = <T,>(fn: () => T): T => fn();

// #762: a library or generic call that returns its callback's result.
export function ensure(key: string, entry: Entry) {
  const current = untrack(() => cache[key]);
  const a = current?.status; // untrack returns the lookup
  const b = passThrough(() => cache[key])?.status; // a generic pass-through
  const c = untrack(() => entry)?.status; // flagged
  return { a, b, c };
}

// #672: an alias, an overload, an object property.
function first(rows: Entry[]): Entry {
  return rows[0];
}
const pick = first;
function only(rows: Entry[]): Entry;
function only(rows: Entry[], at: number): Entry;
function only(rows: Entry[], at = 0): Entry {
  return rows[at];
}
const helpers = { head: (rows: Entry[]): Entry => rows[0] };
export function aliases(rows: Entry[], entry: Entry) {
  const a = pick(rows)?.status; // an alias of a function that returns a lookup
  const b = only(rows)?.status; // an overload whose body returns a lookup
  const c = helpers.head(rows)?.status; // an object property arrow
  const named = (): Entry => entry;
  const keep = named;
  const d = keep()?.status; // flagged
  return { a, b, c, d };
}

// #673: a later write replaces a trusted initial value.
export function rewritten(text: string, entry: Entry) {
  let doc: Entry = { status: "done" };
  doc = JSON.parse(text);
  const a = doc.status ?? "pending"; // a later JSON.parse write
  let kept: Entry = { status: "done" };
  kept = entry;
  const b = kept.status ?? "pending"; // flagged
  return { a, b };
}

// #674: a parameter default.
declare const env: Record<string, string>;
export function read(name = env.NAME) {
  return name ?? "default"; // the default is a record lookup
}
export function readLocal(name = "x") {
  return name ?? "default"; // flagged
}

// #675: a member that only a module augmentation declares.
declare module "./editor" {
  interface Storage {
    image: { upload(): void };
  }
}
export function plugins() {
  editor.storage.image?.upload(); // the plugin may not be installed
  return editor.storage.core?.ready; // flagged
}
