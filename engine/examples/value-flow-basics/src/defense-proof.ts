// Impossible defenses need a proof (`unprovenNonNull` in source-defenses.ts).
// Every guard here is a `??` or a `?.` read whose guarded value has a type with
// no null or undefined in it. The comment on each line is what `defenseRecord`
// must answer: `impossible` only when the code proves the value is there, else
// the boundary that leaves it open, one answer per guard in source order.

import { createMemo, createSignal } from "solid-js";

type Row = { kind: string; node: { path: string } };
type Point = [number, number];

function pick<T>(items: unknown[]): T {
  return items[0] as T;
}

function make(): Row {
  return { kind: "made", node: { path: "" } };
}

class Holder {
  field!: Row;
  read() {
    return this.field?.kind; // expect: asserted-type boundary
  }
}

export function proofs(rows: Row[], byKey: Record<string, Row>, pair: Point, row: Row, input: unknown) {
  const out: unknown[] = [new Holder().read()];
  const local = row.kind;
  const raw: Row = JSON.parse("{}");
  const { anything } = byKey;
  const [first] = rows;
  const at = (index: number) => rows[index];
  let current = row;
  current = rows.length ? row : row;
  for (const item of rows) out.push(item?.kind); // expect: impossible

  out.push(row.kind ?? "none"); // expect: impossible
  out.push(row?.kind); // expect: impossible
  out.push(pair[0] ?? 0); // expect: impossible
  out.push(row["kind"] ?? ""); // expect: impossible
  out.push(row.kind.trim() ?? ""); // expect: impossible
  out.push(local ?? ""); // expect: impossible
  out.push(make()?.kind); // expect: impossible
  out.push((row.kind || "x") ?? ""); // expect: impossible

  out.push(rows[0]?.kind); // expect: parser-boundary fallback
  out.push(rows[rows.length - 1]?.kind); // expect: unchecked-index boundary
  out.push(byKey[row.kind] ?? row); // expect: unchecked-index boundary
  out.push(byKey.anything?.kind); // expect: unchecked-index boundary
  out.push(rows[0]?.node.path ?? ""); // expect: unchecked-index boundary; parser-boundary fallback
  out.push(anything ?? row); // expect: unchecked-index boundary
  out.push(first?.kind); // expect: unchecked-index boundary
  out.push(at(1)?.kind); // expect: unchecked-index boundary
  out.push((input as Row)?.kind); // expect: asserted-type boundary
  out.push((input as Row).kind ?? ""); // expect: asserted-type boundary
  out.push(row!.kind ?? ""); // expect: asserted-type boundary
  out.push(pick<Row>(rows)?.kind); // expect: asserted-type boundary
  out.push(current?.kind); // expect: reassigned-binding boundary
  out.push(raw?.kind); // expect: untyped-source boundary
  out.push(globalThis.document?.title); // expect: ambient-global boundary
  out.push(window.location?.href); // expect: ambient-global boundary
  out.push(document?.title); // expect: ambient-global boundary
  out.push(document.body?.tagName); // expect: host-api boundary
  out.push(String.raw`x` ?? ""); // expect: unclassified boundary
  return out;
}

// TASK-0191 break-it X1: a method call's receiver is read as a property's is.
export function methodCalls(names: string[], i: number, row: Row) {
  return [names[i]?.trim() ?? "fallback", row.kind?.trim() ?? ""]; // expect: unchecked-index boundary; unchecked-index boundary; impossible; impossible
}

// TASK-0191 break-it X6: an optional call reads its callee as a value. A `Record` table can miss a key, so the
// fallback runs; a declared entry is always there.
type Handler = (edges: number[]) => number[];
const handlers = { run: (edges: number[]) => edges };
export function tableCalls(table: Record<number, Handler>, state: number, edges: number[]) {
  const missing = table[state]?.(edges) ?? []; // expect: unchecked-index boundary
  const declared = handlers.run?.(edges) ?? []; // expect: impossible
  const literal = handlers["run"]?.(edges) ?? []; // expect: impossible
  return [missing, declared, literal];
}

// TASK-0191 break-it C5: calling a library accessor reads what its first-party function returns. The list starts
// empty, so the memo's index read is missing until it loads.
export function accessors(row: Row) {
  const [list] = createSignal<Row[]>([]);
  const preset = createMemo(() => list()[0]);
  const same = createMemo(() => row);
  return [preset()?.kind ?? "none", same()?.kind]; // expect: unchecked-index boundary; unchecked-index boundary; impossible
}

// TASK-0191 break-it C2: a check narrowed a nullable field; code ran before the second read, so it can be null again.
const diff = { pr: null as Row | null };
declare function post(): Promise<void>;
export async function narrowed() {
  if (!diff.pr) return "";
  const before = diff.pr?.kind; // expect: impossible
  await post();
  return diff.pr?.kind ?? before; // expect: narrowed-field boundary; narrowed-field boundary
}

// TASK-0191 break-it X2: the lib types `JSON.stringify` as `string`, but it returns undefined for undefined, a
// function or a symbol. A value whose type holds none of those is always text.
const codec = { stringify: (value: unknown) => String(value) };
export function stringified<T>(row: Row, rows: Row[], i: number, maybe: Row | undefined, input: unknown, generic: T, keep: (key: string, value: unknown) => unknown) {
  const out: string[] = [];
  out.push(JSON.stringify(row) ?? "null"); // expect: impossible
  out.push(JSON.stringify(row.kind, null, 2) ?? "null"); // expect: impossible
  out.push(JSON.stringify(row, ["kind"]) ?? "null"); // expect: impossible
  out.push(codec.stringify(input) ?? "null"); // expect: impossible
  out.push(JSON.stringify(maybe) ?? "null"); // expect: host-api boundary
  if (maybe) out.push(JSON.stringify(maybe) ?? "null"); // expect: impossible
  out.push(JSON.stringify(input) ?? "null"); // expect: host-api boundary
  out.push(JSON.stringify(generic) ?? "null"); // expect: host-api boundary
  out.push(JSON.stringify(() => row) ?? "null"); // expect: host-api boundary
  out.push(JSON.stringify(row, keep) ?? "null"); // expect: host-api boundary
  out.push(JSON.stringify(rows[i]) ?? "null"); // expect: unchecked-index boundary
  return out;
}
