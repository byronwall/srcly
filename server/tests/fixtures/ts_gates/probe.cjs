// node probe.cjs <typescript.js>: for each boolean compiler option, the TS codes this corpus reports with the
// option on (allowUnreachableCode and allowUnusedLabels: false) and not with every option off. Read by
// test_ts_gates.py, which holds typescript.GATED to what TypeScript itself does.
const ts = require(process.argv[2]);
const corpus = {
  "unusedLocal.ts": "export function f() { const a = 1; }",
  "unusedParam.ts": "export function f(a: number) { return 1; }",
  "unusedImport.ts": "import { x } from './m';\nimport { y, z } from './m';\nexport {};",
  "m.ts": "export const x = 1, y = 2, z = 3;",
  "unusedType.ts": "type T = number; interface I {} export {};",
  "unusedPrivate.ts": "export class C { private p = 1; constructor(private q: number) {} }",
  "destructLocal.ts": "declare const o: { a: number; b: number };\nexport function f() { const { a, b } = o; }",
  "destructParam.ts": "export function f({ a, b }: { a: number; b: number }) { return 1; }",
  "allVars.ts": "export function f() { let a = 1, b = 2; }",
  "typeParams.ts": "export function f<T>() {}\nexport function g<T, U>() {}",
  "unreachable.ts": "export function f() { return 1; let x = 2; }",
  "label.ts": "export function f() { l: for (;;) { break; } }",
  "comma.ts": "declare const a: number;\nexport const v = (a, 2);",
  "implicitReturns.ts": "export function f(a: boolean) { if (a) return 1; }",
  "fallthrough.ts": "export function f(a: number) { let r = 0; switch (a) { case 1: r = 1; case 2: r = 2; break; } return r; }",
  "override.ts": "class B { m() {} n = 1; constructor(public p: number) {} }\nexport class C extends B { m() {} n = 2; constructor(public p: number) { super(p); } }\nabstract class A { abstract a(): void; }\nexport class D extends A { a() {} }",
  "indexAccess.ts": "declare const o: { [k: string]: number };\nexport const v = o.x;",
  "nullish.ts": "declare const s: string | undefined; declare const n: string | null; declare const u: undefined | null | string;\nexport const a = s.length, b = n.length, c = u.length;\ndeclare const o: { p?: { q: number } }; export const d = o.p.q;\ndeclare const fn: (() => void) | undefined; fn();\nexport function g() { let x: string; return x.length; }",
  "propInit.ts": "export class C { p: number; }",
  "implicitAny.ts": "export function f(a) { return a; }\nexport function g({ b }) { return b; }\nexport let h;\nh = 1;\nexport const k = ({} as { [x: string]: number })[Symbol.iterator as any];\nconst o = { a: 1 }; export const m = o['b' as string];\nimport * as nope from 'no-such-module-xyz'; export { nope };",
  "implicitThis.ts": "export function f() { return this.x; }",
  "exactOpt.ts": "interface O { a?: number }\ndeclare const u: number | undefined;\nexport const o: O = { a: u };\nexport function f(o: O) {}\nf({ a: u });\ndeclare let p: O; p.a = u;",
  "catchVar.ts": "export function f() { try {} catch (e) { return e.message; } }",
  "uncheckedIndex.ts": "declare const arr: number[];\nexport const v: number = arr[0];\nexport const w = arr[0].toFixed();",
  "bindCall.ts": "function f(a: number) { return a; }\nexport const v = f.call(undefined, 'x');",
  "fnTypes.ts": "declare let f: (a: string | number) => void;\ndeclare let g: (a: string) => void;\nf = g;",
  "builtinIter.ts": "declare const it: IterableIterator<number>;\nexport const r = it.next();\nconst n: number = r.value;",
  "verbatim.ts": "import { I } from './types';\nexport const v: I = { a: 1 };",
  "types.ts": "export interface I { a: number }",
  "reexport.ts": "export { I } from './types';",
  "enum.ts": "export enum E { A }\nexport namespace N { export const x = 1; }",
  "sideEffect.ts": "import 'no-such-side-effect-xyz';",
  "decl.ts": "export function f() { return 1; }",
  "verbatimType.ts": "import { I, v } from './types2';\nexport const w: I = { a: v };",
  "types2.ts": "export interface I { a: number }\nexport const v = 1;",
  "reexportType.ts": "import { I } from './types2';\nexport { I };",
  "constEnum.ts": "declare const enum CE { A = 1 }\nexport const ce = CE.A;",
  "thisArrow.ts": "export const f = () => this;",
};
const host = (opts) => {
  const h = ts.createCompilerHost(opts);
  const orig = h.getSourceFile;
  h.getSourceFile = (n, l) => (corpus[n.replace(/^\.\//, "")] !== undefined ? ts.createSourceFile(n, corpus[n.replace(/^\.\//, "")], l) : orig(n, l));
  h.fileExists = (n) => corpus[n.replace(/^\.\//, "")] !== undefined || ts.sys.fileExists(n);
  h.readFile = (n) => corpus[n.replace(/^\.\//, "")] ?? ts.sys.readFile(n);
  return h;
};
const base = { noEmit: true, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler, strict: false, skipLibCheck: true, lib: ["lib.es2022.d.ts"], types: [] };
const codes = (opts) => {
  const p = ts.createProgram(Object.keys(corpus), opts, host(opts));
  const out = new Map();
  for (const d of ts.getPreEmitDiagnostics(p)) { const k = `TS${d.code}`; const f = d.file ? d.file.fileName : "-"; if (!out.has(k)) out.set(k, new Set()); out.get(k).add(f); }
  return out;
};
const off = codes(base);
const result = {};
const flips = { allowUnreachableCode: false, allowUnusedLabels: false };
const options = ts.optionDeclarations.filter((o) => o.type === "boolean" && o.category && ["Type Checking", "Interop Constraints", "Modules", "Backwards Compatibility"].includes(o.category.message)).map((o) => o.name);
for (const name of options) {
  const on = codes({ ...base, [name]: name in flips ? flips[name] : true, ...(name === "strictPropertyInitialization" ? { strictNullChecks: true } : {}), ...(name === "exactOptionalPropertyTypes" ? { strictNullChecks: true } : {}), ...(name === "isolatedDeclarations" ? { declaration: true } : {}) });
  const added = [...on.keys()].filter((k) => !off.has(k) || [...on.get(k)].some((f) => !off.get(k).has(f)));
  const gone = [...off.keys()].filter((k) => !on.has(k));
  if (added.length || gone.length) result[name] = { added: added.map((k) => `${k}@${[...on.get(k)].filter((f) => !off.get(k)?.has(f)).join("+")}`), gone };
}
console.log(JSON.stringify({ version: ts.version, baseline: [...off.keys()].sort(), result, typeChecking: ts.optionDeclarations.filter((o) => o.category && o.category.message === "Type Checking").map((o) => o.name), unnecessary: Object.values(ts.Diagnostics).filter((d) => d.reportsUnnecessary && d.category === 1).map((d) => `TS${d.code}`) }, null, 1));
