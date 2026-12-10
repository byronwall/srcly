// Found: two files import definition.ts back, so the cut moves MIN_STEPS and MAX_STEPS out of it; no one import breaks the cycle.
import { MIN_STEPS } from "./definition";

export function Gauge() {
  return MIN_STEPS;
}
