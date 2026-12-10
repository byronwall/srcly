// Found by "core never imports UI": a value import of a UI file.
import { Button } from "../ui/button";
// Not found: a type-only import.
import type { Panel } from "../ui/panel";

export const make = (p: Panel) => [Button, p];
