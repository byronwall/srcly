/** Serves the mockup: the saved screens at the app's own addresses, each with mock.css and mock.js. MOCK names a script to load first. Run alone: PORT=4700 node serve.ts */
import { createServer } from "node:http";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const at = (f: string) => join(import.meta.dirname, f);
const TYPE: Record<string, string> = { css: "text/css", js: "text/javascript", html: "text/html" };
createServer((req, res) => {
  const u = new URL(req.url!, "http://x"), name = u.pathname.slice(1);
  const file = /^(mock\.(css|js)|screens\/[\w-]+\.(css|html))$/.test(name) ? name : "";
  const page = name === "writing" && u.searchParams.get("scope") === "all" ? `writing-all-${u.searchParams.get("sel") === "lumen" ? "lumen" : "quill"}` : name || "pipeline";
  const from = (name === "today.js" && process.env.MOCK) || file || `screens/${page.replace(/[^\w-]/g, "")}.html`;
  if (!existsSync(at(from))) return void res.writeHead(404).end("Not in the mockup");
  const text = readFileSync(at(from), "utf8");
  res.writeHead(200, { "content-type": `${TYPE[from.split(".").pop()!]}; charset=utf-8` });
  res.end(!from.endsWith(".html") || file ? text : text.replace("</head>", `<link rel="stylesheet" href="/mock.css"></head>`).replace("</body>", `${process.env.MOCK ? `<script src="/today.js"></script>` : ""}<script src="/mock.js"></script></body>`));
}).listen(Number(process.env.PORT), "127.0.0.1");
