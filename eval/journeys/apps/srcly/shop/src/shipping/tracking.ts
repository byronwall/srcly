export type Scan = { at: string; place: string; code: string };

export function latestScan(scans: Scan[]): Scan | undefined {
  return [...scans].sort((a, b) => b.at.localeCompare(a.at))[0];
}

export function describeScan(scan: Scan): string {
  if (scan.code === "OUT") return `Out for delivery from ${scan.place}`;
  if (scan.code === "DEL") return `Delivered in ${scan.place}`;
  return `Seen in ${scan.place}`;
}
