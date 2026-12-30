import assert from "node:assert/strict";
import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { metricTables, moved, pages as docPages, renderPage } from "../.ssr/server.js";

const origin = "https://byronwall.github.io";
const base = "/srcly/";
const template = await readFile("dist/index.html", "utf8");
const escape = (value) => value.replace(/[&<>"']/g, (character) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[character]);

const pages = [{
  route: "",
  title: "srcly — See where your code needs attention",
  description: "Explore your codebase as a treemap. Find complexity, inspect findings, trace data flow, and give coding agents focused reports. Run srcly locally with uvx srcly.",
}, ...docPages.map((page) => ({ ...page, title: `${page.title} · srcly docs` }))];
for (const page of docPages) {
  assert(page.markdown, `Missing text: ${page.slug}`);
  assert(!/^<!-- (flags|rules|metrics|presets)/m.test(page.markdown), `Unknown table in ${page.slug}`);
}
const written = (await readdir("src/docs/pages")).map((name) => name.replace(/\.md$/, ""));
assert.deepEqual(written.filter((slug) => !docPages.some((page) => page.slug === slug)), [], "Add new guides to src/pages.ts");

function html(page) {
  const canonical = `${origin}${base}${page.route}`;
  const metadata = [
    `<meta name="description" content="${escape(page.description)}" />`,
    `<link rel="canonical" href="${canonical}" />`,
    page.route.startsWith("docs/") ? `<link rel="alternate" type="text/markdown" href="${canonical}index.md" />` : `<link rel="alternate" type="text/plain" title="llms.txt" href="${origin}${base}llms.txt" />`,
    `<meta property="og:type" content="website" />`,
    `<meta property="og:site_name" content="srcly" />`,
    `<meta property="og:title" content="${escape(page.title)}" />`,
    `<meta property="og:description" content="${escape(page.description)}" />`,
    `<meta property="og:url" content="${canonical}" />`,
    `<meta property="og:image" content="${origin}${base}screenshots/treemap.jpg" />`,
    `<meta property="og:image:alt" content="srcly inspecting its own client code in the treemap view" />`,
    `<meta name="twitter:card" content="summary_large_image" />`,
  ].join("\n    ");
  assert.equal(template.match(/<title>.*?<\/title>/g)?.length, 1);
  assert.equal(template.match(/<!-- page-meta -->/g)?.length, 1);
  assert.equal(template.match(/<div id="root"><\/div>/g)?.length, 1);
  return template
    .replace(/<title>.*?<\/title>/, `<title>${escape(page.title)}</title>`)
    .replace("<!-- page-meta -->", metadata)
    .replace('<div id="root"></div>', () => `<div id="root">${renderPage(`${base}${page.route}`)}</div>`);
}

for (const page of pages) {
  const directory = `dist/${page.route}`;
  await mkdir(directory, { recursive: true });
  const content = html(page);
  for (const match of content.matchAll(/<img[^>]+src="(\/srcly\/screenshots\/[^"?#]+)"/g)) {
    const asset = await readFile(`dist/${match[1].slice(base.length)}`);
    assert(asset.length > 0, `Missing screenshot in ${page.route}: ${match[1]}`);
  }
  await writeFile(`${directory}/index.html`, content);
}

// GitHub Pages has no redirects, so an old address gets a page that sends the reader on.
for (const [slug, target] of Object.entries({ overview: "overview", ...moved })) {
  const route = docPages.find((page) => page.slug === target).route;
  await mkdir(`dist/docs/${slug}`, { recursive: true });
  await writeFile(`dist/docs/${slug}/index.html`, `<!doctype html><html lang="en"><meta charset="utf-8"><title>srcly docs</title><link rel="canonical" href="${origin}${base}${route}"><meta http-equiv="refresh" content="0; url=${base}${route}"><p>This page is now at <a href="${base}${route}">${base}${route}</a>.</p></html>\n`);
}
await writeFile("dist/404.html", html({ route: "404/", title: "Page not found · srcly", description: "Find srcly documentation and setup guides." }).replace('<meta property="og:type"', '<meta name="robots" content="noindex" /><meta property="og:type"'));
await writeFile("dist/.nojekyll", "");
await writeFile("dist/robots.txt", `User-agent: *\nAllow: /\nSitemap: ${origin}${base}sitemap.xml\n`);
await writeFile("dist/sitemap.xml", `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${pages.map((page) => `<url><loc>${origin}${base}${page.route}</loc></url>`).join("")}</urlset>\n`);
// For agents: each guide as Markdown beside its page, llms.txt as the index, llms-full.txt as everything.
const absolute = (markdown) => markdown
  .replace(/<figure>.*?<img src="([^"]+)" alt="([^"]+)".*?<\/figure>/gs, (_m, src, alt) => `![${alt}](${origin}${src})`)
  .replace(/\]\(\.\.\/([a-z0-9-]+)\/?(#[^)]+)?\)/gi, (_m, slug, hash = "") => `](${origin}${base}docs/${slug}/${hash})`)
  .replace(/\]\(\/srcly\//g, `](${origin}${base}`);
const guides = [];
for (const page of docPages) {
  // The files from docs/ start with their own title; every page's Markdown starts with the title the site shows.
  const markdown = absolute(page.markdown).replace(/^# .+$/m, `# ${page.title}`);
  await mkdir(`dist/${page.route}`, { recursive: true });
  await writeFile(`dist/${page.route}index.md`, markdown);
  guides.push({ ...page, markdown });
}
const meta = JSON.parse(await readFile("src/data/meta.json", "utf8"));
await writeFile("dist/metrics.md", `# srcly metrics\n\n${absolute(metricTables())}\n`);
const site = `${origin}${base}`;
await writeFile("dist/llms.txt", `# srcly

> srcly is a local codebase map for developers and coding agents. It scans a repository into folders, files, functions and nested scopes, measures complexity, size, comment noise, React and Solid components, Git activity and lint findings, and shows them as a treemap, graphs and a 2x2 in the browser. Headless commands write the same analysis as Markdown and JSON.

Run it with \`uvx srcly\` (needs uv; Python 3.13+). Version ${meta.version}. Full analysis for TypeScript, JavaScript and Python; size and complexity for the other languages Lizard reads. A metric that does not apply is N/A, never 0.

For an agent, the usual loop is:

1. \`uvx srcly report . --out .srcly\`, then read \`.srcly/report.md\`.
2. \`uvx srcly explain . --at <folder | file | file::symbol>\` to drill in. Each answer ends with a \`Next:\` command.
3. \`uvx srcly compare --json\` to see what a change did, and \`uvx srcly check . --ratchet\` to stop big files from growing.

${["Start", "Guides", "Reference", "How it works", "Project"].map((group) => `## ${group}\n\n${guides.filter((guide) => guide.group === group).map((guide) => `- [${guide.title}](${site}${guide.route}index.md): ${guide.description}`).join("\n")}`).join("\n\n")}

## Optional

- [Agent skill](https://raw.githubusercontent.com/byronwall/srcly/main/skills/srcly-code-quality/SKILL.md): the report and explain workflow as a skill file.
- [Source](https://github.com/byronwall/srcly): the repository.
- [Everything in one file](${site}llms-full.txt): the guides, the commands, the rules, the metrics and the configuration.
`);
// The long files from docs/ stay out: each one is linked from llms.txt.
const core = guides.filter((guide) => ["Start", "Guides", "Reference"].includes(guide.group) && !guide.repo);
await writeFile("dist/llms-full.txt", [
  `# srcly documentation\n\nThe guides and the reference, from ${site}. Version ${meta.version}.`,
  ...core.map((guide) => `\n---\n\nSource: ${site}${guide.route}\n\n${guide.markdown.trim()}`),
].join("\n") + "\n");
console.log(`Prerendered ${pages.length} pages and the 404 page. Wrote llms.txt, llms-full.txt, metrics.md and ${guides.length} Markdown guides.`);
