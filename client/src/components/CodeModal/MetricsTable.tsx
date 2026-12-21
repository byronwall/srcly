import { For, Show } from "solid-js";
import { metricSections } from "../../utils/metricApplicability";
import { witnessOf } from "../../utils/explorerColumns";
import { formatMetricValue, naReasonFor } from "../../utils/metricsStore";
import { cx } from "../ui/classes";

// Rows whose Scope and File max compare functions: they get a rank in the file.
const RANKED = new Set(["complexity", "cognitive_complexity"]);
// Below this many functions a percentile says little; the rank alone shows.
const THIN_COHORT = 5;

/** The file's functions' values for a metric (methods and callbacks included, display scopes skipped). */
function fileFunctionValues(fileNode: any, id: string): number[] {
  const out: number[] = [];
  const stack = [...(fileNode?.children ?? [])];
  while (stack.length) {
    const n = stack.pop();
    const v = n?.metrics?.[id];
    if (n?.type === "function" && n.kind === "function" && typeof v === "number") out.push(v);
    stack.push(...(n?.children ?? []));
  }
  return out.sort((a, b) => a - b);
}

/**
 * Where a value stands among the file's functions, in words that need no color:
 * "rank 1 of 26 · p96" (the median in the title). With no scope, the file's median.
 */
export function fileRank(values: number[], scopeValue: number | null): { text: string; title: string } | null {
  const n = values.length;
  if (n < 2) return null;
  const median = n % 2 ? values[(n - 1) / 2] : (values[n / 2 - 1] + values[n / 2]) / 2;
  const med = Number.isInteger(median) ? String(median) : median.toFixed(1);
  if (scopeValue === null) {
    return { text: `median ${med} · ${n} fns`, title: `The median of this file's ${n} functions is ${med}.` };
  }
  const rank = 1 + values.filter((v) => v > scopeValue).length;
  const below = values.filter((v) => v < scopeValue).length;
  const pct = Math.round((100 * below) / n);
  const title = `Rank ${rank} of ${n} functions in this file; higher than ${below} of them; median ${med}.`;
  if (n < THIN_COHORT) return { text: `rank ${rank} of ${n} fns`, title };
  return { text: `rank ${rank} of ${n} · p${pct}`, title };
}

/**
 * One table of the metrics that apply to this file: grouped Size ·
 * Complexity · language, with the open scope's value beside the file's.
 * Rows whose lines can be located toggle an overlay on the code.
 */
