import { formatMoney } from "../common/money";

export type Line = { sku: string; title: string; price: number; quantity: number };

export function cartTotal(lines: Line[]): number {
  return lines.reduce((sum, line) => sum + line.price * line.quantity, 0);
}

export function cartSummary(lines: Line[]): string {
  const count = lines.reduce((n, line) => n + line.quantity, 0);
  return `${count} items, ${formatMoney(cartTotal(lines))}`;
}

export function mergeLines(lines: Line[]): Line[] {
  const bySku = new Map<string, Line>();
  for (const line of lines) {
    const seen = bySku.get(line.sku);
    if (seen) seen.quantity += line.quantity;
    else bySku.set(line.sku, { ...line });
  }
  return [...bySku.values()];
}
