import { z } from "zod";
import { generationFields, outcomeSchema } from "./primitives";

/**
 * Every gesture the code handles (TASK-0230): a JSX event handler or a global
 * listener, once per key and per modifier the handler reads. Read from code,
 * never seen in the running app: a gesture that is absent is unknown, not dead.
 */
export const gestureEffectSchema = z.strictObject({
  /** The state it writes, or the call that leaves the code (`navigate`, `clipboard.writeText`). */
  target: z.string(),
  /** The value as written, clipped. */
  value: z.string(),
  /** The call on the way that says what is asked for: `go({ code })` when the write is `location = next`. */
  via: z.string().nullable(),
  /** The conditions the key and modifier do not settle, as written. */
  when: z.array(z.string()),
  /** `file:line` of the write. */
  at: z.string(),
});

export const gestureSchema = z.strictObject({
  /** The component whose JSX passes the handler, relative to the engine root. */
  file: z.string(),
  line: z.number().int().positive(),
  component: z.string(),
  /** `click`, `cmd-click`, `right-click`, `key Escape`, `drop`, ... */
  do: z.string(),
  /** The element's tag, or the listener's target (`window`). */
  element: z.string(),
  global: z.boolean(),
  /** The handler's own name (`openRow`), null for an inline one. */
  handler: z.string().nullable(),
  /** The words on the element, or the expression that gives them in braces. */
  words: z.string().nullable(),
  /** The type of the list item the element stands for (`FolderNode`). */
  item: z.string().nullable(),
  hint: z.string().nullable(),
  /** The modifiers the handler reads; any other one acts as the plain gesture. */
  modifiers: z.array(z.enum(["cmd", "shift", "alt"])),
  effects: z.array(gestureEffectSchema),
  /** All effects, before the list is cut. 0: the handler was found and nothing it does was recognised. */
  effectCount: z.number().int().nonnegative(),
  /**
   * What the handler runs for this gesture: its own code with the branches the
   * key and modifier rule out left out, and every first-party function and
   * constant it reaches. Local names, types, comments and layout do not count.
   */
  fingerprint: z.string(),
  /** Indexes into `functions`: what the fingerprint covers beside the handler. */
  reaches: z.array(z.number().int().nonnegative()),
});

/** A first-party function or constant some gesture reaches. */
export const gestureFunctionSchema = z.strictObject({
  /** `file::Outer.name`, with `~2` for the second of one name. */
  id: z.string(),
  line: z.number().int().positive(),
  hash: z.string(),
});

export const gesturesResultSchema = z.strictObject({
  outcome: outcomeSchema,
  ...generationFields,
  reason: z.string().nullable(),
  /** Which rule made the fingerprints: two results with different values cannot be compared. */
  fingerprints: z.string(),
  gestures: z.array(gestureSchema),
  functions: z.array(gestureFunctionSchema),
  counts: z.strictObject({ files: z.number().int().nonnegative(), gestures: z.number().int().nonnegative(), unread: z.number().int().nonnegative() }),
});

export type Gesture = z.infer<typeof gestureSchema>;
export type GestureEffect = z.infer<typeof gestureEffectSchema>;
export type GesturesResult = z.infer<typeof gesturesResultSchema>;
