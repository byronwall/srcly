/** Compare srcly's odds with the driver runs. Writes results/report.md and results/scores.json. */
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { HERE, loadApp, srclyPath, type Act } from "./harness/app.ts";
import type { Hit } from "./harness/types.ts";

type Run = { case: string; brief: "cold" | "told"; n: number; cost: number; end: { outcome: string; answer: string; ok: boolean; ease: number; hardest: string; actions: number; seconds: number }; log: Act[] };
type Seen = { state: "right" | "wrong" | "other-route" | "not-reached"; extra: number };

/** Looking, reading, getting ready to type and closing a menu are not choices. Everything else is a pick that can be wrong. */
const isPick = (a: Act) => !["scroll", "hover", "type"].includes(a.act) && !(a.act === "click" && a.editable) && a.key !== "Escape";
/** The right target, missed by a few pixels: the next click lands close by and completes a step. The page moved, or the hand did. */
const isSlip = (log: Act[], i: number, firsts: number[]) => {
  const a = log[i], b = log[i + 1];
  return !!b && firsts.includes(i + 1) && a.x !== undefined && b.x !== undefined && Math.hypot(a.x - b.x, a.y! - b.y!) < 40;
};

/** How each step went in one run. `extra` counts the picks between the previous step and this one that did not complete it. */
function walk(run: Run, hits: Hit[], optional: Set<number>): Seen[] {
  const first = hits.map((h, i) => (h.answer ? (h.answer.test(run.end.answer) ? run.log.length : -1) : run.log.findIndex((a) => a.hits?.includes(i))));
  // A pick that completes any step is not a wrong turn, so doing the steps in another order costs nothing.
  const wrong = (from: number, to: number) => run.log.slice(from, to).filter((a, k) => isPick(a) && !first.includes(from + k) && !isSlip(run.log, from + k, first)).length;
  let prev = -1, lost = false;
  return first.map((f, i) => {
    const from = prev;
    if (f < 0) {
      // A finished job without this step took another route. An unfinished one got stuck at the first step it lacks.
      if (run.end.ok) return { state: "other-route", extra: 0 };
      const later = first.slice(i + 1).some((x) => x >= 0);
      if (lost) return { state: "not-reached", extra: 0 };
      if (later || optional.has(i)) return { state: "other-route", extra: 0 };
      lost = true;
      return { state: "wrong", extra: wrong(from + 1, run.log.length) };
    }
    // Reading leaves no trace of when it happened, and a second look is not a mistake, so it is scored on the answer alone.
    // Reached by another route, a right answer says nothing about the mapped screen.
    if (hits[i].answer) return first.slice(0, i).every((x, k) => x >= 0 || hits[k].answer) ? { state: "right", extra: 0 } : { state: "other-route", extra: 0 };
    const extra = wrong(from + 1, f);
    prev = Math.max(prev, f);
    return { state: "right", extra };
  });
}

/** Jeffreys interval on k of n: the 10th and 90th percentile of Beta(k + ½, n − k + ½). */
function interval(k: number, n: number): [number, number] {
  const a = k + 0.5, b = n - k + 0.5, N = 4000;
  const w = Array.from({ length: N }, (_, i) => { const x = (i + 0.5) / N; return x ** (a - 1) * (1 - x) ** (b - 1); });
  const sum = w.reduce((s, x) => s + x, 0);
  let c = 0, lo = 0, hi = 1;
  for (let i = 0; i < N; i++) { const was = c; c += w[i] / sum; if (was < 0.1 && c >= 0.1) lo = (i + 0.5) / N; if (was < 0.9 && c >= 0.9) hi = (i + 0.5) / N; }
  return [lo, hi];
}
const mean = (x: number[]) => (x.length ? x.reduce((s, v) => s + v, 0) / x.length : NaN);
const median = (x: number[]) => [...x].sort((a, b) => a - b)[Math.floor((x.length - 1) / 2)] ?? NaN;
const pct = (x: number | null) => (x === null || Number.isNaN(x) ? "–" : `${Math.round(x * 100)}%`);

