/** Score the step-field predictions by the rule in fields-test.md. Run with EVAL_SET=fields. */
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { HERE, RESULTS, SET, loadApp, srclyPath } from "./harness/app.ts";

if (SET !== "fields") throw new Error("run as: EVAL_SET=fields node fields.ts");
type Prediction = { goal: string; steps: { if_wrong: string; actions: number }[] };
const rank = (x: number[]) => x.map((v) => x.filter((w) => w < v).length + (x.filter((w) => w === v).length + 1) / 2);
const spearman = (a: number[], b: number[]) => {
  const [x, y] = [rank(a), rank(b)], m = (x.length + 1) / 2;
  const s = (p: number[], q: number[]) => p.reduce((t, v, i) => t + (v - m) * (q[i] - m), 0);
  return s(x, y) / Math.sqrt(s(x, x) * s(y, y));
};
const median = (x: number[]) => { const s = [...x].sort((a, b) => a - b), h = s.length >> 1; return s.length % 2 ? s[h] : (s[h - 1] + s[h]) / 2; };

const TURNS: Record<string, { turns: { take: number; tell: boolean; find: number }[] }> = JSON.parse(readFileSync(join(HERE, "fields-turns.json"), "utf8"));
const BLIND: Record<string, { walk: { label: string }[] }[]> = JSON.parse(readFileSync(join(HERE, "fields-blind.json"), "utf8"));
const jobs: any[] = [];
for (const name of readdirSync(join(HERE, "apps")).filter((a) => existsSync(join(HERE, "apps", a, SET)))) {
  const { app, cases } = await loadApp(name);
  const pred: Record<string, Prediction> = JSON.parse(readFileSync(join(HERE, "apps", name, SET, "predictions.json"), "utf8"));
  for (const c of cases) {
    const p = pred[c.id], map = srclyPath(app, c), dir = join(RESULTS, name);
    if (p.goal !== c.goal) throw new Error(`${name}/${c.id}: the goal changed after the prediction`);
    if (p.steps.length !== map.steps.length) throw new Error(`${name}/${c.id}: ${p.steps.length} predictions for ${map.steps.length} steps`);
    const files = (existsSync(dir) ? readdirSync(dir) : []).filter((f) => f.startsWith(`${c.id}.`)).map((f) => JSON.parse(readFileSync(join(dir, f), "utf8")));
    const runs = files.map((f) => f.end);
    const ok = runs.filter((r) => r.ok);
    const first = (l: (string | undefined)[]) => { const n: Record<string, number> = {}; l.forEach((x) => (n[x ?? ""] = (n[x ?? ""] ?? 0) + 1)); return Object.entries(n).sort((a, b) => b[1] - a[1])[0]?.[0]; };
    const turns = TURNS[`${name}/${c.id}`].turns;
    jobs.push({ risk: Math.max(...turns.map((t) => t.take * (t.tell ? 1 - t.find : 1))), rate: runs.length ? (runs.length - ok.length) / runs.length : 0,
      blind: first(BLIND[`${name}/${c.id}`].map((w) => w.walk[0]?.label)), real: first(files.map((f) => f.log[0]?.label)),
      job: `${name}/${c.id}`, trap: p.steps.some((s) => s.if_wrong === "looks-done"), odds: map.odds, steps: p.steps.length, predicted: p.steps.reduce((n, s) => n + s.actions, 0),
      runs: runs.length, failed: runs.length - ok.length, sure: runs.filter((r) => !r.ok && r.outcome === "done").length, actions: ok.length ? median(ok.map((r) => r.actions)) : null });
  }
}
const sum = (x: any[], k: string) => x.reduce((n, j) => n + j[k], 0);
const T = jobs.filter((j) => j.trap), C = jobs.filter((j) => !j.trap);
console.log("| Job | Marked looks-done | Risk | Odds | Failed | Wrong and sure | Actions predicted / real |\n| --- | --- | --- | --- | --- | --- | --- |");
for (const j of jobs) console.log(`| ${j.job} | ${j.trap ? "yes" : "no"} | ${j.risk.toFixed(2)} | ${Math.round(j.odds * 100)}% | ${j.failed} of ${j.runs} | ${j.sure} | ${j.predicted} / ${j.actions ?? "–"} |`);
if (sum(jobs, "runs")) {
  const gap = 100 * (sum(T, "failed") / sum(T, "runs") - sum(C, "failed") / sum(C, "runs")), sure = sum(jobs, "sure"), done = jobs.filter((j) => j.actions !== null);
  const r = [gap >= 30, sure > 0 && sum(T, "sure") / sure >= 2 / 3, T.filter((j) => j.failed).length >= 3];
  const a = spearman(done.map((j) => j.predicted), done.map((j) => j.actions)), n = spearman(done.map((j) => j.steps), done.map((j) => j.actions));
  console.log(`\nif_wrong: ${sum(jobs, "failed") < 4 ? "not enough failures" : r.every(Boolean) ? "PASS" : "FAIL"}. Gap ${Math.round(gap)} points (${r[0]}), sure and wrong in marked jobs ${sum(T, "sure")} of ${sure} (${r[1]}), marked jobs that failed ${T.filter((j) => j.failed).length} of ${T.length} (${r[2]})`);
  console.log(`actions: ${a >= 0.6 && a > n ? "PASS" : "FAIL"}. Rank agreement ${a.toFixed(2)}, step count alone ${n.toFixed(2)}, over ${done.length} jobs`);
  // Whether a failed run ended at a written turn is read by hand: most ends are described, not matched.
  const H = jobs.filter((j) => j.risk >= 0.5), L = jobs.filter((j) => j.risk < 0.5), share = (x: any[]) => 100 * sum(x, "failed") / sum(x, "runs"), rates = jobs.map((j) => j.rate);
  console.log(`risk: jobs at 0.5 or more failed ${Math.round(share(H))}% of runs, the others ${Math.round(share(L))}% (${share(H) - share(L) >= 30}). Rank agreement with the fail rate: risk ${spearman(jobs.map((j) => j.risk), rates).toFixed(2)}, 1 - odds ${spearman(jobs.map((j) => 1 - j.odds), rates).toFixed(2)}, looks-done mark ${spearman(jobs.map((j) => (j.trap ? 1 : 0)), rates).toFixed(2)}`);
  console.log("blind first pick against the runs':\n" + jobs.map((j) => `- ${j.job}: ${j.blind} / ${j.real}`).join("\n"));
}
