// Found: the worker this file starts ships with it, and it imports react.
export const start = () => new Worker(new URL("./workers/chart.worker.ts", import.meta.url), { type: "module" });
// Found: a worker URL kept in a variable first is still an edge.
const tableUrl = new URL("./workers/table.worker.ts", import.meta.url);
export const table = () => new Worker(tableUrl, { type: "module" });
// Neither line below is a worker: a comment, `// new Worker(new URL("./gone.js", import.meta.url))`, and a folder URL.
export const folder = new URL("./workers/", import.meta.url);
