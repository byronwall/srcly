// Found, with bug stakes: the arrow is called where it is written, so it reads Thing while this file loads.
import { Thing } from "./thing";

export const SIZE = 1;
export const registry = (() => ({ component: Thing }))();
