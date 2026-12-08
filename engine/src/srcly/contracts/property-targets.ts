import { z } from "zod";
import { generationFields, outcomeSchema } from "./primitives";

/**
 * Pure top-level functions whose shape implies a property a test could check
 * (TASK-0115): a round trip (an inverse pair), a comparator, an idempotent
 * cleanup, or a string parser (a fuzz target). Shapes come from the checker's
 * types and the call sites, purity from `functionEffects`. Decision points
 * and whether a test names the function are the server's to add.
 */
export const propertyShapeSchema = z.enum(["round-trip", "comparator", "idempotent", "parser"]);

export const propertyPlaceSchema = z.strictObject({
  name: z.string(),
  /** Relative to the engine root. */
  file: z.string(),
  /** The declaring statement's first and last lines (with `export const`). */
  line: z.number().int().positive(),
  endLine: z.number().int().positive(),
});

/** Top-level code that uses a target: `depth` 1 names it, 2 uses a depth-1 caller. */
export const propertyCallerSchema = z.strictObject({
  /** The top-level declaration that holds the use, or `(module code)` for a top-level statement with no name. */
  name: z.string(),
  file: z.string(),
  line: z.number().int().positive(),
  depth: z.number().int().min(1).max(2),
  /** At depth 2, the depth-1 caller this one uses, as `file:line`. */
  via: z.string().optional(),
});

export const propertyTargetSchema = z.strictObject({
  shape: propertyShapeSchema,
  ...propertyPlaceSchema.shape,
  /** The inverse of a round trip (the encoder; this one decodes), null for the other shapes. */
  partner: propertyPlaceSchema.nullable(),
  /** A round trip's encoder call on `p`, a value the decoder returned: `formatTitle(p)`, or `formatTitle(p.description, p.tags)` when it takes the fields. Null for the other shapes. */
  call: z.string().nullable(),
  /** The signature as the checker prints it, clipped. */
  signature: z.string(),
  /** Why it has the shape: the sort call it is passed to, the split of its input, the inverse types. */
  evidence: z.string(),
  /** A comparator whose parameters admit null or undefined. */
  nullable: z.boolean(),
  /** The return type as the checker prints it, clipped. */
  returns: z.string(),
  /** Code in the Program that uses it (or its partner), at most 2 hops away; empty when nothing does. */
  callers: z.array(propertyCallerSchema),
});

/** A function with a shape that is not a target because it is not pure. */
export const propertyExclusionSchema = z.strictObject({
  shape: propertyShapeSchema,
  ...propertyPlaceSchema.shape,
  /** `effect`: a `functionEffects` fact (its kind in `detail`); `frontier`: a place the analysis could not follow. */
  why: z.enum(["effect", "frontier"]),
  detail: z.string(),
});

export const propertyTargetsResultSchema = z.strictObject({
  outcome: outcomeSchema,
  ...generationFields,
  reason: z.string().nullable(),
  targets: z.array(propertyTargetSchema),
  excluded: z.array(propertyExclusionSchema),
  /** Every first-party program file the op read, relative to the engine root. */
  files: z.array(z.string()),
  counts: z.strictObject({
    files: z.number().int().nonnegative(),
    functions: z.number().int().nonnegative(),
    targets: z.number().int().nonnegative(),
    excluded: z.number().int().nonnegative(),
  }),
});

export type PropertyShape = z.infer<typeof propertyShapeSchema>;
export type PropertyPlace = z.infer<typeof propertyPlaceSchema>;
export type PropertyCaller = z.infer<typeof propertyCallerSchema>;
export type PropertyTarget = z.infer<typeof propertyTargetSchema>;
export type PropertyExclusion = z.infer<typeof propertyExclusionSchema>;
export type PropertyTargetsResult = z.infer<typeof propertyTargetsResultSchema>;
