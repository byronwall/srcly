export const STEP = 1;

export function toggled(list: string[], id: string): string[] {
  return list.includes(id) ? list.filter((other) => other !== id) : [...list, id];
}

export function moved(index: number, by: number): number {
  return Math.max(0, index + by * STEP);
}
