export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  // KB is enough for uploads.
  return `${(bytes / 1024).toFixed(1)} KB`;
}

export const keyOf = (scene: Scene) => scene.nodes.map((n) => n.id).sort().join("|");

type Scene = { nodes: { id: string }[] };

export function getLabel(id: string) {
  return id.toUpperCase();
}
