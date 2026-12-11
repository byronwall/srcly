import { recover } from "./recover";

export function isActive() {
  return true;
}
export function status() {
  return recover();
}