const steps: any[] = [], jobs: any[] = [];
for (const name of readdirSync(join(HERE, "apps")).filter((a) => existsSync(join(HERE, "results", a)))) {
  const { app, cases } = await loadApp(name);
  for (const c of cases) {
    const runs: Run[] = readdirSync(join(HERE, "results", name)).filter((f) => f.startsWith(`${c.id}.`)).map((f) => JSON.parse(readFileSync(join(HERE, "results", name, f), "utf8")));
    if (!runs.length) continue;
    const map = srclyPath(app, c);
    // A step that some run skipped and still got the job done is optional, so a run that failed elsewhere is not charged for it.
    const optional = new Set(c.hits.map((_, i) => i).filter((i) => runs.some((r) => r.end.ok && walk(r, c.hits, new Set())[i].state === "other-route")));
    const walks = runs.map((r) => ({ r, w: walk(r, c.hits, optional) }));
    const row: any = { app: name, case: c.id, steps: map.steps.length, off: walks.filter((x) => x.r.end.ok && x.w.some((s) => s.state === "other-route")).length,
      slips: runs.reduce((n, r) => { const f = c.hits.map((_, i) => r.log.findIndex((a) => a.hits?.includes(i))); return n + r.log.filter((a, i) => isPick(a) && isSlip(r.log, i, f)).length; }, 0), odds: map.odds, outcome: map.steps.find((s) => s.outcome)?.outcome };
    for (const b of ["cold", "told"] as const) {
      const rs = runs.filter((r) => r.brief === b), ok = rs.filter((r) => r.end.ok);
      row[b] = { runs: rs.length, done: ok.length, actions: median(ok.map((r) => r.end.actions)), ease: mean(rs.map((r) => r.end.ease)), claimed: rs.filter((r) => !r.end.ok && r.end.outcome === "done").length };
    }
    map.steps.forEach((s, i) => {
      // The fewest picks any run needed: above 0, the step takes more moves than the map says.
      const base = Math.min(...walks.filter((x) => x.w[i].state === "right").map((x) => x.w[i].extra), Infinity);
      const st: any = { app: name, case: c.id, step: i + 1, at: s.at, do: s.do, p: s.p, why: s.why, outcome: s.outcome, hidden: (s as any).hidden, base: Number.isFinite(base) ? base : null };
      for (const b of ["cold", "told", "all"]) {
        const seen = walks.filter((x) => b === "all" || x.r.brief === b).map((x) => x.w[i]);
        const tried = seen.filter((x) => x.state === "right" || x.state === "wrong");
        const right = tried.filter((x) => x.state === "right" && x.extra <= base).length;
        st[b] = { right, tried: tried.length, other: seen.filter((x) => x.state === "other-route").length, never: tried.filter((x) => x.state === "wrong").length };
      }
      const [lo, hi] = interval(st.all.right, st.all.tried);
      st.verdict = s.p === null || !st.all.tried ? "unmeasured" : st.base > 0 ? "everyone needed more" : s.p > hi ? "says easy, is hard" : s.p < lo ? "says hard, is easy" : "fits";
      st.gap = st.all.tried && s.p !== null ? st.all.right / st.all.tried - s.p : null;
      steps.push(st);
    });
    // One clean try: the job done with no extra pick on any step.
    row.clean = walks.filter((x) => x.r.end.ok && x.w.every((s, i) => s.state === "other-route" || s.extra <= (steps.find((t) => t.app === name && t.case === c.id && t.step === i + 1)!.base ?? 0))).length;
    row.runs = runs.length;
    jobs.push(row);
  }
}

