// srcly mutate's warm Vitest worker: one Vitest instance, many mutants (Vitest 2, 3 and 4).
// argv: the test files. Prints "@@<json>" lines: {ready, setup, report} once, then one {report} per job.
// Each stdin line {"files"} (or {"file"}) comes after srcly wrote a mutant into one of those files, or put the
// original back: the worker invalidates every module in every module graph (so each plugin's resolveId, load and
// transform run again, as in a cold run: a module a plugin builds from a mutated file is built again too), clears the
// last run's results and errors, and runs the test files again. The report names only this run's test files; a
// listed file the baseline ran but this run did not report is in `missing`.
import { createInterface } from "node:readline";
import { resolve } from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const say = (o) => process.stdout.write("@@" + JSON.stringify(o) + "\n");
let vitest;
try {
  const req = createRequire(resolve("package.json"));
  ({ createVitest: vitest } = await import(pathToFileURL(req.resolve("vitest/node")).href));
} catch (e) {
  say({ error: `vitest/node does not load from ${process.cwd()}: ${e?.message ?? e}` });
  process.exit(2);
}

const tests = process.argv.slice(2).map((t) => resolve(t));
const silent = { onInit() {}, onFinished() {} };
// cache: false, so no results cache is written into node_modules, which is the checkout's own (linked).
vitest = await vitest("test", { watch: false, run: true, cache: false, reporters: [silent] });
// Vitest 3+ renamed the glob and run calls and moved `invalidates` onto the watcher.
const specs = vitest.globTestSpecifications ? await vitest.globTestSpecifications(tests) : await vitest.globTestSpecs(tests);
const run = () => (vitest.runTestSpecifications ? vitest.runTestSpecifications(specs, true) : vitest.runFiles(specs, true));
// A specification is an object in Vitest 3 and 4 and a [project, file] pair in Vitest 2.
const specProject = (s) => s.project ?? s[0];
const specFile = (s) => s.moduleId ?? s[1];
const ours = new Set(specs.map(specFile));
const everReported = new Set();

const projects = () =>
  vitest.projects ?? [vitest.getRootProject?.() ?? vitest.getCoreWorkspaceProject?.()].filter(Boolean);

function invalidate(file) {
  if (vitest.invalidateFile) vitest.invalidateFile(file);
  if (vitest.updateLastChanged) vitest.updateLastChanged(file);
  (vitest.watcher?.invalidates ?? vitest.invalidates).add(file);
}

// Every module of every project and environment (Vite 6+ has one graph per environment; Vite 5 has one per server),
// and Vitest 4's transform cache paths.
function invalidateAll() {
  for (const p of projects()) {
    for (const server of [p.vite ?? p.server, p.browser?.vite].filter(Boolean)) {
      for (const env of Object.values(server.environments ?? {})) env.moduleGraph?.invalidateAll?.();
      server.moduleGraph?.invalidateAll?.();
    }
  }
  vitest.clearAllCachePaths?.();
}

// Plugin hooks that run once per server, not per module: what they compute from a source file stays as it was when
// the worker started, where each cold run computes it again.
const ONCE = ["buildStart", "configureServer", "watchChange", "handleHotUpdate", "hotUpdate"];

// What makes a warm run differ from a cold one, for srcly to refuse: a pool that keeps modules between test files
// (isolate false, also per pool in Vitest 2 and 3; vm pools; one process for every file; a custom pool), a global
// setup that runs once, browser mode, the files the config itself imports (they load once, with the config), and
// plugins with hooks that run once per server.
function setup() {
  const ps = projects();
  const deps = new Set(vitest.vite?.config?.configFileDependencies ?? vitest.server?.config?.configFileDependencies ?? []);
  for (const p of ps) {
    for (const d of p.vite?.config?.configFileDependencies ?? p.server?.config?.configFileDependencies ?? []) deps.add(d);
  }
  return {
    projects: ps.map((p) => ({
      name: p.config?.name ?? "",
      isolate: p.config?.isolate,
      pool: typeof p.config?.pool === "string" ? p.config.pool : "a custom pool",
      poolIsolate: p.config?.poolOptions?.[p.config?.pool]?.isolate,
      single: !!(p.config?.poolOptions?.[p.config?.pool]?.singleFork || p.config?.poolOptions?.[p.config?.pool]?.singleThread),
      once: ((p.vite ?? p.server)?.config?.plugins ?? []).filter((pl) => ONCE.some((h) => pl[h])).map((pl) => pl.name),
      globalSetup: [p.config?.globalSetup ?? []].flat().length,
      browser: !!p.config?.browser?.enabled,
    })),
    configDeps: [...deps].map((d) => resolve(d)),
  };
}

function clear() {
  // Stale results from the last run would read as this run's (a worker that failed to start reports nothing).
  // Vitest 4 clears unhandled errors as each run starts; clearing them here too keeps the report this run's own.
  for (const s of specs) vitest.state.clearFiles?.(specProject(s), [specFile(s)]);
  vitest.state.clearErrors?.();
}

function report() {
  const testResults = [];
  const seen = new Set();
  let failed = 0, passed = 0, total = 0;
  for (const f of vitest.state.getFiles()) {
    if (!ours.has(f.filepath) || !f.result) continue;
    seen.add(f.filepath);
    const assertionResults = [];
    const walk = (t, path) => {
      if (t.type === "suite") return t.tasks.forEach((c) => walk(c, [...path, t.name]));
      total++;
      const st = t.result?.state;
      if (st === "fail") failed++;
      if (st === "pass") passed++;
      assertionResults.push({
        title: t.name,
        ancestorTitles: path,
        fullName: [...path, t.name].join(" > "),
        status: st === "fail" ? "failed" : st === "pass" ? "passed" : st ?? "skipped",
        failureMessages: (t.result?.errors || []).map((e) => String(e.message || e)),
      });
    };
    f.tasks.forEach((t) => walk(t, []));
    const bad = f.result?.state === "fail";
    testResults.push({
      name: f.filepath,
      status: bad || assertionResults.some((a) => a.status === "failed") ? "failed" : "passed",
      message: (f.result?.errors || []).map((e) => String(e.message || e)).join("\n"),
      assertionResults,
    });
  }
  // An error outside any test (an unhandled rejection) fails the run in `vitest run`.
  const unhandled = vitest.state.getUnhandledErrors?.() ?? [];
  const unhandledError = unhandled.length ? String(unhandled[0]?.message ?? unhandled[0]) : "";
  const missing = [...everReported].filter((f) => !seen.has(f));
  return { numFailedTests: failed, numPassedTests: passed, numTotalTests: total, testResults, unhandledErrors: unhandled.length,
           unhandledError, missing };
}

// The first run warms the pool and the transform cache; it is the warm baseline.
clear();
await run();
for (const f of vitest.state.getFiles()) if (ours.has(f.filepath) && f.result) everReported.add(f.filepath);
say({ ready: true, setup: setup(), report: report() });

const rl = createInterface({ input: process.stdin });
for await (const line of rl) {
  const job = JSON.parse(line);
  for (const file of job.files ?? [job.file]) invalidate(resolve(file));
  invalidateAll();
  clear();
  await run();
  say({ report: report() });
}
await vitest.close();
process.exit(0);
