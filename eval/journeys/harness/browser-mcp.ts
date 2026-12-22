/**
 * The driver's only tool: a browser it can see and touch, and nothing else.
 * Each action returns a screenshot. The driver gets no DOM, no labels and no source.
 * What a screenshot cannot show but a person would see (a tooltip, a native select's list, the cursor) comes back as text.
 */
import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";
import type { Page } from "@playwright/test";
import { loadApp, openPage, settle, startOf, stepsHit, type Act } from "./app.ts";

const { EVAL_APP, EVAL_CASE, EVAL_BASE, EVAL_OUT, EVAL_CTX, EVAL_MAX = "40" } = process.env as Record<string, string>;
const { cases } = await loadApp(EVAL_APP);
const c = cases.find((x) => x.id === EVAL_CASE)!;
const max = Number(EVAL_MAX);
mkdirSync(EVAL_OUT, { recursive: true });

const opened = await openPage(EVAL_BASE + startOf(c, JSON.parse(EVAL_CTX)));
const { browser, context } = opened;
let page: Page = opened.page;
let shot = 0, used = 0, done = false, note = "";
const t0 = Date.now();
context.on("page", (p) => { page = p; note += " A new tab opened, and you are now in it."; });
const onDialog = (p: Page) => p.on("dialog", (d) => { note += ` The browser asked: "${d.message()}". You pressed OK.`; void d.accept(); });
context.on("page", onDialog);
onDialog(page);

const TARGET = `(x, y) => {
  const el = document.elementFromPoint(x, y); if (!el) return {};
  const ctl = el.closest('button,a,input,select,textarea,summary,label,[role],[tabindex],[title],[contenteditable=true]') || el;
  const name = (e) => (e.getAttribute('aria-label') || e.innerText || e.value || e.placeholder || e.getAttribute('title') || '').trim().replace(/\\s+/g, ' ').slice(0, 160);
  const tips = []; for (let e = el; e; e = e.parentElement) { const t = e.getAttribute('title') || (e.querySelector && e.namespaceURI?.includes('svg') && e.querySelector(':scope > title')?.textContent); if (t) { tips.push(t); break; } }
  const sel = el.closest('select');
  return { label: (ctl.getAttribute('role') || ctl.tagName.toLowerCase()) + ': ' + (name(ctl) || name(el)), tip: tips[0],
    cursor: getComputedStyle(el).cursor, options: sel ? [...sel.options].map((o) => o.text) : undefined,
    editable: !!el.closest('input:not([type=checkbox]):not([type=radio]):not([type=button]),textarea,[contenteditable=true],select') };
}`;
const at = (x: number, y: number) => page.evaluate(`(${TARGET})(${Number(x)}, ${Number(y)})`).catch(() => ({})) as Promise<any>;

const why = {
  last: { type: "string", enum: ["as_expected", "surprised", "nothing_happened", "first_action"], description: "How the result of your previous action compared with what you expected" },
  expect: { type: "string", description: "What you expect this action to do, in a few words" },
};
const xy = { x: { type: "number" }, y: { type: "number" } };
const tool = (name: string, description: string, properties: object, required: string[]) =>
  ({ name, description, inputSchema: { type: "object", properties: { ...properties, ...(name === "finish" ? {} : why) }, required: [...required, ...(name === "finish" ? [] : ["last", "expect"])] } });
const tools = [
  tool("look", "See the screen as it is now.", {}, []),
  tool("click", "Click a point on the screen.", { ...xy, kind: { type: "string", enum: ["single", "double", "right"] }, hold: { type: "string", description: "A key to hold, such as Shift or Meta" } }, ["x", "y"]),
  tool("hover", "Rest the mouse on a point.", xy, ["x", "y"]),
  tool("drag", "Press at one point, move, and let go at another.", { ...xy, to_x: { type: "number" }, to_y: { type: "number" } }, ["x", "y", "to_x", "to_y"]),
  tool("type", "Type text where the cursor is. Click the field first.", { text: { type: "string" }, replace: { type: "boolean", description: "Clear the field first" } }, ["text"]),
  tool("press", "Press a key or a chord, such as Enter, Escape, ArrowDown or Meta+K.", { key: { type: "string" } }, ["key"]),
  tool("scroll", "Turn the mouse wheel over a point. Positive dy goes down; 600 is most of a screen.", { ...xy, dy: { type: "number" } }, ["x", "y", "dy"]),
  tool("choose_option", "Pick from the native drop-down list you just clicked.", { ...xy, option: { type: "string" } }, ["x", "y", "option"]),
  tool("back", "Press the browser's Back button.", {}, []),
  tool("finish", "End the job. Call this once, when the job is done or when a person would give up.", {
    outcome: { type: "string", enum: ["done", "gave_up"] },
    answer: { type: "string", description: "The answer to the question, or what you changed" },
    ease: { type: "number", description: "1 very hard to 7 very easy" },
    hardest: { type: "string", description: "The moment that was hardest, and what you expected the app to offer there" },
  }, ["outcome", "answer", "ease", "hardest"]),
];

