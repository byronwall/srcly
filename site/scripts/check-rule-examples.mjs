// Proves the examples on the Rules page: runs srcly on each one, and fails when its rule does not report it.
//
//   cd site && node scripts/check-rule-examples.mjs [rule …]
//
// Each block is a small project: a `// path` line starts a file. A line that ends in a `finding` comment must hold the finding.
// It runs the published srcly (`uvx srcly`) and installs TypeScript once. Run it after you edit an example.
import { execFile, execFileSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { promisify } from "node:util";

const run = promisify(execFile);
const only = process.argv.slice(2);
const page = await readFile(new URL("../src/docs/pages/rules.md", import.meta.url), "utf8");
const examples = page.split(/^### /m).slice(1).flatMap((part) => {
  const code = part.match(/^```(?:tsx?|css)\n([\s\S]*?)^```/m)?.[1];
  const rule = part.split("\n", 1)[0];
  return code && (!only.length || only.includes(rule)) ? [{ rule, code }] : [];
});

const root = await mkdtemp(join(tmpdir(), "srcly-rules-"));
const base = join(root, "base");
await mkdir(join(base, "src"), { recursive: true });
await writeFile(join(base, "package.json"), JSON.stringify({ name: "example", private: true, type: "module", main: "src/main.ts" }));
await writeFile(join(base, "tsconfig.json"), JSON.stringify({ compilerOptions: { strict: true, noEmit: true, target: "ES2022", module: "ESNext", moduleResolution: "Bundler", jsx: "preserve", lib: ["ES2022", "DOM"], skipLibCheck: true }, include: ["src"] }));
execFileSync("pnpm", ["add", "-D", "typescript@5", "solid-js"], { cwd: base, stdio: "ignore" });

async function check({ rule, code }) {
  const dir = join(root, rule);
  await cp(base, dir, { recursive: true, verbatimSymlinks: true });
  const files = code.split(/^(?:\/\/|\/\*) ((?:src\/|srcly\.toml)\S*)(?: \*\/)?\n/m).slice(1);
  const wanted = [];
  const modules = [];
  for (let i = 0; i < files.length; i += 2) {
    const [path, text] = [files[i], files[i + 1]];
    await mkdir(dirname(join(dir, path)), { recursive: true });
    await writeFile(join(dir, path), text);
    text.split("\n").forEach((line, at) => { if (/(\/\/|\/\*) finding/.test(line)) wanted.push(`${path}:${at + 1}`); });
    if (/\.tsx?$/.test(path) && !path.includes(".test.")) modules.push(path.slice(4).replace(/\.tsx?$/, ""));
  }
  if (!modules.includes("main")) await writeFile(join(dir, "src/main.ts"), modules.map((name) => `import "./${name}";\n`).join(""));
  await run("git", ["init", "-q"], { cwd: dir });
  await run("git", ["add", "-A", "--", ".", ":!node_modules"], { cwd: dir });
  const flow = /data-flow rule/.test(page.split(`### ${rule}\n`)[1].split(/^##/m)[0]);
  const args = flow ? ["report", dir, "--out", join(root, `${rule}.out`)] : ["findings", dir, "--rule", rule, "--all"];
  const { stdout } = await run("uvx", ["srcly", ...args], { maxBuffer: 1 << 26 }).catch((error) => error);
  const out = flow ? await readFile(join(root, `${rule}.out`, "report.md"), "utf8") : stdout;
  const lines = out.split("\n").filter((line) => line.includes(rule) && /src\/[\w./-]+/.test(line));
  const ok = lines.length > 0 && wanted.every((place) => lines.some((line) => line.includes(place)));
  console.log(`${ok ? "ok  " : "FAIL"} ${rule}${ok ? "" : `: wanted ${wanted.join(", ") || "a finding"}, got:\n${lines.join("\n") || out.slice(0, 1500)}`}`);
  return ok;
}
try {
  const results = [];
  for (let i = 0; i < examples.length; i += 5) results.push(...await Promise.all(examples.slice(i, i + 5).map(check)));
  console.log(`${results.filter(Boolean).length} of ${results.length} examples break their rule`);
  process.exitCode = results.every(Boolean) ? 0 : 1;
} finally {
  await rm(root, { recursive: true, force: true });
}
