// The Flows rail: one flow (what it reads) or one file (which flows read it). Each list in it
// drills one step: a file in a flow's list picks the file, a flow in a file's list picks the flow.
import { For, Show, createEffect, createMemo, createSignal, on } from "solid-js";
import { BookOpen, Code2, GitFork } from "lucide-solid";
import { RailPanel, RailSection, Signals } from "../../components/rail/Rail";
import FileList from "../../components/rail/FileList";
import type { FlowItem, FlowMap } from "../../symbols/contract";
import { go } from "../../navigation/store";
import { refsPatch } from "../../navigation/nodeActions";
import { base, dirOf, facts, fileFacts, type Layout } from "./model";

const nf = new Intl.NumberFormat("en-US");
const hopText = (h: number) => (h === 0 ? "entry" : `${h} hop${h === 1 ? "" : "s"}`);
const LIST = 8;
const plural = (n: number, word: string) => `${nf.format(n)} ${word}${n === 1 ? "" : "s"}`;

type Common = {
  map: FlowMap;
  l: Layout;
  over?: boolean;
  close?: { label: string; onClick: () => void };
  onOpenAt: (at: string, line?: number) => void;
  onHoverFile: (file: string | null) => void;
  onHoverFlow: (id: string | null) => void;
};

/** How many flows read a file, in words. */
function readersText(n: number, sharedAt: number) {
  return n >= sharedAt ? `shared · ${nf.format(n)}` : n === 1 ? "only here" : `${nf.format(n)} flows`;
}

export function FlowRail(props: Common & { flow: FlowItem; onFile: (file: string) => void; onRead: () => void }) {
  const fx = createMemo(() => facts(props.map, props.l, props.flow));
  const items = createMemo(() =>
    props.flow.files.map(([path, hops]) => ({
      path,
      start: hops === 0,
      // FileList marks the entry file "start"; the note keeps to hops and readers.
      note: hops === 0 ? readersText(props.l.readers.get(path) ?? 0, props.map.sharedAt) : `${hopText(hops)} · ${readersText(props.l.readers.get(path) ?? 0, props.map.sharedAt)}`,
    })),
  );
  return (
    <RailPanel over={props.over} close={props.close} data-flows-rail="" data-flows-rail-kind="flow">
      <div>
        <div class="rail-kicker">Flow · {props.map.group}</div>
        <div class="rail-title font-mono !text-[15px]" data-flows-rail-title="">{props.flow.name}</div>
        <p class="rail-path">
          {props.flow.file}:{props.flow.line}
        </p>
      </div>
      <div class="rail-actions">
        <button type="button" class="rail-action" title="Read the whole call tree in call order (Enter)" onClick={() => props.onRead()} data-flow-read="">
          <BookOpen size={13} /> Read this flow
        </button>
        <button type="button" class="rail-action" onClick={() => props.onOpenAt(props.flow.file, props.flow.line)}>
          <Code2 size={13} /> Open code
        </button>
        <button type="button" class="rail-action" onClick={() => go(refsPatch({ symbol: props.flow.id }))}>
          <GitFork size={13} /> Symbol graph
        </button>
      </div>
      <RailSection title="Reads">
        <Signals
          rows={[
            { label: "Files", value: <span class="tabular-nums" data-flows-rail-files="">{fx().files.length} · {nf.format(props.flow.functions)} functions</span> },
            { label: "Shared", value: <span class="tabular-nums">{plural(fx().shared.length, "file")} shared by {props.map.sharedAt}+ flows</span> },
            { label: "Only this", value: <span class="tabular-nums">{plural(fx().only.length, "file")} only this flow reads</span> },
            { label: "Deepest", value: <span class="tabular-nums">{fx().deepest} hops below the entry</span> },
            ...(props.flow.cut ? [{ label: "Not followed", value: <span class="tabular-nums">{nf.format(props.flow.cut)} calls past {props.map.depth} hops</span> }] : []),
          ]}
        />
      </RailSection>
      <RailSection title="Files" count={props.flow.files.length} data-flows-rail-list="">
        <FileList files={items()} limit={LIST} onOpen={(p) => props.onOpenAt(p)} onSelect={props.onFile} onHover={props.onHoverFile} />
      </RailSection>
      <Show when={fx().crossed.length}>
        <RailSection title="Read together" count={fx().crossed.length}>
          <Together groups={fx().crossed} onFile={props.onFile} onHoverFile={props.onHoverFile} />
        </RailSection>
      </Show>
    </RailPanel>
  );
}

