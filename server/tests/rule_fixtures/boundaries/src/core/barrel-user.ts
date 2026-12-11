// One finding for "core never imports UI": one import names src/ui/index.ts, though it passes two files through.
import { Button, space } from "../ui";

export const both = () => [Button, space];
