import { z } from "zod";
import { generationFields, outcomeSchema } from "./primitives";

/**
 * Tier-2 evidence for srcly's pipelines (M7): the four render-path metrics per
 * file and the work-packet Markdown that `srcly report --dataflow` writes as
 * `dataflow.md`. All of it comes from one legacy report (`fullReport()`), so it
 * is slow: minutes on a big app. Only a batch caller asks for it. Every rule
 * that needs only the checker (impossible defenses, repeated forks, relays)
 * is `fileFacts`' (tier 1).
 */
/** The worst render path in a file. Each is a count, never a score. */
export const fileMetricsSchema = z.strictObject({
  /** The most component boundaries one of the file's render sinks crosses (prop relay). */
  relayHops: z.number().int().nonnegative(),
  /** The most render sinks one of the file's sinks' sources also feeds. */
  fanOut: z.number().int().nonnegative(),
  /** The most representation-only steps (alias, pack, spread) on one of the file's render paths. */
  representationChanges: z.number().int().nonnegative(),
  /** The most steps from a source to one of the file's JSX sinks. */
  pathDepth: z.number().int().nonnegative(),
});

export const fileSignalsResultSchema = z.strictObject({
  outcome: outcomeSchema,
  ...generationFields,
  reason: z.string().nullable(),
  /**
   * Every first-party program file, sinks or not: a file listed here was analyzed.
   * `jsx`: the file has a JSX element or fragment; with none, its render-path metrics do not apply.
   */
  files: z.array(z.strictObject({ file: z.string(), jsx: z.boolean(), metrics: fileMetricsSchema })),
  /** `dataflow.md`: work packets, defensive ledger, repeated forks, prop and context relay, fan-out. */
  markdown: z.string(),
});

export type FileMetrics = z.infer<typeof fileMetricsSchema>;
export type FileSignalsResult = z.infer<typeof fileSignalsResultSchema>;
