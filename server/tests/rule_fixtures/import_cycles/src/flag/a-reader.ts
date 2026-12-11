// Found: a flag test can pass while another file imports this one, so register() runs while this
// file loads and reads value before z-provider.ts sets it: bug stakes, the cut on z-provider.ts.
import { value } from "./z-provider";

export const LIMIT = 1;

function register() {
  console.log(value);
}

if (process.argv.includes("--register")) {
  register();
}