export function FileRail(props: Common & { file: string; onFlow: (id: string) => void; onFile: (file: string) => void }) {
  const fx = createMemo(() => fileFacts(props.map, props.l, props.file));
  const [all, setAll] = createSignal(false);
  createEffect(on(() => props.file, () => setAll(false), { defer: true }));
  const shown = () => (all() ? fx().flows : fx().flows.slice(0, LIST));
  const pct = () => Math.round((fx().flows.length / Math.max(1, props.map.flows.length)) * 100);
  return (
    <RailPanel over={props.over} close={props.close} data-flows-rail="" data-flows-rail-kind="file">
      <div>
        <div class="rail-kicker">File · {props.map.group}</div>
        <div class="rail-title font-mono !text-[15px]" data-flows-rail-title="">{base(props.file)}</div>
        <p class="rail-path">{dirOf(props.file) || "(top)"}/</p>
      </div>
      <div class="rail-actions">
        <button type="button" class="rail-action" onClick={() => props.onOpenAt(props.file)}>
          <Code2 size={13} /> Open code
        </button>
      </div>
      <RailSection title="Read by">
        <Signals
          rows={[
            { label: "Flows", value: <span class="tabular-nums" data-flows-rail-readers="">{nf.format(fx().flows.length)} of {nf.format(props.map.flows.length)} · {pct()}%</span> },
            {
              label: "Kind",
              value: fx().shared ? `Shared code: ${props.map.sharedAt} or more flows read it` : fx().flows.length === 1 ? "Only one flow reads it" : `Not shared: under ${props.map.sharedAt} flows`,
            },
            ...(fx().flows.length ? [{ label: "Nearest", value: <span class="tabular-nums">{hopText(fx().flows[0].hops)} from {fx().flows[0].flow.name}</span> }] : []),
          ]}
        />
      </RailSection>
      <RailSection title="Flows that read it" count={fx().flows.length} data-flows-rail-flows="">
        <div class="flex flex-col">
          <For each={shown()}>
            {(r) => (
              <button
                type="button"
                class="rail-row !py-[3px]"
                data-flows-rail-flow={r.flow.id}
                onClick={() => props.onFlow(r.flow.id)}
                onPointerEnter={() => props.onHoverFlow(r.flow.id)}
                onPointerLeave={() => props.onHoverFlow(null)}
              >
                <span class="min-w-0 truncate text-[12.5px] text-[var(--plc-accent)]">{r.flow.name}</span>
                <span class="shrink-0 font-mono text-[11px] tabular-nums text-[var(--plc-on-subtle)]">
                  {hopText(r.hops)} · {r.flow.files.length} files
                </span>
              </button>
            )}
          </For>
          <Show when={fx().flows.length > LIST && !all()}>
            <button type="button" class="rail-more" onClick={() => setAll(true)}>
              Show {fx().flows.length - LIST} more
            </button>
          </Show>
        </div>
      </RailSection>
      <Show when={fx().together}>
        {(g) => (
          <RailSection title="Read together" count={1}>
            <Together groups={[g()]} current={props.file} onFile={props.onFile} onHoverFile={props.onHoverFile} />
          </RailSection>
        )}
      </Show>
    </RailPanel>
  );
}

/** Sets of files no flow reads apart. Each name picks its file. */
function Together(props: { groups: { files: string[]; flows: number }[]; current?: string; onFile: (file: string) => void; onHoverFile: (file: string | null) => void }) {
  return (
    <div class="flex flex-col gap-1.5">
      <For each={props.groups}>
        {(g) => (
          <div class="text-[12px] leading-[1.5]">
            <For each={g.files}>
              {(f, i) => (
                <>
                  {i() ? <span class="text-[var(--plc-on-subtle)]"> + </span> : null}
                  <button
                    type="button"
                    class="rail-link !text-[11.5px]"
                    classList={{ "font-semibold": f === props.current }}
                    onClick={() => props.onFile(f)}
                    onPointerEnter={() => props.onHoverFile(f)}
                    onPointerLeave={() => props.onHoverFile(null)}
                  >
                    {base(f)}
                  </button>
                </>
              )}
            </For>{" "}
            <span class="tabular-nums text-[var(--plc-on-subtle)]">in {g.flows} flows</span>
          </div>
        )}
      </For>
    </div>
  );
}
