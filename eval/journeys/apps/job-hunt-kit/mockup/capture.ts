/**
 * Saves today's screens as plain HTML, so the mockup starts from the app's real shell, styles and synthetic data.
 * Nothing here holds the fix: that is mock.js. Run: node capture.ts
 */
import { createHash } from "node:crypto";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { openPage, serve, settle } from "../../../harness/app.ts";
import { app } from "../cases.ts";

const OUT = join(import.meta.dirname, "screens");
rmSync(OUT, { recursive: true, force: true });
mkdirSync(OUT, { recursive: true });
const ALL = "/writing?scope=range&from=2026-11-01&to=2026-12-31&sel=";
const LUMEN = ALL + encodeURIComponent("postings/lumen-ledger/senior-full-stack-engineer-reports.md#a1");
const QUILL = ALL + encodeURIComponent("postings/quillmark/frontend-engineer-developer-experience.md#a1");
/** Name, address, and for a popover the control that opens it. Only the popover is saved then. */
const shots: [string, string, string?][] = [
  ...["postings", "companies", "claims", "resumes", "research", "stats", "audits", "writing"].map((n) => [n, `/${n}`] as [string, string]),
  ["pipeline", "/"], ["writing-all-lumen", LUMEN], ["writing-all-quill", QUILL],
  ["pop-scope", "/writing", ".wr-scope-btn"], ["pop-scope-all", LUMEN, ".wr-scope-btn"],
  ["pop-ANS-02", LUMEN, ".claim-ref:has-text('ANS-02')"], ["pop-ACME-01", LUMEN, ".claim-ref:has-text('ACME-01')"], ["pop-PROJ-02", QUILL, ".claim-ref:has-text('PROJ-02')"],
];
const s = await serve(app, "mockup-capture");
const { browser, context } = await openPage(s.base);
try {
  await Promise.all(Array.from({ length: 4 }, async () => {
    const page = await context.newPage();
    for (let shot; (shot = shots.shift()); ) {
      const [name, url, click] = shot;
      await page.goto(s.base + url, { waitUntil: "load" });
      await settle(page);
      if (click) { await page.click(click); await settle(page); }
      const got = await page.evaluate(async (pop) => {
        // The served text, not cssText: that one loses a shorthand that holds variables.
        const sheets = await Promise.all([...document.styleSheets].map((x) => (x.href ? fetch(x.href).then((r) => r.text()) : x.ownerNode!.textContent!)));
        const d = (pop ? document.querySelector("[popover]:popover-open") : document.documentElement)!.cloneNode(true) as HTMLElement;
        d.querySelectorAll("script,link,style").forEach((e) => e.remove());
        return { sheets, html: d.outerHTML.replace(/<!--.*?-->/g, "") };
      }, !!click);
      let html = got.html;
      if (!click) {
        const links = got.sheets.map((css) => {
          const f = `${createHash("sha1").update(css).digest("hex").slice(0, 8)}.css`;
          writeFileSync(join(OUT, f), css);
          return `<link rel="stylesheet" href="/screens/${f}">`;
        });
        html = `<!DOCTYPE html>\n${html.replace("</head>", `${links.join("")}</head>`)}`;
      }
      writeFileSync(join(OUT, `${name}.html`), `${html}\n`);
      console.log(name, html.length);
    }
  }));
} finally { await browser.close(); await s.stop(); }
