// @property parser @no-finding script
export function parseFlags(argv: string): Record<string, boolean> {
  const flags: Record<string, boolean> = {};
  for (const word of argv.split(" ")) {
    if (!word) continue;
    if (!word.startsWith("--")) return {};
    flags[word.slice(2)] = true;
  }
  return flags;
}
