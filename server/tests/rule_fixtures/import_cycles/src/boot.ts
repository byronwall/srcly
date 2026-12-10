// Found: a module-level `await import()` loads app-shell.ts while boot.ts loads.
const { start } = await import("./app-shell");

export const ready = start();
