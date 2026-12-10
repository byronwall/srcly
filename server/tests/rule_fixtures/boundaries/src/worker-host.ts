// Found: the worker this file starts ships with it, and it imports react.
export const start = () => new Worker(new URL("./workers/chart.worker.ts", import.meta.url), { type: "module" });
