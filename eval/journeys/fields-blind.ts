/** Blind walk: a model gets the goal and each mapped screen's labels, never the path, and says what it would click. Five samples a job.
 *  Run with EVAL_SET=fields before the apps are driven. Writes fields-blind.json. */
import { execFile } from "node:child_process";
import { readdirSync, readFileSync, existsSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { HERE, SET, srclyMap } from "./harness/app.ts";

if (SET !== "fields") throw new Error("run as: EVAL_SET=fields node fields-blind.ts");
const ask = (prompt: string) => new Promise<string>((ok, no) => {
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith("CLAUDE")));
  execFile("claude", ["-p", prompt, "--model", "sonnet", "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence"], { cwd: tmpdir(), env, maxBuffer: 1 << 24, timeout: 120_000 }, (e, out) => (e ? no(e) : ok(out))).stdin?.end();
});
const work: (() => Promise<void>)[] = [], out: Record<string, unknown[]> = {};
for (const name of readdirSync(join(HERE, "apps")).filter((a) => existsSync(join(HERE, "apps", a, SET, "predictions.json")))) {
  const { app } = await import(join(HERE, "apps", name, "cases.ts")), map = srclyMap(app);
  const goals: Record<string, { goal: string }> = JSON.parse(readFileSync(join(HERE, "apps", name, SET, "predictions.json"), "utf8"));
  for (const [cid, c] of Object.entries(goals)) {
    // Only what a screen shows: its title and controls, and where each move leads. No path, odds, wrong turns or notes.
    const title = (id: string) => map.surfaces.find((s) => s.id === id)?.title ?? id;
    const screens = map.surfaces.map((s) => `- ${s.title}${s.global ? " (on every screen)" : ""}: ${(s.controls ?? []).join("; ")}`).join("\n");
    const moves = map.transitions.map((t) => `- ${title(t.from)}: "${t.label}" opens ${title(t.to)}`).join("\n");
    const prompt = `${app.about}\n\nThe app's screens and the controls on them:\n${screens}\n\nMoves:\n${moves}\n\nYour job: ${c.goal}\n\nYou cannot see the app. Say what you would do, one action a line, using only the labels above. Do the obvious thing that a person would try first; do not hunt for tricks. Answer with JSON only: {"walk": [{"screen": "...", "do": "click|type|read", "label": "...", "why": "a few words"}], "sure": 0.0}`;
    const id = `${name}/${cid}`; out[id] = [];
    for (let i = 0; i < 5; i++) work.push(async () => { const t = await ask(prompt); out[id].push(JSON.parse(t.slice(t.indexOf("{"), t.lastIndexOf("}") + 1))); });
  }
}
let failed = 0;
await Promise.all(Array.from({ length: 6 }, async () => { for (let w; (w = work.shift()); ) await w().catch((e) => { failed++; console.log(String(e).slice(0, 200)); }); }));
writeFileSync(join(HERE, "fields-blind.json"), JSON.stringify(out, null, 1) + "\n");
for (const [k, v] of Object.entries(out)) console.log(k, v.length, v.map((w: any) => w.walk[0]?.label).join(" | "));
process.exit(failed ? 1 : 0);
