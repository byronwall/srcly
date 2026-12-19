// The code column: one block per function the flow reads, in call order. A block shows the
// signature and each line that makes a call (an excerpt) or the whole function; each call line
// ends in a link to the callee's block.
import { For, Match, Show, Switch, createMemo } from "solid-js";
import type { FlowRow } from "../../symbols/contract";
import { base, dirOf, excerpt, label, type Call } from "./model";
import { escapeHtml } from "./source";

export type FileState = { status: "loading" } | { status: "ready"; text: string[]; html?: string[] } | { status: "error"; error: string };

const nf = new Intl.NumberFormat("en-US");
const INDENT = 12;
const MAX_INDENT = 4;

/** How many lines the signature takes: up to the line that opens the body, at most 6. */
function sigLines(text: string[] | undefined, line: number, end: number): number {
  if (!text) return 1;
  for (let n = line; n <= Math.min(end, line + 5); n++) {
    const t = text[n - 1] ?? "";
    if (/[{]\s*$|=>\s*[({]?\s*$|:\s*$/.test(t)) return n - line + 1;
  }
  return 1;
}

export function CodeBlock(props: {
  row: FlowRow;
  i: number;
  calls: Call[];
  file: FileState | undefined;
  /** Show every line (the global "Full" or this block's own toggle). */
  full: boolean;
  /** A shared function folded to one line while shared code is hidden. */
  folded: boolean;
  picked: boolean;
  /** Another file is picked: this block steps back. */
  dim: boolean;
  /** A hovered merge holds this block's file. */
  lit: boolean;
  /** This block starts the flow: no "Read from here". */
  root: boolean;
  onToggle: () => void;
  onUnfold: () => void;
  onCall: (i: number) => void;
  /** Re-root the reader at a function (this one, or a call not followed). */
  onRead: (id: string) => void;
}) {
  const r = () => props.row;
  const len = () => r().endLine - r().line + 1;
  const text = () => (props.file?.status === "ready" ? props.file.text : undefined);
  const html = () => (props.file?.status === "ready" ? props.file.html : undefined);
  const callLines = createMemo(() => {
    const at = new Map<number, Call[]>();
    for (const c of props.calls) for (const n of c.lines) at.set(n, [...(at.get(n) ?? []), c]);
    return at;
  });
  const cut = createMemo(() => excerpt(r().line, r().endLine, [...callLines().keys()], sigLines(text(), r().declLine, r().endLine), 8, r().declLine));
  const ranges = () => (props.full ? ([[r().line, r().endLine]] as [number, number][]) : cut());
  const partial = () => cut().reduce((n, [a, b]) => n + b - a + 1, 0) < len();
  const indent = () => `${Math.min(MAX_INDENT, r().depth) * INDENT}px`;
  const read = () => (
    <Show when={!props.root}>
      <button type="button" class="flow-code-read" onClick={() => props.onRead(r().id)} data-code-read={r().id}>
        Read from here
      </button>
    </Show>
  );
  return (
    <section
      class="flow-code-block"
      classList={{ "flow-code-picked": props.picked, "flow-dim": props.dim, "flow-code-lit": props.lit }}
      style={{ "margin-left": indent() }}
      data-code-block={r().id}
      data-code-index={String(props.i)}
      data-marked={props.picked ? "true" : undefined}
      data-folded={props.folded ? "true" : undefined}
      data-dim={props.dim ? "true" : undefined}
    >
      <div class="flow-code-head">
        <Show
          when={!props.folded}
          fallback={
            <button type="button" class="flow-code-fold" onClick={props.onUnfold} data-code-unfold="">
              <span class="font-medium text-[var(--plc-on-muted)]">{label(r())}</span>
              <span class="font-mono text-[11px] tabular-nums text-[var(--plc-on-subtle)]">:{r().declLine} · {nf.format(len())}L · shared, click to read it here</span>
            </button>
          }
        >
          <span class="flow-code-name">{label(r())}</span>
          <span class="font-mono text-[11px] tabular-nums text-[var(--plc-on-subtle)]">
            :{r().declLine} · {nf.format(len())}L
          </span>
        </Show>
        {read()}
      </div>
      <Show when={!props.folded}>
        <div class="flow-code-body">
          <Switch>
            <Match when={props.file?.status === "error" && props.file}>
              {(f) => (
                <div class="px-3 py-1.5 text-[12px] text-[var(--plc-error)]" data-code-error="">
                  Could not read {r().file}: {(f() as { error: string }).error}
                </div>
              )}
            </Match>
            <Match when={true}>
              <div class="flow-code-lines">
                <For each={ranges()}>
                  {([a, b], k) => (
                    <>
                      <For each={Array.from({ length: b - a + 1 }, (_, j) => a + j)}>
                        {(n) => {
                          const calls = () => callLines().get(n);
                          return (
                            <div class="flow-code-line" classList={{ "flow-code-call": !!calls() }} data-code-line={String(n)}>
                              <span class="flow-code-num">{n}</span>
                              <span class="flow-code-text">
                                <Show when={text()} fallback={<span class="text-[var(--plc-on-disabled)]">{n === a && k() === 0 ? "Reading file…" : ""}</span>}>
                                  <span innerHTML={html()?.[n - 1] ?? escapeHtml(text()![n - 1] ?? "")} />
                                </Show>
                              </span>
                              <Show when={calls()}>
                                <span class="flow-code-callees">
                                  <For each={calls()}>
                                    {(c) => (
                                      <Show
                                        when={c.row.state !== "cut"}
                                        fallback={
                                          <button type="button" class="flow-code-callee flow-code-cut" onClick={() => props.onRead(c.row.id)} data-code-cut={c.row.id}>
                                            ↳ {label(c.row)} <span class="text-[var(--plc-on-disabled)]">· not followed, read from here</span>
                                          </button>
                                        }
                                      >
                                        <button type="button" class="flow-code-callee flow-code-link" onClick={() => props.onCall(c.i)} data-code-call={c.row.id}>
                                          ↳ {label(c.row)}
                                        </button>
                                      </Show>
                                    )}
                                  </For>
                                </span>
                              </Show>
                            </div>
                          );
                        }}
                      </For>
                      <Show when={k() < ranges().length - 1 || b < r().endLine}>
                        <div class="flow-code-line flow-code-gap">
                          <span class="flow-code-num" />
                          <span>…</span>
                        </div>
                      </Show>
                    </>
                  )}
                </For>
              </div>
            </Match>
          </Switch>
        </div>
        <Show when={partial()}>
          <button type="button" class="rail-more ml-1" onClick={props.onToggle} data-code-toggle="">
            {props.full ? "Show the excerpt" : `Show all ${nf.format(len())} lines`}
          </button>
        </Show>
      </Show>
    </section>
  );
}

/**
 * Where the reading crosses into another file: the file's name, its folder, and what it is to this
 * group (travels with other files, or shared). A run of blocks in one file sits under one marker.
 */
export function HopMarker(props: { file: string; note: string; tone: "together" | "shared" | "other"; picked: boolean; dim: boolean; indent: number; onPick: () => void }) {
  return (
    <button
      type="button"
      class="flow-hop"
      classList={{ "flow-hop-picked": props.picked, "flow-dim": props.dim }}
      style={{ "margin-left": `${Math.min(MAX_INDENT, props.indent) * INDENT}px` }}
      aria-pressed={props.picked}
      onClick={() => props.onPick()}
      data-code-hop={props.file}
    >
      <span class="shrink-0 text-[var(--plc-on-subtle)]">→</span>
      <span class="shrink-0 font-mono text-[12px] font-semibold text-[var(--plc-on-surface)]">{base(props.file)}</span>
      <span class="min-w-0 truncate font-mono text-[11px] text-[var(--plc-on-subtle)]">{dirOf(props.file)}/</span>
      <span class="ml-auto min-w-0 shrink truncate text-right text-[11.5px]" style={{ color: props.tone === "together" ? "var(--plc-chart-6)" : "var(--plc-on-subtle)" }}>
        {props.note}
      </span>
    </button>
  );
}
