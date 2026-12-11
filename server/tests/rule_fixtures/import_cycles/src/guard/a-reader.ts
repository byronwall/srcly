// Found: main() runs only when this file is the entry point, after z-provider.ts loads, so reading
// value there is no load-order risk: style stakes.
import { pathToFileURL } from "node:url";
import { value } from "./z-provider";

export const LIMIT = 1;

function main() {
  console.log(value);
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  main();
}
