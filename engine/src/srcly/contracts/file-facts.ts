import { z } from "zod";
import { generationFields, outcomeSchema } from "./primitives";

/**
 * Tier-1 file facts: every data-flow rule that needs only the Program and the
 * checker, for every first-party program file, with no route and no render
 * path. A file's value for a rule is the number of its findings with that
 * rule: one list, so a count and its marks cannot differ.
 *
 * - `impossible-defense`: a `??` or `?.` read whose guarded value has a type
 *   with no null or undefined, and whose presence the code proves.
 * - `repeated-fork`: a component that tests one discriminant at several sibling
 *   branch sites (files with JSX only).
 * - `context-relay`, `broad-prop-bundle`: a parent that reads context hands a
 *   bundle of props to a same-feature child.
 * - `dropped-promise`: a statement whose promise nothing awaits, returns,
 *   stores or catches.
 * - `outside-write`: a write, in a function, to what outlives its call: a field
 *   of a parameter the caller owns, or module-level state.
 * - `io-site`: a call or write the effects walk proves is I/O.
 */
export const factRuleSchema = z.enum([
  "impossible-defense", "repeated-fork", "context-relay", "broad-prop-bundle",
  "dropped-promise", "outside-write", "io-site",
]);

export const factFindingSchema = z.strictObject({
  rule: factRuleSchema,
  /** Relative to the engine root. */
  file: z.string(),
  line: z.number().int().positive(),
  column: z.number().int().positive(),
  endLine: z.number().int().positive(),
  message: z.string(),
});

export const fileFactsResultSchema = z.strictObject({
  outcome: outcomeSchema,
  ...generationFields,
  reason: z.string().nullable(),
  /** Every first-party program file: a file listed here was read. */
  files: z.array(z.strictObject({
    file: z.string(),
    /** The file has a JSX element or fragment: repeated forks and the render-path metrics apply. */
    jsx: z.boolean(),
    /** Units the effects walk read: callables with a body, plus the module's top level. */
    units: z.number().int().nonnegative(),
  })),
  findings: z.array(factFindingSchema),
  counts: z.strictObject({
    files: z.number().int().nonnegative(),
    /** Every `??` and `?.` read. */
    guards: z.number().int().nonnegative(),
    /** Guards whose type holds no null, left open because the code does not prove it, by boundary origin. */
    unproven: z.record(z.string(), z.number().int().nonnegative()),
    units: z.number().int().nonnegative(),
    /** Frontiers of the direct effects walk: places it could not see past. */
    stops: z.number().int().nonnegative(),
  }),
});

export type FactRule = z.infer<typeof factRuleSchema>;
export type FactFinding = z.infer<typeof factFindingSchema>;
export type FileFactsResult = z.infer<typeof fileFactsResultSchema>;