export function MetricsTable(props: {
  path: string;
  fileNode: any;
  scopeNode: any;
  scopeName: () => string | null;
  canLocate: (metricId: string) => boolean;
  activeMetric: () => string | null;
  onToggleMetric: (metricId: string) => void;
  /** How the active metric's marks add up to its value. */
  markSummary?: () => string | null;
  /** Open a scope of this file (the function or component behind a max). */
  onSelectNode?: (node: any) => void;
}) {
  const sections = () => metricSections(props.path, props.fileNode, props.scopeNode);
  const hasScope = () => Boolean(props.scopeNode);
  const hasFileOnlyRows = () =>
    hasScope() && sections().some((s) => s.rows.some((r) => r.scope === undefined));
  const hasNARows = () => sections().some((s) => s.rows.some((r) => r.file === null || r.scope === null));
  // The file's N/A rows grouped by reason, one line each with the rows it covers (#876):
  // activity, implicit state and the data-flow signals each say why, and how to get the count.
  const naGroups = () => {
    const groups = new Map<string, string[]>();
    for (const s of sections())
      for (const r of s.rows) {
        if (r.file !== null) continue;
        const reason = naReasonFor(props.fileNode?.metrics, r.id) || "not measured here";
        groups.set(reason, [...(groups.get(reason) ?? []), r.label]);
      }
    if (!groups.size) return [{ reason: props.fileNode?.metrics?.na_reason || "not measured here", labels: [] as string[] }];
    return [...groups].map(([reason, labels]) => ({ reason, labels }));
  };
  // "—": measured per file only. "N/A": doesn't apply here, skipped, or nothing to average.
  const cell = (id: string, value: number | null | undefined) =>
    value === undefined ? "—" : value === null ? "N/A" : formatMetricValue(id, value);
  const witness = (id: string) => (props.fileNode ? witnessOf(props.fileNode, id) : null);
  const witnessNode = (id: string) => {
    const w = witness(id);
    if (!w) return null;
    const stack = [...(props.fileNode?.children ?? [])];
    while (stack.length) {
      const n = stack.pop();
      if (n?.path === w.path) return n;
      stack.push(...(n?.children ?? []));
    }
    return null;
  };
  const rank = (id: string, scope: number | null | undefined) => {
    if (!RANKED.has(id)) return null;
    if (hasScope() && (props.scopeNode?.kind !== "function" || typeof scope !== "number")) return null;
    return fileRank(fileFunctionValues(props.fileNode, id), hasScope() ? (scope as number) : null);
  };
  const anyLocatable = () => sections().some((s) => s.rows.some((r) => props.canLocate(r.id)));

  return (
    <div>
      {/* Three fixed lines, so picking a metric never shifts the table. */}
      <p
        class="mb-2 line-clamp-3 h-[45px] pl-1.5 text-[11px] leading-[15px] text-[var(--plc-on-subtle)]"
        data-mark-summary
        title={props.markSummary?.() ?? undefined}
      >
        <Show
          when={props.activeMetric()}
          fallback={anyLocatable() ? "Click a metric to mark its lines in the code" : ""}
        >
          {props.markSummary?.() ?? "Marked in the code · Esc clears"}
        </Show>
      </p>
      <table class="w-full table-fixed border-collapse text-[12px]">
        <colgroup>
          <col />
          <Show when={hasScope()}>
            <col class="w-14" />
          </Show>
          <col class="w-14" />
        </colgroup>
        <thead>
          <tr class="border-b border-[var(--plc-border)] text-[11px] text-[var(--plc-on-subtle)]">
            <th class="pb-1 pl-1.5 text-left font-medium">Metric</th>
            <Show when={hasScope()}>
              <th class="truncate pb-1 pr-1.5 text-right font-medium" title={props.scopeName() ?? undefined}>
                Scope
              </th>
            </Show>
            <th class="pb-1 pr-1.5 text-right font-medium">File</th>
          </tr>
        </thead>
        <For each={sections()}>
          {(section) => (
            <tbody>
              <tr>
                <th
                  colSpan={hasScope() ? 3 : 2}
                  class="pb-0.5 pl-1.5 pt-2.5 text-left text-[11px] font-semibold text-[var(--plc-on-subtle)]"
                >
                  {section.title}
                </th>
              </tr>
              <For each={section.rows}>
                {(row) => {
                  const locatable = () => props.canLocate(row.id);
                  const active = () => props.activeMetric() === row.id;
                  return (
                    <tr
                      data-metric-row={row.id}
                      role={locatable() ? "button" : undefined}
                      tabIndex={locatable() ? 0 : undefined}
                      aria-pressed={locatable() ? active() : undefined}
                      title={locatable() ? (active() ? "Clear the overlay" : "Mark these lines in the code") : undefined}
                      onClick={() => locatable() && props.onToggleMetric(row.id)}
                      // The app-wide :focus-visible ring would box the row after a
                      // click plus [ / ]; the row shows focus with its tint instead.
                      style={{ outline: "none" }}
                      onKeyDown={(e) => {
                        if (locatable() && (e.key === "Enter" || e.key === " ")) {
                          e.preventDefault();
                          props.onToggleMetric(row.id);
                        }
                      }}
                      class={cx(
                        "transition-colors duration-150",
                        locatable() && "cursor-pointer",
                        active()
                          ? "bg-[var(--plc-warning-subtle)]"
                          : locatable() && "hover:bg-[var(--plc-surface-muted)] focus-visible:bg-[var(--plc-surface-muted)]"
                      )}
                    >
                      <td
                        class={cx(
                          "truncate rounded-l py-[5px] pl-1.5 pr-2",
                          active()
                            ? "font-semibold text-[var(--plc-on-surface)]"
                            : locatable()
                              ? "text-[var(--plc-on-surface)]"
                              : "text-[var(--plc-on-subtle)]"
                        )}
                      >
                        {row.label}
                        {/* A max names the function or component that sets it; click to open it. */}
                        <Show when={witness(row.id)}>
                          {(w) => (
                            <button
                              type="button"
                              class="plc-data-sm block max-w-full truncate text-left font-normal text-[var(--plc-on-subtle)] hover:text-[var(--plc-accent)]"
                              title={`Open ${w().name}${w().start_line > 0 ? ` (line ${w().start_line})` : ""}`}
                              disabled={!witnessNode(row.id) || !props.onSelectNode}
                              onClick={(e) => {
                                e.stopPropagation();
                                props.onSelectNode?.(witnessNode(row.id));
                              }}
                            >
                              in <span class="underline decoration-dotted underline-offset-2">{w().name}</span>
                              {w().start_line > 0 ? ` · L${w().start_line}` : ""}
                            </button>
                          )}
                        </Show>
                        {/* Why the file has no value: the reason the server gave, not a bare N/A. */}
                        <Show when={row.file === null && naReasonFor(props.fileNode?.metrics, row.id)}>
                          {(reason) => (
                            <span data-na-row-reason class="plc-data-sm block truncate font-normal text-[var(--plc-on-subtle)]" title={reason()}>
                              {reason()}
                            </span>
                          )}
                        </Show>
                        {/* How far the value sits from the file's other functions; text, so it survives a saturated color. */}
                        <Show when={rank(row.id, row.scope)}>
                          {(r) => (
                            <span data-file-rank class="plc-data-sm block truncate font-normal text-[var(--plc-on-subtle)]" title={r().title}>
                              {r().text}
                            </span>
                          )}
                        </Show>
                      </td>
                      <Show when={hasScope()}>
                        <td
                          class={`plc-data-sm py-[5px] pr-1.5 text-right ${
                            row.scope === undefined ? "text-[var(--plc-on-disabled)]" : "text-[var(--plc-on-surface)]"
                          }`}
                        >
                          {cell(row.id, row.scope)}
                        </td>
                      </Show>
                      <td
                        class={`plc-data-sm rounded-r py-[5px] pr-1.5 text-right ${
                          row.file === null
                            ? "text-[var(--plc-on-disabled)]"
                            : hasScope()
                              ? "text-[var(--plc-on-muted)]"
                              : "text-[var(--plc-on-surface)]"
                        }`}
                        title={row.file === null ? naReasonFor(props.fileNode?.metrics, row.id) || undefined : undefined}
                      >
                        {cell(row.id, row.file)}
                      </td>
                    </tr>
                  );
                }}
              </For>
            </tbody>
          )}
        </For>
      </table>
      <Show when={hasFileOnlyRows()}>
        <p class="mt-2 pl-1.5 text-[11px] text-[var(--plc-on-subtle)]">— measured per file only</p>
      </Show>
      <Show when={hasNARows()}>
        <ul class="mt-1 space-y-0.5 pl-1.5 text-[11px] text-[var(--plc-on-subtle)]" data-na-reasons>
          <For each={naGroups()}>
            {(g) => (
              <li data-na-reason={g.reason}>
                N/A
                <Show when={g.labels.length}>
                  {" "}
                  <span class="text-[var(--plc-on-muted)]">({g.labels.join(", ")})</span>
                </Show>
                : {g.reason}
              </li>
            )}
          </For>
        </ul>
      </Show>
    </div>
  );
}
