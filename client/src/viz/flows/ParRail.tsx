// "Get to par": what merging files that always travel together would save this flow, and a prompt
// an agent can run in the target repo to do it. No button here edits code.
import { For, Show, createSignal, onCleanup } from "solid-js";
import { Check, ClipboardCopy, GitMerge } from "lucide-solid";
import { RailPanel, RailSection } from "../../components/rail/Rail";
import type { FlowItem, FlowMap } from "../../symbols/contract";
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

export function ParRail(props: {
  map: FlowMap;
  root: string;
  flow: FlowItem;
  read: number;
  shared: number;
  par: number;
  merges: Merge[];
  lines: (file: string) => number | undefined;
  over?: boolean;
  close?: { label: string; onClick: () => void };
  onHoverFile?: (file: string | null) => void;
}) {
  const [copied, setCopied] = createSignal(false);
  let timer: number | undefined;
  onCleanup(() => clearTimeout(timer));
  const copy = async () => {
    await navigator.clipboard.writeText(mergePrompt(props.map, props.root, props.merges, props.lines));
    setCopied(true);
    clearTimeout(timer);
    timer = window.setTimeout(() => setCopied(false), 1600);
  };
  return (
    <RailPanel over={props.over} close={props.close} data-flow-par="">
      <div>
        <div class="rail-kicker">Get to par {props.par}</div>
        <p class="rail-lede mt-1" data-flow-par-lede="">
          This flow reads {plural(props.read, "file")} of its own, plus {plural(props.shared, "shared file")} that {props.map.sharedAt} or more flows read.{" "}
          <Show when={props.merges.length} fallback={<>None of its files always travel together, so par is {props.par}.</>}>
            Merging files that always travel together gets it to {props.par}.
          </Show>
        </p>
      </div>
      <Show when={props.merges.length}>
        <RailSection title="Merge files" count={props.merges.length} data-flow-merges="">
          <div class="flex flex-col gap-2.5">
            <For each={props.merges}>
              {(m) => (
                <div class="text-[12px] leading-[1.45]" data-flow-merge="">
                  <div class="flex items-baseline gap-2">
                    <GitMerge size={12} class="shrink-0 translate-y-[1px] text-[var(--plc-chart-6)]" aria-hidden="true" />
                    <span class="min-w-0 flex-1 truncate font-mono text-[11.5px]" title={m.files.join("\n")}>
                      {m.files.map(base).join(" + ")}
                    </span>
                    <span class="shrink-0 font-mono text-[11.5px] tabular-nums text-[var(--plc-success)]">−{m.save}</span>
                  </div>
                  <div class="pl-5 text-[var(--plc-on-subtle)]">
                    together in all {nf.format(m.flows)} flows that read them; saves {nf.format(m.save * m.flows)} reads across the group
                  </div>
                </div>
              )}
            </For>
          </div>
        </RailSection>
        <div class="rail-actions">
          <button type="button" class="rail-action min-w-[118px] justify-center" onClick={() => void copy()} data-flow-copy-prompt="" data-copied={copied() ? "true" : undefined}>
            <Show when={copied()} fallback={<><ClipboardCopy size={13} /> Copy prompt</>}>
              <Check size={13} /> Copied
            </Show>
          </button>
        </div>
        <p class="m-0 text-[11.5px] leading-[1.45] text-[var(--plc-on-subtle)]">The prompt names each file, the one to merge into when line counts tell, and the flows it shortens. Run it in the repo with an agent.</p>
      </Show>
    </RailPanel>
  );
}
