// Not the cut: the definition reads view while it loads (it registers the component), so this import stays.
import { Chart } from "./view";

export const LIMIT = 3;
export const definition = { component: Chart, limit: LIMIT };
