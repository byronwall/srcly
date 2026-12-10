// Not found: the import of plugin.ts runs when start() is called, not when the file loads.
export const name = "host";
export const start = async () => (await import("./plugin")).run();
