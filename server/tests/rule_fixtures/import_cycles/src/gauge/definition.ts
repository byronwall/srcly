// Not the cut: both imports are read while the file loads.
import { Gauge } from "./Gauge";
import { GaugePanel } from "./GaugePanel";

export const MIN_STEPS = 1;
export const MAX_STEPS = 9;
export const definition = { component: Gauge, panel: GaugePanel };
