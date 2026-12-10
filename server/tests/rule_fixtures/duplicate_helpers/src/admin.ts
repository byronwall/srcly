// Found here: the only formatBytes that has a GB case.
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

export const keyOf = (svg: SVGElement) => svg.getAttribute("viewBox") ?? "";

export function getLabel(id: string) {
  return id.toUpperCase();
}
