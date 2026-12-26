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

// #1043: other code can clear `view.open` while this function waits.
const view: { open: { key: string; at: number } | null; readonly pinned: Doc | null } = { open: null, pinned: null };
declare function save(key: string): Promise<void>;
export const close = () => { view.open = null; };
export async function afterAwait(other: { key: string; at: number }) {
  if (!view.open || !view.pinned) return;
  const open = view.open;
  const before = view.open?.key; // flagged
  try {
    await save(open.key);
    if (view.open?.key === open.key) return before; // the await let `close` run
  } catch {
    if (view.open?.key === open.key) return null; // so does a rejection
  }
  const kept = open?.key; // flagged
  const pinned = view.pinned?.title; // flagged
  view.open = other;
  close();
  const called = view.open?.key; // a project function cleared it
  return { kept, pinned, called };
}
export async function inLoop(keys: string[]) {
  if (!view.open) return;
  for (const key of keys) {
    if (view.open?.key === key) return; // the loop awaits below, then runs this again
    await save(key);
  }
}

// #1044: a parameter is as unproven as what a caller passes.
function select(row: Doc) {
  return row?.title; // `selectFirst` passes a lookup
}
function selectKnown(row: Doc) {
  return row?.title; // flagged
}
function depth(node: Doc): number {
  return node?.tags.length + (node.parent ? depth(node.parent) : 0); // flagged
}
export const selectFirst = (list: Doc[], pair: [Doc, ...Doc[]]) => [select(list[0]), selectKnown(pair[0]), depth(loadDoc("a"))];

// A check that controls the read is a fresh proof; a caller's check proves the value is there, not its shape.
export async function checkedAgain(key: string) {
  if (!view.open) return;
  await save(key);
  if (!view.open) return;
  const a = view.open?.key; // flagged
  if (key === "x") return a;
  await save(key);
  return view.open ? view.open?.at : 0; // flagged
}
export async function mentionedAgain(key: string) {
  if (!view.open) return;
  await save(key);
  if (key === view.open?.key || key) return view.open?.at; // an `||` proves neither side
}
export function queuedAfter() {
  if (!view.open) return;
  queueMicrotask(close);
  return view.open?.at; // flagged
}
function shown(row: Doc, notes: Doc) {
  const tags = notes.tags?.length; // `notes` came from a cast: it is there, its fields may not be
  return `${row?.title} ${tags}`; // flagged
}
export function showFirst(list: Doc[], text: string) {
  const first = list[0], notes = JSON.parse(text) as Doc;
  if (!first) return "";
  return notes ? shown(first, notes) : "";
}

// #1218: a check that does not prove the value is there.
declare const other: Doc[];
declare const wide: { open: Doc | null | undefined; title: string };
const clear = () => { view.open = null; rows.length = 0; return true; };
function pickLoose(row: Doc) {
  return row.tags?.length; // the caller checked an element of an `any[]`: its fields are unknown
}
function pickLate(row: Doc) {
  return row?.title; // the caller's `await` can empty the list after its check
}
function pickOpen(open: { key: string }) {
  return open?.key; // so can its `await` clear a property
}
function pickSame(row: Doc) {
  return row?.title; // two lookups are equal when both are missing
}
function pickChecked(row: Doc) {
  return row?.title; // flagged
}
export async function callers(loose: any[], list: Doc[], id: string) {
  if (loose[0]) pickLoose(loose[0]);
  if (list[0]) {
    await save(id);
    pickLate(list[0]);
  }
  if (view.open) {
    await save(id);
    pickOpen(view.open);
  }
  if (list[0] === other[0]) pickSame(list[0]);
  if (list[1] !== undefined) pickChecked(list[1]);
  if (list[2]?.id === id) pickChecked(list[2]);
  if (list[3].id === other[3].id) pickChecked(list[3]);
}
export function clearedInTheCheck() {
  if (view.open && clear()) return view.open?.key; // `clear` ran after the check
  if (clear() && view.open) return view.open?.key; // flagged
  return "";
}
export async function weakerCheckAfter(key: string) {
  if (!wide.open) return;
  await save(key);
  if (wide.open !== undefined) return wide.open?.title; // null is not left out, and the first check is old
}
export async function fullCheckAfter(key: string) {
  if (!wide.open) return;
  await save(key);
  if (wide.open != null) return wide.open?.title; // flagged
}

// A `let` written through a pattern holds what a lookup gave.
export function swapped(list: Doc[], source: Record<string, Doc>) {
  let first = loadDoc("a"), named = loadDoc("b"), kept = loadDoc("c");
  [first] = list;
  ({ named } = source);
  kept = loadDoc("d");
  const titles = [first?.title, named?.title];
  return [...titles, kept?.title]; // flagged
}
// Each kind of check that proves the value, then the ones that look like it and do not.
class Page { title = ""; }
const isDoc = (row: unknown): row is Doc => typeof row === "object" && row !== null;
function pickPage(page: Page) {
  return page?.title; // flagged
}
function pickText(text: string) {
  return text?.length; // flagged
}
function pickMaybe(text: string | object) {
  return text?.toString(); // `typeof` gives "object" for null too
}
function pickNull(row: Doc) {
  return row?.title; // `!== null` leaves undefined, which a missed lookup gives
}
function pickEither(row: Doc) {
  return row?.title; // the other side of `||` can let the caller through
}
function pickOther(row: Doc) {
  return row?.title; // an equality that failed proves nothing
}
export function kinds(pages: Page[], texts: string[], mixed: (string | object)[], list: Doc[]) {
  if (pages[0] instanceof Page) pickPage(pages[0]);
  if (typeof texts[0] === "string") pickText(texts[0]);
  if (typeof mixed[0] === "object") pickMaybe(mixed[0]);
  if (list[4] !== null) pickNull(list[4]);
  if (isDoc(list[5])) pickChecked(list[5]);
  if (list[6] || texts.length) pickEither(list[6]);
  if (list[7]?.id === "a") return;
  else pickOther(list[7]);
}
export function nested(list: Doc[], source: { named: Doc[]; one: Doc }) {
  let first = loadDoc("a"), named = loadDoc("b"), late = loadDoc("c");
  [first = named] = list;
  ({ named: [named], one: late } = source);
  return [first?.title, named?.title, late?.title];
}
