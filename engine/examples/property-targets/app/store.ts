// An inverse pair over storage: not pure, so not a target.
export type Settings = { theme: string; size: number };

// @excluded round-trip effect
export function fromStore(key: string): Settings {
  const raw = localStorage.getItem(key) ?? "";
  const [theme, size] = raw.split(",");
  return { theme: theme || "light", size: Number(size) || 12 };
}

export function toStore(settings: Settings): string {
  return `${settings.theme},${settings.size}`;
}
