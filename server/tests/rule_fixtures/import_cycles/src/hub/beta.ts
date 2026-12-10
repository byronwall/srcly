import { alpha } from "./alpha";
import { delta } from "./delta";
import { epsilon } from "./epsilon";

export const beta = () => alpha() + delta() + epsilon();
