import { z } from "zod";
import { generationFields, outcomeSchema } from "./primitives";

/**
 * Implicit state machines (docs/dataflow-engine.md, Implicit state): slots
 * that outlive one call and that several functions write together, with no
 * code that names the states. Four rules, each a count with its evidence,
 * never a score of how bad a file is:
 *
 * - `clusters` (Rule A): 3+ slots that 2+ functions each write 2+ of.
 * - `tokens` (Rule B): a counter that some functions bump and others compare
 *   before they write. A slot written behind the comparison that no bumper
 *   resets keeps a stale value; `stuck` when the same function set it first
 *   (a busy flag that stays on).
 * - `statuses` (Rule C): one cell set to 4+ string values by 4+ functions.
 * - `lateAnswers` (Rule D): a cell written once a request settles, with
 *   nothing to prove that a newer run of the same work has not answered.
 *
 * Lines are 1-based, like every contract.
 */
export const stateFunctionSchema = z.strictObject({
  /** The named function (`start`), a JSX handler (`<onClick>`), or `<module>`. */
  name: z.string(),
  line: z.number().int().positive(),
  /** Set when the function is in another file than the slots: a view that calls a store's setters. */
  file: z.string().optional(),
});

/** A test that reads 2+ of a cluster's slots, with the tests around it (`<Show when>`, an enclosing `if`): a combination the code checks. */
export const stateGuardSchema = z.strictObject({
  file: z.string(),
  line: z.number().int().positive(),
  slots: z.array(z.string()),
});

export const stateWriterSchema = z.strictObject({
  ...stateFunctionSchema.shape,
  /** The cluster's slots this function writes. */
  slots: z.array(z.string()),
  /** The line of each write of a cluster slot in this function, for code-viewer marks. */
  lines: z.array(z.number().int().positive()),
});

export const stateClusterSchema = z.strictObject({
  /** Relative to the engine root. */
  file: z.string(),
  /** Slots that two or more writers write together: `this.pending`, `onDisk`, a signal's getter name. */
  slots: z.array(z.string()),
  writers: z.array(stateWriterSchema),
  /** Writers left out as loads or resets (`reset`, `init`, `load`, `dispose`, …). */
  resets: z.array(z.string()),
  /** slots × writers: ranks clusters against each other, nothing more. */
  score: z.number().int().nonnegative(),
  /** Tests of the slots, the cluster's file first, then other files (a view that guards the store's transition). */
  guards: z.array(stateGuardSchema),
});

export const tokenFindingSchema = z.strictObject({
  slot: z.string(),
  /** The function that writes `slot` behind the token comparison. */
  writer: stateFunctionSchema,
  /** Lines of the guarded writes. */
  lines: z.array(z.number().int().positive()),
  /** The writer also set the slot before the guard: a busy flag the superseding call never clears. */
  stuck: z.boolean(),
  /** Bumpers that supersede the work and never write `slot`, directly or through the file's functions they call. */
  missing: z.array(stateFunctionSchema),
});

export const stateTokenSchema = z.strictObject({
  file: z.string(),
  token: z.string(),
  bumpers: z.array(stateFunctionSchema),
  guardUsers: z.array(stateFunctionSchema),
  findings: z.array(tokenFindingSchema),
});

export const stateStatusSchema = z.strictObject({
  file: z.string(),
  /** The cell's getter name. */
  cell: z.string(),
  /** Each value, the functions that set it, and the lines in the cell's own file that set it (a writer in another file carries its `file`). */
  values: z.array(z.strictObject({ value: z.string(), writers: z.array(stateFunctionSchema), lines: z.array(z.number().int().positive()) })),
  /** Distinct functions that set a literal value. */
  writers: z.number().int().nonnegative(),
});

export const stateLateAnswerSchema = z.strictObject({
  /** The file of the write. */
  file: z.string(),
  /** The cell's getter name. */
  slot: z.string(),
  /** The file that declares the cell, when it is another one. */
  home: z.string().optional(),
  writer: stateFunctionSchema,
  /** Lines of the writes that an older answer can reach. */
  lines: z.array(z.number().int().positive()),
  /** What starts the work again: an effect by its call's name, or a JSX handler (`<onChange>`). */
  runs: z.array(stateFunctionSchema),
  /** The function checks that the run is current before another write, and misses these. */
  checked: z.boolean(),
});

export const stateSignalsResultSchema = z.strictObject({
  outcome: outcomeSchema,
  ...generationFields,
  reason: z.string().nullable(),
  /** Every file the rules read: a file listed here with no hit was analyzed and has none. */
  files: z.array(z.string()),
  clusters: z.array(stateClusterSchema),
  tokens: z.array(stateTokenSchema),
  statuses: z.array(stateStatusSchema),
  lateAnswers: z.array(stateLateAnswerSchema),
  counts: z.strictObject({
    files: z.number().int().nonnegative(),
    clusters: z.number().int().nonnegative(),
    tokens: z.number().int().nonnegative(),
    /** Token findings whose writer set the slot before the guard. */
    stuck: z.number().int().nonnegative(),
    /** Every other token finding: low-priority detail. */
    stale: z.number().int().nonnegative(),
    statuses: z.number().int().nonnegative(),
    lateAnswers: z.number().int().nonnegative(),
  }),
});

export type StateFunction = z.infer<typeof stateFunctionSchema>;
export type StateGuard = z.infer<typeof stateGuardSchema>;
export type StateCluster = z.infer<typeof stateClusterSchema>;
export type StateToken = z.infer<typeof stateTokenSchema>;
export type StateLateAnswer = z.infer<typeof stateLateAnswerSchema>;
export type StateStatus = z.infer<typeof stateStatusSchema>;
export type StateSignalsResult = z.infer<typeof stateSignalsResultSchema>;
