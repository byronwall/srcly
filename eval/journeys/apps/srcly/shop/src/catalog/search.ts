import type { Lamp } from "./labels";

export function findLamps(lamps: Lamp[], text: string): Lamp[] {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  return lamps.filter((lamp) => words.every((word) => lamp.title.toLowerCase().includes(word)));
}

export function cheapestFirst(lamps: Lamp[]): Lamp[] {
  return [...lamps].sort((a, b) => a.price - b.price);
}
