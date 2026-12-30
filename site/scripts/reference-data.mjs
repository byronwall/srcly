// Writes src/data/commands.json and src/data/rules.json from srcly itself, for the Commands and Rules pages.
//
//   cd site && node scripts/reference-data.mjs
//
// Run it when a command, a flag or a rule changes. server/tests/test_site_reference.py fails until you do.
// Needs the server venv (`cd server && uv sync`).
import { execFileSync } from "node:child_process";
import { writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const server = fileURLToPath(new URL("../../server", import.meta.url));
const data = new URL("../src/data/", import.meta.url);
const srcly = (...args) => JSON.parse(execFileSync("uv", ["run", "--quiet", "--directory", server, "python", "-m", "app.run", ...args], {
  encoding: "utf8", stdio: ["ignore", "pipe", "inherit"], maxBuffer: 1 << 26,
}));

const write = (name, value) => writeFile(new URL(name, data), `${JSON.stringify(value, null, 1)}\n`);
await write("commands.json", srcly("commands", "--json").commands);
await write("rules.json", srcly("rules", "--format", "json").rules.map(({ rule, stakes, finds }) => ({ rule, stakes, finds })));
