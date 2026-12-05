// "Get to par": what merging files that always travel together would save this flow, and a prompt
// an agent can run in the target repo to do it. No button here edits code.
import { For, Show, createSignal, onCleanup } from "solid-js";
import { Check, ClipboardCopy, X } from "lucide-solid";
import { RailPanel } from "../../components/rail/Rail";
import type { FlowMap } from "../../symbols/contract";
import { base, type Merge } from "./model";

const nf = new Intl.NumberFormat("en-US");
const plural = (n: number, word: string) => `${nf.format(n)} ${word}${n === 1 ? "" : "s"}`;

/** The flows that read every file of a merge: the ones it shortens. */
const shortens = (map: FlowMap, m: Merge) => map.flows.filter((f) => m.files.every((x) => f.files.some(([y]) => y === x)));

/** A prompt an agent can run in the target repo. `lines` gives a file's line count when it is known. */
export function mergePrompt(map: FlowMap, root: string, merges: Merge[], lines: (file: string) => number | undefined): string {
  const abs = (f: string) => `${root.replace(/\/+$/, "")}/${f}`;
  const parts = merges.map((m, k) => {
    const counts = m.files.map(lines);
    const known = counts.every((n) => n !== undefined);
    const biggest = known ? m.files[counts.indexOf(Math.max(...(counts as number[])))] : undefined;
    const into = biggest
      ? `Merge them into ${abs(biggest)}, the largest (${counts.map((n, i) => `${base(m.files[i])} ${n} lines`).join(", ")}).`
      : "Pick the file to merge into: the one the others mostly serve, else the largest.";
    const flows = shortens(map, m).map((f) => f.name);
    return [`${k + 1}. These ${m.files.length} files are always read together (by all ${m.flows} flows that read any of them):`, ...m.files.map((f) => `   - ${abs(f)}`), `   ${into}`, `   This shortens ${plural(flows.length, "flow")}: ${flows.join(", ")}.`].join("\n");
  });
  return [
    `In the repository at ${root}, merge each group of files below into one file. srcly found that the same entry flows (the "${map.group}" group) always read these files together, so a reader has to open several files to follow one call path.`,
    "",
    ...parts,
    "",
    "For each group:",
    "- Move the code of the other files into the chosen file and delete the emptied files.",
    "- Update every import of the moved names across the repository, and keep any public re-exports working.",
    "- Do not change behaviour: move code only, no renames or rewrites.",
    "- Run the repository's type check (and its tests, if they are quick) and fix what the move broke.",
    "When done, list each group with the file it merged into and the flows it shortens.",
  ].join("\n");
}

/**
 * The par panel. Each merge is a switch: ticked, the staircase draws its files as one column and the
 * header counts the files left. Beside the reader on a wide view, else a popover under the header.
 */
export function ParRail(props: {
  map: FlowMap;
  root: string;
  par: number;
  merges: Merge[];
  chosen: ReadonlySet<number>;
  lines: (file: string) => number | undefined;
  /** "pop": a popover the reader places; else a rail beside the code. */
  pop?: boolean;
  close?: () => void;
  onToggle: (k: number) => void;
  onAll: () => void;
  onClear: () => void;
  onHover: (k: number | null) => void;
}) {
  const [copied, setCopied] = createSignal(false);
  let timer: number | undefined;
  onCleanup(() => clearTimeout(timer));
  const picked = () => (props.chosen.size ? props.merges.filter((_, k) => props.chosen.has(k)) : props.merges);
  const copy = async () => {
    await navigator.clipboard.writeText(mergePrompt(props.map, props.root, picked(), props.lines));
    setCopied(true);
    clearTimeout(timer);
    timer = window.setTimeout(() => setCopied(false), 1600);
  };
  const body = () => (
    <>
      <div class="flex items-baseline justify-between gap-2 pr-6">
        <div class="rail-h !m-0">
          Get to par <span class="rail-h-count tabular-nums">{props.par}</span>
        </div>
        <Show when={props.merges.length > 1}>
          <span class="flex shrink-0 gap-1">
            <button type="button" class="flow-par-op" disabled={props.chosen.size === props.merges.length} onClick={() => props.onAll()} data-flow-merge-all="">
              Preview all
            </button>
            <button type="button" class="flow-par-op" disabled={!props.chosen.size} onClick={() => props.onClear()} data-flow-merge-clear="">
              Clear
            </button>
          </span>
        </Show>
      </div>
      <Show
        when={props.merges.length}
        fallback={<p class="m-0 text-[12px] text-[var(--plc-on-subtle)]">None of its files always travel together, so it is at par.</p>}
      >
        <p class="m-0 text-[12px] leading-[1.45] text-[var(--plc-on-subtle)]">Files that every flow reading one of them reads together. Tick a merge to preview it in the staircase.</p>
        <div class="-mx-2 flex flex-col" data-flow-merges="">
          <For each={props.merges}>
            {(m, k) => (
              <button
                type="button"
                role="checkbox"
                aria-checked={props.chosen.has(k())}
                class="flow-merge"
                onClick={() => props.onToggle(k())}
                onPointerEnter={() => props.onHover(k())}
                onPointerLeave={() => props.onHover(null)}
                onFocus={() => props.onHover(k())}
                onBlur={() => props.onHover(null)}
                data-flow-merge={String(k())}
                data-flow-merge-toggle={String(k())}
              >
                <span class="flow-check" aria-hidden="true">
                  <Show when={props.chosen.has(k())}>
                    <Check size={11} stroke-width={3} />
                  </Show>
                </span>
                <span class="min-w-0">
                  <span class="block truncate font-mono text-[11.5px]">{m.files.map(base).join(" + ")}</span>
                  <span class="block truncate text-[11.5px] text-[var(--plc-on-subtle)]">
                    in all {nf.format(m.flows)} flows · {nf.format(m.save * m.flows)} fewer reads in the group
                  </span>
                </span>
                <span class="font-mono text-[11.5px] tabular-nums text-[var(--plc-success)]">−{m.save}</span>
              </button>
            )}
          </For>
        </div>
        <div class="flex items-center gap-2">
          <button type="button" class="rail-action min-w-[176px] justify-center" onClick={() => void copy()} data-flow-copy-prompt="" data-copied={copied() ? "true" : undefined}>
            <Show when={copied()} fallback={<><ClipboardCopy size={13} /> Copy prompt · {props.chosen.size ? plural(props.chosen.size, "merge") : `all ${props.merges.length}`}</>}>
              <Check size={13} /> Copied
            </Show>
          </button>
          <span class="min-w-0 text-[11px] leading-[1.35] text-[var(--plc-on-subtle)]">for an agent to run in the repo</span>
        </div>
      </Show>
    </>
  );
  return (
    <Show
      when={props.pop}
      fallback={
        <RailPanel data-flow-par="">
          {body()}
        </RailPanel>
      }
    >
      <div class="flow-par-pop" role="dialog" aria-label="Get to par" data-flow-par="" data-flow-par-pop="">
        <button type="button" class="rail-close" aria-label="Close Get to par" onClick={() => props.close?.()} data-rail-clear="">
          <X size={14} />
        </button>
        {body()}
      </div>
    </Show>
  );
}
