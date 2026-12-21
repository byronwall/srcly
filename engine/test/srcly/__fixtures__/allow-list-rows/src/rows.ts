// One guard per allow-list row of unprovenNonNull. Every guarded type holds no null, so the type alone says
// impossible; `possible` means the row must find a reason the value can still be missing at run time.
import * as ns from "./other";

type Row = { id: string };
const rows: string[] = [];
const matrix: string[][] = [];
const raw: unknown = JSON.parse("[]");
declare const VERSION: string;

function at(i: number) {
  return rows[i];
}
export const a1 = at(0) ?? "x"; // expect: possible

const first = rows[0];
export const a2 = first ?? "x"; // expect: possible

async function firstAsync() {
  return rows[0];
}
export async function a3() {
  return (await firstAsync()) ?? "x"; // expect: possible
}

export const a4 = (rows[0] satisfies string) ?? "x"; // expect: possible
export const a5 = (raw as [Row])[0]?.id; // expect: possible

const self = { name: "n" };
export const a6 = self.name ?? "x"; // expect: possible

export function a7(u: Record<string, string> | { a: string }) {
  return u.a ?? "x"; // expect: possible
}

class Box<T> {
  constructor(public value: T) {}
}
export const a8 = new Box<string>("a").value ?? "x"; // expect: possible
export const a9 = new Box("a").value ?? "x"; // expect: impossible

const l1 = rows[0] || rows[1];
export const b1 = l1 ?? "x"; // expect: possible
const l2 = rows[0] ?? rows[1]; // expect: possible
export const b2 = l2 ?? "x"; // expect: possible
const l3 = rows.length > 0 && rows[0];
export const b3 = l3 ?? "x"; // expect: possible

let cur = "";
export const b4 = (cur = rows[0]) ?? "x"; // expect: possible
const c1 = Math.random() ? rows[0] : "a";
export const b6 = c1 ?? "x"; // expect: possible

function wrap<T>(value: T): T {
  return value;
}
export const c2 = wrap<string>("a") ?? "x"; // expect: possible
export const c2b = wrap("a") ?? "x"; // expect: impossible

export function c4([head]: string[]) {
  return head ?? "x"; // expect: possible
}
export function c5() {
  for (const [h] of matrix) return h ?? "x"; // expect: possible
  return "";
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- the row under test is an untyped source
export function c6(o: any) {
  const { id }: { id: string } = o;
  return id ?? "x"; // expect: possible
}
export function c7() {
  const { id } = raw as Row;
  return id ?? "x"; // expect: possible
}
export function c8(rec: Record<string, string>, k: string) {
  const { [k]: v } = rec;
  return v ?? "x"; // expect: possible
}
export const c9 = VERSION ?? "dev"; // expect: possible
export const c10 = ns.x ?? "x"; // expect: possible

function rec(n: number): string {
  return n > 0 ? rec(n - 1) : "a";
}
export const d1 = rec(3) ?? "x"; // expect: possible

// Rows the proof must keep: each value here is never missing.
const lit = Math.random() ? "a" : `b${cur}`;
export const e1 = lit ?? "x"; // expect: impossible
export function e2(p: Row) {
  return p.id ?? "x"; // expect: impossible
}
const { id: fromRow } = { id: "a" } as Row;
export const e5 = fromRow ?? "x"; // expect: possible
