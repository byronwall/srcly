// Found: a "transforms" file imports a "ui" file, against [layers]. The cut moves isActive out of status.ts,
// which removes this import and recover.ts's; removing status.ts's import of recover.ts breaks it too, but goes with the layers.
import { isActive } from "../ui/status";

export function rows() {
  return isActive() ? 1 : 0;
}
