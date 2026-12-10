// Not checked: srcly cannot resolve "~/missing", so the rule cannot say this file is clean.
import { thing } from "~/missing";

export const use = () => thing;
