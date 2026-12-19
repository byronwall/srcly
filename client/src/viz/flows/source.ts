// Source for the flow reader: each file read once per repo and highlighted once, whole, by the
// code view's own highlight worker, then cut into lines so any function can show any of its lines.
import { fetchFileContent } from "../../services/fileContent";
import type { FlowRow } from "../../symbols/contract";
import { label } from "./model";
import { guessLangFromPath } from "../../utils/guessLangFromPath";

export type Source = { text: string[]; html?: string[] };

const texts = new Map<string, Promise<string[]>>();
const htmls = new Map<string, Promise<string[] | undefined>>();

let worker: Worker | undefined;
let seq = 0;
const waiting = new Map<number, (html: string | undefined) => void>();

function getWorker() {
  if (worker) return worker;
  worker = new Worker(new URL("../../workers/highlight.worker.ts", import.meta.url), { type: "module" });
  worker.onmessage = (e: MessageEvent<{ id: number; html?: string; error?: string }>) => {
    waiting.get(e.data.id)?.(e.data.error ? undefined : e.data.html);
    waiting.delete(e.data.id);
  };
  worker.onerror = () => {
    // Highlighting is a nicety: every waiting file keeps its plain text.
    for (const done of waiting.values()) done(undefined);
    waiting.clear();
    worker?.terminate();
    worker = undefined;
  };
  return worker;
}

/** Shiki's lines, one HTML string per source line; undefined when the count does not match the text. */
export function splitLines(html: string, count: number): string[] | undefined {
  const code = /<code[^>]*>([\s\S]*)<\/code>/.exec(html)?.[1];
  if (code === undefined) return undefined;
  const lines = code.split('<span class="line">').slice(1).map((l) => l.replace(/<\/span>\s*$/, ""));
  return lines.length === count ? lines : undefined;
}

/** A file's lines (`root` + `/` + `file`), read once. */
export function readText(root: string, file: string): Promise<string[]> {
  const path = `${root.replace(/\/+$/, "")}/${file}`;
  let p = texts.get(path);
  if (!p) {
    p = fetchFileContent({ path }).then((t) => t.split(/\r?\n/));
    p.catch(() => texts.delete(path));
    texts.set(path, p);
  }
  return p;
}

/** A file's highlighted lines, made once; undefined when highlighting failed (the text still shows). */
export function readHtml(root: string, file: string, text: string[]): Promise<string[] | undefined> {
  const path = `${root.replace(/\/+$/, "")}/${file}`;
  let p = htmls.get(path);
  if (!p) {
    p = new Promise<string | undefined>((done) => {
      const id = --seq; // Negative ids never meet the code view's own requests on another worker.
      waiting.set(id, done);
      try {
        getWorker().postMessage({ id, text: text.join("\n"), language: guessLangFromPath(file), useLineFilter: false, offset: 0, target: null, reduceIndentation: false, keep: true });
      } catch {
        waiting.delete(id);
        done(undefined);
      }
    }).then((html) => (html ? splitLines(html, text.length) : undefined));
    htmls.set(path, p);
  }
  return p;
}

/** The text a line shows before (or without) highlighting. */
export const escapeHtml = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/**
 * The whole flow as one Markdown file: a title line with the score, then each function read here
 * in call order with its full source, then the calls not followed. `skip` leaves out shared files.
 */
export async function flowMarkdown(o: {
  root: string;
  name: string;
  head: string;
  rows: FlowRow[];
  up: number[];
  skip: (file: string) => boolean;
  skipped: string[];
}): Promise<{ text: string; functions: number; lines: number }> {
  const open = o.rows.filter((r) => r.state === "open" && !o.skip(r.file));
  const texts = new Map<string, string[] | undefined>();
  await Promise.all(
    [...new Set(open.map((r) => r.file))].map((f) =>
      readText(o.root, f).then(
        (t) => void texts.set(f, t),
        () => void texts.set(f, undefined),
      ),
    ),
  );
  const out = [`# ${o.name}: ${o.head}`, "", `Every function this flow reads, in call order. Paths are relative to ${o.root}.`];
  if (o.skipped.length) out.push(`Shared files are left out (${o.skipped.length}): ${o.skipped.join(", ")}.`);
  let lines = 0;
  for (const r of open) {
    const src = texts.get(r.file)?.slice(r.line - 1, r.endLine) ?? [`// could not read ${r.file}`];
    lines += src.length;
    const fence = src.some((l) => l.includes("```")) ? "````" : "```";
    const lang = r.file.match(/\.(\w+)$/)?.[1] ?? "";
    out.push("", `### ${label(r)} — ${r.file}:${r.declLine}`, "", `${fence}${lang}`, ...src, fence);
  }
  // Calls not followed from a function left out (shared code) are left out with it.
  const cut = o.rows.map((r, i) => ({ r, i })).filter(({ r, i }) => r.state === "cut" && !(o.up[i] >= 0 && o.skip(o.rows[o.up[i]].file)));
  if (cut.length) {
    out.push("", `## Calls not followed (${cut.length})`, "");
    for (const { r, i } of cut) {
      const p = o.up[i] >= 0 ? o.rows[o.up[i]] : undefined;
      out.push(`- ${label(r)} — ${r.file}:${r.declLine}${p ? ` (called from ${label(p)}, line${r.at.length === 1 ? "" : "s"} ${r.at.join(", ")})` : ""}`);
    }
  }
  return { text: out.join("\n") + "\n", functions: open.length, lines };
}
