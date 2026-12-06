// dead-nullish-fallback: `a ?? b` or `a?.b` where the checker's type of `a`
// has no null or undefined. A line that ends in "flagged" is a finding; every
// other `??` and `?.` here is a skip case.

type Doc = { id: string; title: string; tags: string[]; note?: string; parent: Doc | null };
declare function loadDoc(id: string): Doc;
declare function findDoc(id: string): Doc | undefined;
declare const rows: Doc[];
declare const byId: Record<string, Doc>;
declare const env: { [key: string]: string };
declare function parse(text: string): unknown;

export function deadFallbacks(id: string) {
  const doc = loadDoc(id);
  const title = doc.title ?? "Untitled"; // flagged
  const count = doc.tags?.length; // flagged
  const first = doc.tags.map((t) => t.trim())?.[0]; // flagged
  const size = loadDoc(id)?.title.length; // flagged
  return { title, count, first, size };
}

export function liveFallbacks(id: string) {
  const maybe = findDoc(id);
  const a = maybe?.title ?? "none"; // the type has undefined
  const b = loadDoc(id).note ?? ""; // optional field
  const c = loadDoc(id).parent?.title; // null in the union
  return { a, b, c };
}

export function lookups(key: string) {
  const a = rows[0]?.title; // index lookup
  const b = byId[key] ?? null; // record lookup
  const c = env.API_URL ?? "http://localhost"; // index signature
  const [head] = rows;
  const d = head?.id; // array destructuring is an index lookup
  const e = byId[key]?.title ?? rows[1]?.title ?? "none"; // a chain whose parts are lookups
  const f = (key ? byId[key] : rows[0])?.title; // either branch is a lookup
  return { a, b, c, d, e, f };
}

export function casts(text: string) {
  const a = (parse(text) as Doc)?.title; // through a cast
  const doc = parse(text) as Doc;
  const b = doc.title ?? "x"; // through a cast, one step back
  const c = findDoc(text)!.title ?? "y"; // through a non-null assertion
  const d = (parse(text) as any)?.title; // any
  return { a, b, c, d };
}

export function libraryMembers(el: HTMLElement) {
  const a = window.matchMedia?.("(prefers-color-scheme: dark)"); // a lib.d.ts member: a feature check
  const b = el.textContent ?? ""; // a lib.d.ts member
  return { a, b };
}

let viewport!: HTMLDivElement;
export const width = () => viewport?.clientWidth; // definite assignment asserts the value

export async function saveRange(input: { start: string }) {
  "use server";
  return input?.start; // a server function's input is not checked against its type
}

export function moreLookups(key: string, items: Doc[]) {
  const a = (items.length > 1 ? items[1] : items[0])?.title ?? null; // a lookup behind ?:
  const { title } = byId[key];
  const b = title ?? "none"; // destructured from a record lookup
  const coarse = window.matchMedia?.("(pointer: coarse)");
  const c = coarse?.matches; // the result of a feature check
  const d = JSON.stringify(items[0]) ?? "null"; // JSON.stringify(undefined) is undefined
  return { a, b, c, d };
}

export class Widget {
  element!: { remove(): void };
  dispose() {
    this.element?.remove(); // a `!` field can be unset
  }
}

export function annotated(text: string) {
  const payload: Doc = JSON.parse(text);
  return payload.title ?? "untitled"; // any under an annotation
}

export async function filtered({ filter }: { filter: string }) {
  "use server";
  return filter ?? "default"; // a destructured server input
}

export function generic<T>(value: T, fallback: T) {
  return value ?? fallback; // a type parameter can be null
}

// Codex round 2 repros.
const memo = <T,>(fn: () => T) => fn;
export function returns(rows: Doc[], props_: Doc[]) {
  const first = () => rows[0];
  const a = first()?.title; // a local function returns a lookup
  const group = memo(() => props_[0]);
  const b = group()?.id; // a memo callback returns a lookup
  return { a, b };
}

const handlers: Record<string, () => string> = {};
export function optionalCalls(name: string) {
  const a = handlers[name]?.() ?? "unhandled"; // an optional call on a lookup
  const mm = window.matchMedia;
  const b = mm?.("(pointer: fine)")?.matches; // an alias of a feature check
  return { a, b };
}

const strings: Record<string, string> = {};
export function moreDestructuring(enabled: boolean) {
  const { title } = strings;
  const a = title ?? "untitled"; // destructured from a record
  const { id = strings.missing } = { id: undefined as string | undefined };
  const b = id ?? "none"; // a default from a record
  const c = (enabled && strings.missing) ?? "off"; // && passes the lookup through
  return { a, b, c };
}

export async function awaitedJson(response: { json(): Promise<any> }) {
  const item: Doc = await response.json();
  return item.title ?? "untitled"; // awaited any
}

export class Holder {
  data: Doc = JSON.parse("{}");
  title() {
    return this.data.title ?? "untitled"; // a field initialized from any
  }
}

export function spelled(value: unknown) {
  const encode = JSON.stringify;
  const a = encode(value) ?? "null"; // an alias of JSON.stringify
  const b = globalThis.JSON.stringify(value) ?? "null"; // qualified JSON.stringify
  return { a, b };
}

export function stillDead(doc: Doc, rows: Doc[]) {
  const named = () => doc.title;
  const a = named() ?? "x"; // flagged
  const b = rows.map((r) => r.title)?.length; // flagged
  return { a, b };
}
