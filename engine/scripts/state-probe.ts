import fs from "node:fs";
import path from "node:path";
import { stateSignalsOp } from "../src/srcly/ops/state-signals";
import { createEngineSession } from "../src/srcly/session";

// `stateSignals` on one root at product scale: counts per rule, the top
// clusters, every token finding and status, and the time it took.
//   pnpm state-probe --root <repo> [--top 10] [--json out.json]
const args = new Map<string, string>();
for (let i = 2; i < process.argv.length; i += 2) args.set(process.argv[i].replace(/^--/, ""), process.argv[i + 1]);
const root = path.resolve(args.get("root") ?? ".");
const top = Number(args.get("top") ?? 10);

const t0 = Date.now();
const session = createEngineSession({ root, source: ".", tsconfig: null, typescriptFrom: root });
session.tier1();
const buildMs = Date.now() - t0;
const t1 = Date.now();
const result = stateSignalsOp(session, {});
const walkMs = Date.now() - t1;
if (args.has("json")) fs.writeFileSync(args.get("json")!, JSON.stringify(result, null, 1));

const fn = (f: { name: string; line: number }) => `${f.name}:${f.line}`;
console.log(JSON.stringify({ root, buildMs, walkMs, ...result.counts }));
console.log("\n## Rule A: state clusters");
for (const c of result.clusters.slice(0, top)) {
  console.log(`${String(c.score).padStart(4)} ${c.file}\n       slots: ${c.slots.join(", ")}\n       by: ${c.writers.map((w) => `${w.name}(${w.slots.length})`).join(" ")}`);
}
console.log("\n## Rule B: token guards");
for (const t of result.tokens) {
  console.log(`${t.file}  token ${t.token}  bumped by ${t.bumpers.map(fn).join(", ")}`);
  for (const f of [...t.findings].sort((a, b) => Number(b.stuck) - Number(a.stuck))) console.log(`   ${f.stuck ? "STUCK" : "stale"} ${f.slot} (in ${fn(f.writer)}) not reset by ${f.missing.map(fn).join(", ")}`);
}
console.log("\n## Rule C: overloaded status cells");
for (const s of result.statuses) console.log(`${s.file}  ${s.cell}: ${s.values.length} values, ${s.writers} writers`);
console.log("\n## Rule D: late answers");
for (const l of result.lateAnswers) console.log(`${l.file}:${l.lines.join(",")}  ${l.slot} (in ${fn(l.writer)}) run by ${l.runs.map(fn).join(", ")}${l.checked ? "; checks its other writes" : ""}`);
