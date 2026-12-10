// formatBytes: the same body as uploads.ts, under another parameter name.
export function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  return `${(size / 1024).toFixed(1)} KB`;
}

// keyOf takes a point here and a scene in scene.ts, with other bodies: a shared name, not a copy.
export const keyOf = (point: { x: number; y: number }) => `${point.x}:${point.y}`;

// get* names a role, not a job: never reported.
export function getLabel(id: string) {
  return id.toUpperCase();
}
