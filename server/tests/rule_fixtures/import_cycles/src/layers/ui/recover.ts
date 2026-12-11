import { rows } from "../core/rows";
import { isActive } from "./status";

export function recover() {
  return isActive() ? rows() : 0;
}