/** Does srcly at least put the jobs in the right order? Spearman's rank correlation, ties averaged. */
function ranks() {
  const rank = (x: number[]) => x.map((v) => mean(x.map((w, i) => [w, i]).filter(([w]) => w === v).map(([w]) => x.filter((y) => y < w).length + (x.filter((y) => y === w).length + 1) / 2)));
  const rho = (a: number[], b: number[]) => { const [p, q] = [rank(a), rank(b)], [m, n] = [mean(p), mean(q)]; const s = (u: number[], w: number[], k: number, l: number) => u.reduce((t, v, i) => t + (v - k) * (w[i] - l), 0); return s(p, q, m, n) / Math.sqrt(s(p, p, m, m) * s(q, q, n, n)); };
  const odds = jobs.map((j) => j.odds), all = (f: (j: any) => number) => rho(odds, jobs.map(f)).toFixed(2);
  return `Rank agreement of srcly's odds with what happened, over ${jobs.length} jobs (1 is perfect, 0 is none): jobs done ${all((j) => (j.cold.done + j.told.done) / j.runs)}, clean tries ${all((j) => j.clean / j.runs)}, ease ${all((j) => (j.cold.ease + j.told.ease) / 2)}.`;
}
const frac = (x: { right: number; tried: number }) => `${x.right}/${x.tried}`;
const cell = (s: string) => String(s ?? "").replace(/\|/g, "\\|").slice(0, 110);
const out: string[] = ["# Journey eval results", "", `${jobs.reduce((s, j) => s + j.runs, 0)} runs, ${jobs.length} jobs, ${steps.length} mapped steps. Written by \`node score.ts\`; do not edit.`, "",
  "## Jobs", "", "srcly's odds are a floor for one clean try. `done` is what code checked, not what the driver said. `false done` counts runs that claimed success and were wrong.", "",
  "| App | Job | srcly odds | Clean try | Done cold | Done told | Mapped steps | Actions cold / told | Ease cold / told | False done | Took another route | Slips |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
  ...jobs.map((j) => `| ${j.app} | ${j.case}${j.outcome ? ` (${j.outcome})` : ""} | ${pct(j.odds)} | ${j.clean}/${j.runs} | ${j.cold.done}/${j.cold.runs} | ${j.told.done}/${j.told.runs} | ${j.steps} | ${j.cold.actions || "–"} / ${j.told.actions || "–"} | ${j.cold.ease.toFixed(1)} / ${j.told.ease.toFixed(1)} | ${j.cold.claimed + j.told.claimed} | ${j.off}/${j.cold.done + j.told.done} | ${j.slips} |`), "", ranks(), ""];
for (const v of ["says easy, is hard", "says hard, is easy"]) {
  const rows = steps.filter((s) => s.verdict === v).sort((a, b) => Math.abs(b.gap) - Math.abs(a.gap));
  out.push(`## srcly ${v} (${rows.length} steps)`, "", "| App / job | Step | p | Right first cold | Right first told | Never found | Extra moves always | Do |", "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ...rows.map((s) => `| ${s.app} / ${s.case} | ${s.step} ${s.at} | ${s.p} | ${frac(s.cold)} | ${frac(s.told)} | ${s.all.never} | ${s.base ?? "–"} | ${cell(s.do)} |`), "");
}
const more = steps.filter((s) => s.verdict === "everyone needed more");
out.push(`## Every run needed extra moves (${more.length} steps)`, "", "Either the step is several clicks and the map says one, or the screen sends everyone the wrong way first. Read the runs to tell which.", "", "| App / job | Step | p | Fewest extra moves | Do |", "| --- | --- | --- | --- | --- |",
  ...more.map((s) => `| ${s.app} / ${s.case} | ${s.step} ${s.at} | ${s.p} | ${s.base} | ${cell(s.do)} |`), "");
const bins: [number, number][] = [[0, 0.35], [0.35, 0.6], [0.6, 0.8], [0.8, 0.9], [0.9, 1.01]];
out.push("## Calibration", "", "| srcly p | Steps | Mean p | Right first cold | Right first told |", "| --- | --- | --- | --- | --- |", ...bins.map(([a, b]) => {
  const s = steps.filter((x) => x.p !== null && x.verdict !== "everyone needed more" && x.p >= a && x.p < b);
  const r = (k: string) => { const t = s.reduce((n, x) => n + x[k].tried, 0); return t ? `${pct(s.reduce((n, x) => n + x[k].right, 0) / t)} of ${t}` : "–"; };
  return `| ${a}–${Math.min(b, 1)} | ${s.length} | ${s.length ? mean(s.map((x) => x.p)).toFixed(2) : "–"} | ${r("cold")} | ${r("told")} |`;
}), "", "## Every step", "", "| App / job | Step | p | Cold | Told | Another route | Verdict |", "| --- | --- | --- | --- | --- | --- | --- |",
  ...steps.map((s) => `| ${s.app} / ${s.case} | ${s.step} ${cell(s.do)} | ${s.p ?? "–"} | ${frac(s.cold)} | ${frac(s.told)} | ${s.all.other} | ${s.verdict} |`), "");
writeFileSync(join(HERE, "results/report.md"), out.join("\n"));
writeFileSync(join(HERE, "results/scores.json"), JSON.stringify({ jobs, steps }, null, 1) + "\n");
console.log(out.slice(0, 12 + jobs.length).join("\n"));