const text = (t: string) => ({ type: "text", text: t });
async function view(msg: string) {
  const buf = await page.screenshot({ type: "jpeg", quality: 72 });
  writeFileSync(join(EVAL_OUT, `${String(shot++).padStart(2, "0")}.jpg`), buf);
  const m = (msg + note).trim(); note = "";
  return { content: [...(m ? [text(m)] : []), { type: "image", data: buf.toString("base64"), mimeType: "image/jpeg" }] };
}
const log = (o: object) => appendFileSync(join(EVAL_OUT, "actions.jsonl"), JSON.stringify(o) + "\n");

async function call(name: string, a: any): Promise<any> {
  if (done) return { content: [text("The job has ended.")] };
  if (name === "finish") {
    done = true;
    const answer = String(a.answer ?? "");
    const ok = await Promise.resolve(c.oracle({ page, answer, ctx: JSON.parse(EVAL_CTX) })).catch((e) => { log({ oracle_error: String(e) }); return false; });
    writeFileSync(join(EVAL_OUT, "end.json"), JSON.stringify({ ...a, ok, url: page.url().replace(EVAL_BASE, ""), actions: used, seconds: Math.round((Date.now() - t0) / 1000) }, null, 1));
    await browser.close();
    return { content: [text("The job has ended. Reply with one word: done.")] };
  }
  if (name === "look") return view("");
  if (used >= max) return { content: [text("You have run out of patience. Call finish now with your best answer, or give up.")] };
  used++;
  const rec: Act = { act: name, expect: a.expect, last: a.last, ms: Date.now() - t0 };
  let msg = "";
  try {
    const t = a.x === undefined ? {} : await at(a.x, a.y);
    Object.assign(rec, { label: t.label, editable: t.editable, x: a.x, y: a.y });
    if (name === "click") {
      rec.act = a.kind === "double" ? "double_click" : a.kind === "right" ? "right_click" : "click";
      if (a.hold) { rec.key = a.hold; await page.keyboard.down(a.hold); }
      if (t.options) msg = `A list opened: ${t.options.join(" | ")}. Use choose_option.`;
      else await page.mouse.click(a.x, a.y, { button: a.kind === "right" ? "right" : "left", clickCount: 1 }).then(() => a.kind === "double" ? page.mouse.click(a.x, a.y, { clickCount: 2 }) : undefined);
      if (a.hold) await page.keyboard.up(a.hold);
    } else if (name === "hover") {
      await page.mouse.move(a.x, a.y, { steps: 4 });
      await page.waitForTimeout(900);
      msg = `${t.tip ? `A tooltip says: "${t.tip}". ` : ""}${t.cursor === "pointer" ? "The cursor is a hand." : ""}`;
    } else if (name === "drag") {
      rec.text = `to ${(await at(a.to_x, a.to_y)).label}`;
      await page.mouse.move(a.x, a.y); await page.mouse.down();
      await page.mouse.move((a.x + a.to_x) / 2, (a.y + a.to_y) / 2, { steps: 8 });
      await page.mouse.move(a.to_x, a.to_y, { steps: 8 }); await page.waitForTimeout(150); await page.mouse.up();
    } else if (name === "type") {
      rec.text = a.text;
      if (a.replace) { await page.keyboard.press("Meta+A"); await page.keyboard.press("Backspace"); }
      await page.keyboard.type(a.text, { delay: 12 });
    } else if (name === "press") { rec.key = a.key; await page.keyboard.press(a.key); }
    else if (name === "scroll") { await page.mouse.move(a.x, a.y); await page.mouse.wheel(0, a.dy); }
    else if (name === "choose_option") {
      rec.text = a.option;
      const h = await page.evaluateHandle(`document.elementFromPoint(${Number(a.x)}, ${Number(a.y)})?.closest('select')`);
      await (h.asElement() as any).selectOption({ label: a.option });
    } else if (name === "back") await page.goBack();
  } catch (e) { msg = `That did not work: ${String(e).split("\n")[0]}`; }
  await settle(page);
  rec.url = page.url().replace(EVAL_BASE, "");
  rec.hits = await stepsHit(page, c.hits, rec);
  log(rec);
  return view(msg);
}

// A model can send several actions in one turn, all planned from the same old screenshot. A person looks after each one.
// A call that waits behind another, or comes sooner than a model can answer, was planned without seeing the last result.
let busy = 0, answered = 0;
const unseen = () => busy > 0 || Date.now() - answered < 700;
let queue = Promise.resolve();
createInterface({ input: process.stdin }).on("line", (line) => {
  const m = JSON.parse(line);
  if (m.id === undefined) return;
  const send = (result: object) => process.stdout.write(JSON.stringify({ jsonrpc: "2.0", id: m.id, result }) + "\n");
  if (m.method === "initialize") send({ protocolVersion: m.params.protocolVersion, capabilities: { tools: {} }, serverInfo: { name: "browser", version: "1" } });
  else if (m.method === "tools/list") send({ tools });
  else if (m.method === "tools/call" && answered && unseen()) send({ isError: true, content: [text("Not done. Take one action at a time, and look at the screen it returns before the next one.")] });
  else if (m.method === "tools/call") busy++, queue = queue.then(() => call(m.params.name, m.params.arguments ?? {}).then(send, (e) => send({ isError: true, content: [text(String(e))] })).finally(() => { busy--; answered = Date.now(); }));
  else send({});
}).on("close", () => void browser.close().finally(() => process.exit(0)));
