import { For, Show, createResource } from "solid-js";
import { cx } from "../ui/classes";
import { notChecked, type FindingsTool } from "../../utils/metricsStore";
import { scanStore } from "../../state/scanStore";
import { openFindings } from "../../viz/findings/open";

type Finding = {
  line: number;
  column: number;
  rule: string;
  message: string;
  severity: "error" | "warning";
  tool: string;
};
type FileFindingsResponse = {
  /** `partial`: what was found stands as a lower bound; `reason` says which checker failed on the file. */
  status: "ok" | "partial" | "running" | "na";
  reason: string;
  tools: FindingsTool[];
  findings: Finding[];
};

async function fetchFindings(path: string, root: string, scan: string | null): Promise<FileFindingsResponse> {
  const query = new URLSearchParams({ path, ...(root && { root }), ...(scan && { scan }) });
  const res = await fetch(`/api/files/findings?${query}`);
  if (!res.ok) return { status: "na", reason: `Couldn't read the checks (${res.status})`, tools: [], findings: [] };
  return (await res.json()) as FileFindingsResponse;
}

const toolName = (tools: FindingsTool[], id: string) => tools.find((t) => t.id === id)?.tool ?? id.split(":")[0];

/**
 * The lint/type-check findings for the file: the evidence behind Findings
 * and Errors, labelled with the checker that ran. Click one to go to its line.
 * It reads them again when the scan's checks finish, and links to the file's
 * findings in the Findings view.
 */
export function FileFindings(props: { path: string; onJump: (line: number) => void }) {
  const status = () => (scanStore.data()?.findings as { status?: string } | undefined)?.status;
  const root = () => String(scanStore.data()?.path ?? "");
  const [data] = createResource(() => ({ path: props.path, root: root(), scan: scanStore.scanId(), status: status() }), (k) => fetchFindings(k.path, k.root, k.scan));
  const inScan = () => Boolean(scanStore.scanId() && root() && props.path.startsWith(root()));
  return (
    <section class="mb-3 border-b border-[var(--plc-divider)] pb-2.5" aria-label="Findings">
      <h3 class="mb-1 flex items-baseline gap-2 pl-1.5 text-[11px] font-semibold text-[var(--plc-on-subtle)]">
        Findings
        <Show when={data()?.status === "ok"}>
          <span class="plc-data-sm font-normal normal-case tracking-normal text-[var(--plc-on-disabled)]">
            {data()!.findings.length}
          </span>
        </Show>
        <Show when={inScan()}>
          <button
            type="button"
            class="ml-auto pr-1.5 font-normal normal-case tracking-normal text-[var(--plc-accent)] hover:underline"
            title="List this file's findings, ranked, in the Findings view"
            data-file-findings-view
            onClick={() => openFindings(props.path)}
          >
            In Findings view →
          </button>
        </Show>
      </h3>
      <Show
        when={data()}
        fallback={<p class="pl-1.5 text-[11px] text-[var(--plc-on-disabled)]">Reading checks…</p>}
      >
        {(res) => (
          <>
            <Show when={res().tools.length > 0}>
              <p
                class="mb-1 truncate pl-1.5 text-[11px] text-[var(--plc-on-subtle)]"
                title={res().tools.map((t) => (t.status === "ok" ? t.label : `${t.label}: ${t.reason}`)).join("\n")}
              >
                Checked by {res().tools.map((t) => t.label).join(", ")}
              </p>
            </Show>
            <For each={res().tools.flatMap((t) => (t.status === "ok" ? notChecked(t).map((g) => `${t.label}: ${g}`) : []))}>
              {/* A rule its checker could not finish: its 0 here is not a clean 0. */}
              {(gap) => (
                <p class="truncate pl-1.5 text-[11px] text-[var(--plc-on-disabled)]" title={gap} data-not-checked>
                  {`Not checked: ${gap}`}
                </p>
              )}
            </For>
            <Show when={res().status === "partial" || (res().status === "na" && res().findings.length > 0)}>
              {/* A checker that failed partway: what it found stands as a lower bound; the file is not fully checked. */}
              <p class="pl-1.5 text-[11px] text-[var(--plc-warning)] [overflow-wrap:anywhere]" data-findings-partial>
                {res().status === "partial" ? `At least ${res().findings.length}: ${res().reason}` : `N/A: ${res().reason}`}
              </p>
            </Show>
            <Show
              when={res().status !== "running" && res().findings.length > 0}
              fallback={
                <p class="pl-1.5 text-[11px] text-[var(--plc-on-disabled)]">
                  {res().status === "ok"
                    ? "Clean: no findings"
                    : res().status === "partial"
                      ? "None found in what was checked"
                    : res().status === "running"
                      ? "Checks are still running…"
                      : `N/A: ${res().reason}`}
                </p>
              }
            >
              <ol class="flex flex-col">
                <For each={res().findings}>
                  {(f) => (
                    <li>
                      <button
                        type="button"
                        class="w-full rounded px-1.5 py-1 text-left hover:bg-[var(--plc-surface-hover)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--plc-border-focus)]"
                        title={`${toolName(res().tools, f.tool)} ${f.rule} (${f.severity}) at line ${f.line}:${f.column}\n\n${f.message}`}
                        onClick={() => props.onJump(f.line)}
                      >
                        <div class="flex items-baseline gap-2 text-[11px] text-[var(--plc-on-subtle)]">
                          <span
                            class={cx(
                              "plc-data-sm",
                              f.severity === "error" ? "font-semibold text-[var(--plc-on-surface)]" : "text-[var(--plc-on-muted)]"
                            )}
                          >
                            {f.rule}
                          </span>
                          <span class="truncate">{toolName(res().tools, f.tool)}</span>
                          <span class="plc-data-sm ml-auto shrink-0">L{f.line}</span>
                        </div>
                        <div class="whitespace-pre-line [overflow-wrap:anywhere] text-[12px] leading-snug text-[var(--plc-on-surface)]">{f.message}</div>
                      </button>
                    </li>
                  )}
                </For>
              </ol>
            </Show>
          </>
        )}
      </Show>
    </section>
  );
}
