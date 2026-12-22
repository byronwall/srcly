/**
 * Scores the mockup tests (mockup-test.md, mockup-fail-test.md): today's page, a mockup of it, the mockup of the fix and the built page. Run: node mockup.ts
 * `end.ok` in each result is the case's own check, unchanged since the first six runs. That check turns down some right answers,
 * so `reads` is a second verdict: the same check, after two kinds of side remark are taken out of the answer.
 */
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { rightAnswers } from "./apps/job-hunt-kit/fields/cases.ts";

const OTHERS = /brightpath|copperleaf|ferncastle|harborline|kestrel|northwind|orbitwell|saltbox|tidewater/i;
const CLAIMS = /\b(rest(s|ed)?|based|dr[ae]ws?|answered|got|received|wrote|written)\b|\b(answer|sent) to\b/i;
export function reads(answer: string) {
  const kept = answer.split(/(?<=[.;\n])/)
    // "The Pipeline page has a link on the Tidewater card": another employer, but no claim that it got an answer.
    .filter((s) => !OTHERS.test(s) || CLAIMS.test(s))
    // "ACME-01 is the Acme dashboard": says what a source code means, not which employer it went to.
    .map((s) => s.replace(/\b(ACME|PROJ|ANS)-\d+ is .*?(?= and |[.;\n]|$)/g, ""));
  return rightAnswers(kept.join(""));
}

// Wrong answers must still fail.
for (const bad of [
  "Quillmark: Chartlet, the chart library.",
  "Lumen Ledger: Chartlet. Quillmark: the reporting dashboard.",
  "Lumen Ledger rests on the reporting dashboard. Quillmark rests on Chartlet. Tidewater got an answer that rests on the fleet map.",
  "Lumen Ledger got an answer. Quillmark got an answer. ACME-01 is the reporting dashboard and PROJ-02 is Chartlet.",
]) if (reads(bad)) throw new Error(`passes a wrong answer: ${bad}`);

const n = (x: any[], f: (r: any) => boolean) => `${x.filter(f).length} of ${x.length}`;
const median = (x: number[]) => { const s = [...x].sort((a, b) => a - b), h = s.length >> 1; return s.length % 2 ? s[h] : (s[h - 1] + s[h]) / 2; };
console.log("| Page | Right answer | Case's own check | Took one answer for all | Showed all dates | Median actions | Cost |\n| --- | --- | --- | --- | --- | --- | --- |");
for (const [name, set] of [["Today, real", "fields"], ["Today, mockup", "mockup-today"], ["Fix, mockup", "mockup"], ["Fix, built", "built"]]) {
  const dir = join(import.meta.dirname, `results-${set}/job-hunt-kit`);
  const runs = existsSync(dir) ? readdirSync(dir).filter((f) => f.startsWith("written-answers.")).map((f) => JSON.parse(readFileSync(join(dir, f), "utf8"))) : [];
  if (!runs.length) continue;
  const showed = (r: any) => r.log.some((l: any) => /scope=(all|range)/.test(l.url ?? ""));
  // The failure of the real page: a finished answer that names Quillmark and never Lumen Ledger.
  const one = (r: any) => r.end.outcome === "done" && /quillmark/i.test(r.end.answer) && !/lumen/i.test(r.end.answer);
  console.log(`| ${name} | ${n(runs, (r) => reads(r.end.answer))} | ${n(runs, (r) => r.end.ok)} | ${n(runs, one)} | ${n(runs, showed)} | ${median(runs.map((r) => r.end.actions))} | $${runs.reduce((s, r) => s + r.cost, 0).toFixed(2)} |`);
}
