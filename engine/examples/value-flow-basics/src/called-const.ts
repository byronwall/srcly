// A `const` bound to a call result holds a function when the call returns
// one. A call through that name runs the function, so the call is where the
// name's value is used: the walk goes from the name into the call and on from
// what the call returns. The module that calls it may be another one
// (`called-const-reader.ts`). The rule reads the callee and the function the
// engine resolves the call to, never the library that made the value.
import { query } from "@solidjs/router";

// A function written in the wrapping call: the `const` names the call's result.
// @trace called-query forward symbol loadNote @outcome called-query ok @edge called-query references proven held-function
export const loadNote = query(async (id: string) => { // @never-reaches called-back literal
  "use server";
  return { id, title: `note ${id}` };
}, "note");

async function readTitle(id: string): Promise<string> {
  return `title ${id}`;
}

// A declared function handed to the wrapping call: the same, through another name.
export const loadTitle = query(readTitle, "title"); // @trace called-named forward symbol loadTitle @outcome called-named ok

// A second name for the value: its call uses the value too.
// @trace called-alias forward query(readTitle, "alias") @outcome called-alias ok
const first = query(readTitle, "alias");
const second = first;

export async function titleOf(id: string): Promise<string> {
  return second(id); // @reaches called-alias return
}

// The program's own wrapper returns another function than the one it is given,
// so the engine does not know which function the call runs: the call still
// consumes the name's value, assumed (as before this rule).
function logged<A extends unknown[], R>(fn: (...args: A) => R): (...args: A) => R {
  return (...args) => fn(...args);
}

// @trace called-result forward symbol shout @outcome called-result assumed
export const shout = logged((text: string) => text.toUpperCase());

// A function called by its own name is the call's target, not a value the call
// consumes: no box for the name `double` stands before its call, and no use
// link leads from the name to the call.
// @trace called-direct-use forward symbol double @no-edge called-direct-use * * held-function
function double(n: number): number {
  return n * 2;
}

export function twice(n: number): number {
  // @trace called-direct backward double(n) @never-reaches called-direct value "double"
  return double(n); // @reaches called-direct-use return
}
