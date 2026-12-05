// The code column: one block per function the flow reads, in call order. A block shows the
// signature and each line that makes a call (an excerpt) or the whole function; each call line
// ends in a link to the callee's block.
import { For, Match, Show, Switch, createMemo } from "solid-js";
import type { FlowRow } from "../../symbols/contract";
import { base, excerpt, label, type Call } from "./model";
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
  note: string;
  noteTitle?: string;
  picked: boolean;
  onToggle: () => void;
  onUnfold: () => void;
  onCall: (i: number) => void;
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
  const ranges = createMemo(() => (props.full ? ([[r().line, r().endLine]] as [number, number][]) : excerpt(r().line, r().endLine, [...callLines().keys()], sigLines(text(), r().line, r().endLine))));
  const partial = () => excerpt(r().line, r().endLine, [...callLines().keys()], sigLines(text(), r().line, r().endLine)).reduce((n, [a, b]) => n + b - a + 1, 0) < len();
  const indent = () => `${Math.min(MAX_INDENT, r().depth) * INDENT}px`;
  const head = () => (
    <div class="flex min-w-0 items-baseline gap-2 text-[12px]">
      <span class="shrink-0 text-[13px] font-semibold text-[var(--plc-on-surface)]">{label(r())}</span>
      <span class="shrink-0 font-mono text-[11px] text-[var(--plc-on-subtle)]" title={`${r().file}:${r().line}`}>
        {base(r().file)}:{r().line}
      </span>
      <span class="shrink-0 font-mono text-[11px] tabular-nums text-[var(--plc-on-subtle)]">{nf.format(len())}L</span>
      <span class="ml-auto min-w-0 shrink truncate text-right text-[11.5px] text-[var(--plc-on-subtle)]" title={props.noteTitle}>
        {props.note}
      </span>
    </div>
  );
  return (
    <section
      class="flow-code-block"
      classList={{ "flow-code-picked": props.picked }}
      style={{ "margin-left": indent() }}
      data-code-block={r().id}
      data-code-index={String(props.i)}
      data-marked={props.picked ? "true" : undefined}
      data-folded={props.folded ? "true" : undefined}
    >
      <Show
        when={!props.folded}
        fallback={
          <button type="button" class="flow-code-fold w-full text-left" title="Shared code: click to read it here" onClick={props.onUnfold} data-code-unfold="">
            {head()}
          </button>
        }
      >
        <div class="px-1 pb-1">{head()}</div>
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
                              <For each={calls()}>
                                {(c) => (
                                  <Show
                                    when={c.row.state !== "cut"}
                                    fallback={<span class="flow-code-callee text-[var(--plc-on-disabled)]">↳ {label(c.row)} · not followed</span>}
                                  >
                                    <button type="button" class="flow-code-callee flow-code-link" title={`${c.row.file}:${c.row.line}`} data-code-call={c.row.id} onClick={() => props.onCall(c.i)}>
                                      ↳ {label(c.row)}
                                    </button>
                                  </Show>
                                )}
                              </For>
                            </span>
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
