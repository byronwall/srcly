// Calls the consts of `called-const.ts` from another module.
import { loadNote, loadTitle, shout } from "./called-const";

// Backward, the call's value is what the function returns: the name it is called through is a use, never an origin.
export async function showNote(id: string): Promise<void> { // @visits called-back parameter
  // @trace called-back backward loadNote(id) @outcome called-back ok @no-edge called-back * * held-function
  console.log(await loadNote(id)); // @reaches called-query @visits called-query call "loadNote(id)"
}

export async function showTitle(id: string): Promise<void> {
  console.log(await loadTitle(id)); // @reaches called-named @visits called-named call "loadTitle(id)"
}

export function greet(name: string): void {
  console.log(shout(name)); // @reaches called-result
}

// Another binding with the same name is another value: its call is no use of the export.
export function trimmed(name: string): void {
  const loadNote = (text: string) => text.trim();
  console.log(loadNote(name)); // @never-reaches called-query
}
