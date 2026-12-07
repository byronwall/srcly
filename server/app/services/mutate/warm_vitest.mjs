// srcly mutate's warm Vitest worker: one Vitest instance, many mutants (Vitest 2, 3 and 4).
// argv: the test files. Prints "@@<json>" lines: {ready, report} once, then one {report} per job.
// Each stdin line {"file"} comes after srcly wrote that file (a mutant, or the original back):
// the worker invalidates it and runs the test files again.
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

function invalidate(file) {
  if (vitest.invalidateFile) vitest.invalidateFile(file);
  if (vitest.updateLastChanged) vitest.updateLastChanged(file);
  (vitest.watcher?.invalidates ?? vitest.invalidates).add(file);
}

function report() {
  const testResults = [];
  let failed = 0, passed = 0, total = 0;
  for (const f of vitest.state.getFiles()) {
    const assertionResults = [];
    const walk = (t, path) => {
      if (t.type === "suite") return t.tasks.forEach((c) => walk(c, [...path, t.name]));
      total++;
      const st = t.result?.state;
      if (st === "fail") failed++;
      if (st === "pass") passed++;
      assertionResults.push({
        title: t.name,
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
  return { numFailedTests: failed, numPassedTests: passed, numTotalTests: total, testResults, unhandledErrors: unhandled.length, unhandledError };
}

// The first run warms the pool and the transform cache; it is the warm baseline.
await run();
say({ ready: true, report: report() });

const rl = createInterface({ input: process.stdin });
for await (const line of rl) {
  const { file } = JSON.parse(line);
  invalidate(resolve(file));
  await run();
  say({ report: report() });
}
await vitest.close();
process.exit(0);
