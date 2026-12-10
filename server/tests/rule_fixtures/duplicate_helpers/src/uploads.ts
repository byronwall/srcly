// formatBytes: the same body as archive.ts. Line breaks and a missing return annotation do not count.
export function formatBytes(bytes: number) {
  if (bytes < 1024)
    return `${bytes} B`;
  // KB is enough for uploads.
  return `${(bytes / 1024).toFixed(1)} KB`;
}
