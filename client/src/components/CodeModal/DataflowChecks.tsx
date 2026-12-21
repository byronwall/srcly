import { For, Show, createEffect, createSignal, on, onCleanup } from "solid-js";
import { cancelCheck, fetchCheck, startCheck, type CheckKind, type CheckSnapshot } from "../../services/scanJobs";
import { scanStore } from "../../state/scanStore";
import { offeredChecks, type Offer } from "./checksModel";

const COPY: Record<CheckKind, { title: string; scope: string }> = {
  facts: { title: "data-flow check", scope: "usually takes seconds" },
  render: { title: "render-path check", scope: "can take minutes on a large project" },
};

/**
 * Run the data-flow check behind this file's N/A rows (#877), or the `offers` a caller names (the Findings
 * view offers the render-path check, which saves the data-flow findings). The render-path check says what it
 * covers and asks first; either one shows progress, can be cancelled and retried, and on success the scan's
 * values are fetched again, so the open file updates in place, and `onDone` runs.
 */
export function DataflowChecks(props: { fileNode?: any; offers?: Offer[]; onDone?: () => void }) {
  const [snap, setSnap] = createSignal<CheckSnapshot>({ status: "idle" });
  const [asking, setAsking] = createSignal<CheckKind | null>(null);
  const [failure, setFailure] = createSignal("");
  const offers = () => props.offers ?? offeredChecks(props.fileNode?.metrics);
  const rootName = () => String(scanStore.data()?.name ?? "this folder");

  let timer: ReturnType<typeof setTimeout> | undefined;
  const poll = async (id: string) => {
    try {
      const next = await fetchCheck(id);
      setSnap(next);
      if (next.status === "running") timer = setTimeout(() => void poll(id), 1000);
      else if (next.status === "done") {
        await scanStore.reloadResult();
        props.onDone?.();
      }
    } catch (err) {
      setFailure(String(err instanceof Error ? err.message : err));
    }
  };
  onCleanup(() => clearTimeout(timer));
  // A check already running for this scan (the viewer was closed and opened again) is picked up.
  createEffect(
    on(scanStore.scanId, (id) => {
      clearTimeout(timer);
      setSnap({ status: "idle" });
      if (id) void poll(id);
    })
  );

  const run = async (kind: CheckKind) => {
    const id = scanStore.scanId();
    if (!id) return;
    setAsking(null);
    setFailure("");
    try {
      setSnap(await startCheck(id, kind));
      timer = setTimeout(() => void poll(id), 1000);
    } catch (err) {
      setFailure(String(err instanceof Error ? err.message : err));
    }
  };
  const stop = async () => {
    const id = scanStore.scanId();
    if (id) setSnap(await cancelCheck(id));
  };

  const running = () => snap().status === "running";
  const problem = () => failure() || (["failed", "stale", "cancelled"].includes(snap().status) ? snap().message || snap().status : "");
  const btn =
    "rounded border border-[var(--plc-border)] px-1.5 py-0.5 text-[11px] text-[var(--plc-accent)] transition-colors duration-150 hover:bg-[var(--plc-surface-hover)] disabled:opacity-50";

  return (
    <Show when={running() || problem() || offers().length}>
      <div class="mt-2 space-y-1 pl-1.5 text-[11px] text-[var(--plc-on-subtle)]" data-dataflow-checks>
        <Show when={running()}>
          <div class="flex items-center gap-2" role="status">
            <span>
              Running the {COPY[snap().kind ?? "facts"].title}… {Math.round(snap().elapsed_seconds ?? 0)} s
            </span>
            <button type="button" class={btn} onClick={() => void stop()}>
              Cancel
            </button>
          </div>
        </Show>
        <Show when={!running()}>
          <For each={offers()}>
            {(o) => (
              <div>
                <Show
                  when={asking() === o.kind}
                  fallback={
                    <button
                      type="button"
                      class={btn}
                      onClick={() => (o.kind === "render" ? setAsking("render") : void run(o.kind))}
                    >
                      {problem() ? "Retry" : o.refresh ? "Refresh" : "Run"} {COPY[o.kind].title}
                    </button>
                  }
                >
                  <p class="text-[var(--plc-on-muted)]">
                    This analyzes every TypeScript file under {rootName()} and {COPY[o.kind].scope}. It fills the
                    four render-path rows for all files.
                  </p>
                  <div class="mt-1 flex gap-1">
                    <button type="button" class={btn} onClick={() => void run(o.kind)}>
                      Run on {rootName()}
                    </button>
                    <button type="button" class={btn} onClick={() => setAsking(null)}>
                      Not now
                    </button>
                  </div>
                </Show>
              </div>
            )}
          </For>
        </Show>
        <Show when={problem()}>
          <p class="text-[var(--plc-warning)]" role="alert">
            {problem()}
          </p>
        </Show>
      </div>
    </Show>
  );
}
