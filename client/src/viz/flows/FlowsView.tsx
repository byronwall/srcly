// The Flows view: every flow of an entry group against every file it reads, as one grid.
// A row is an entry function; a square is a file its static call tree reaches, darker when
// reached sooner. A full column is shared code; a lone square is a file one flow needs.
// Selection (`fsel`) and group (`fgroup`) live in the URL, like Capabilities' `cap`.
import { For, Match, Show, Switch, createEffect, createMemo, createResource, createSignal, on } from "solid-js";
import { Code2, GitFork } from "lucide-solid";
import { Button } from "../../components/ui/Button";
import { RailPanel, RailSection, Signals } from "../../components/rail/Rail";
import { SymbolApiError, fetchFlows } from "../../symbols/api";
import type { FlowItem } from "../../symbols/contract";
import { go } from "../../navigation/store";
import { refsPatch } from "../../navigation/nodeActions";
import { PAGE, base, facts, layout, stem } from "./model";

const CELL = 15;
const ROW = 17;
const nf = new Intl.NumberFormat("en-US");

function readParam(name: string): string | null {
  return new URLSearchParams(window.location.search).get(name);
}

/** A view setting, not a place: replace the URL entry. */
function writeParam(name: string, value: string | null) {
  const params = new URLSearchParams(window.location.search);
  if (value) params.set(name, value);
  else params.delete(name);
  window.history.replaceState(window.history.state, "", `${window.location.pathname}?${params}${window.location.hash}`);
}

export default function FlowsView(props: { rootPath: string; onOpenAt: (at: string, line?: number) => void }) {
  const [group, setGroupSignal] = createSignal<string | null>(readParam("fgroup"));
  const [selected, setSelectedSignal] = createSignal<string | null>(readParam("fsel"));
  const [shown, setShown] = createSignal(PAGE);
  // Another repo's group and selection mean nothing here.
  createEffect(
    on(
      () => props.rootPath,
      () => {
        setGroup(null);
        setShown(PAGE);
      },
      { defer: true },
    ),
  );
  const [map] = createResource(
    () => ({ path: props.rootPath, group: group() ?? undefined }),
    async (req) => {
      try {
        return await fetchFlows(req);
      } catch (error) {
        // A saved link can name a group this repo no longer has: open the default one instead.
        if (!(error instanceof SymbolApiError && error.status === 404 && req.group)) throw error;
        setGroup(null);
        return fetchFlows({ path: req.path });
      }
    },
  );
  const data = () => (map.state === "ready" || map.state === "refreshing" ? map.latest : undefined);
  const l = createMemo(() => {
    const m = data();
    return m ? layout(m, shown()) : undefined;
  });
  const setGroup = (name: string | null) => {
    setGroupSignal(name);
    writeParam("fgroup", name);
    setSelected(null);
    setShown(PAGE);
  };
  const setSelected = (id: string | null) => {
    setSelectedSignal(id);
    writeParam("fsel", id);
  };
  // A saved selection past the first page opens the grid far enough to show its row.
  createEffect(() => {
    const m = data();
    const id = selected();
    if (!m || !id) return;
    const at = m.flows.findIndex((f) => f.id === id);
    if (at < 0) setSelected(null);
    else if (at >= shown()) setShown(Math.ceil((at + 1) / PAGE) * PAGE);
  });
  // The rail always has a flow: the chosen one, else the largest.
  const current = createMemo<FlowItem | undefined>(() => {
    const m = data();
    if (!m) return undefined;
    return m.flows.find((f) => f.id === selected()) ?? m.flows[0];
  });
  const maxFiles = () => data()?.flows[0]?.files.length ?? 1;
  const repoName = () => base(props.rootPath.replace(/\/+$/, ""));

  return (
    <div class="flex h-full min-h-0" data-flows-view="" data-flows-state={map.loading ? "loading" : map.error ? "error" : "ready"}>
      <div class="min-w-0 flex-1 overflow-auto px-5 py-3" style={{ "scrollbar-gutter": "stable" }}>
        <Switch>
          <Match when={map.error}>
            <div class="py-6 text-[13px] text-[var(--plc-on-muted)]" data-flows-error="">
              Flows could not be read: {String((map.error as Error)?.message ?? map.error)}
            </div>
          </Match>
          <Match when={!data()}>
            <div class="py-6 text-[13px] text-[var(--plc-on-subtle)]">Reading every entry's call tree…</div>
          </Match>
          <Match when={data()}>
            {(m) => (
              <>
                <div class="flex items-baseline justify-between gap-4">
                  <div class="min-w-0">
                    <div class="text-[15px] font-semibold">
                      Flows × files <span class="font-normal text-[var(--plc-on-subtle)]">{repoName()}</span>
                    </div>
                    <div class="text-[12px] tabular-nums text-[var(--plc-on-muted)]" data-flows-summary="">
                      {nf.format(m().flows.length)} flows read {nf.format(l()!.readers.size)} files, {nf.format(l()!.total)} file reads in all. A full column is shared code; a lone square is a file only one flow needs.
                    </div>
                  </div>
                  <div role="radiogroup" aria-label="Entry group" class="flex shrink-0 rounded-md border border-[var(--plc-border)] bg-[var(--plc-surface-muted)] p-0.5">
                    <For each={m().groups}>
                      {(g) => (
                        <Button
                          variant="tab"
                          size="sm"
                          role="radio"
                          aria-checked={g.name === m().group}
                          active={g.name === m().group}
                          data-flow-group={g.name}
                          onClick={() => setGroup(g.name)}
                        >
                          {g.name} <span class="font-normal tabular-nums text-[var(--plc-on-subtle)]">{nf.format(g.flows)}</span>
                        </Button>
                      )}
                    </For>
                  </div>
                </div>

                <Show
                  when={m().flows.length}
                  fallback={
                    <div class="py-6 text-[13px] text-[var(--plc-on-muted)]">
                      No entry in this group calls into another file. Name entry groups in <span class="font-mono text-[12px]">srcly.toml</span> under <span class="font-mono text-[12px]">[flows]</span>.
                    </div>
                  }
                >
                  <Grid
                    l={l()!}
                    sharedAt={m().sharedAt}
                    maxFiles={maxFiles()}
                    current={current()?.id}
                    onSelect={setSelected}
                  />
                  <Show when={shown() < m().flows.length}>
                    <button type="button" class="rail-more mt-1" data-flows-more="" onClick={() => setShown((n) => n + PAGE)}>
                      Show {Math.min(PAGE, m().flows.length - shown())} more of {nf.format(m().flows.length - shown())}
                    </button>
                  </Show>
                  <div class="mt-2 max-w-[860px] text-[11.5px] tabular-nums text-[var(--plc-on-subtle)]">
                    Darker squares are reached sooner. Purple files always travel together; gray ones are shared by {m().sharedAt} or more flows.{" "}
                    {nf.format(l()!.hidden)} files that only one of these rows reads are left out. Calls are followed {m().depth} deep, statically: calls through a registry or a handler map are not.
                  </div>
                </Show>
              </>
            )}
          </Match>
        </Switch>
      </div>

      <Show when={data() && current()}>
        <FlowRail
          flow={current()!}
          map={data()!}
          group={data()!.group}
          rootPath={props.rootPath}
          onOpenAt={props.onOpenAt}
          clear={selected() ? () => setSelected(null) : undefined}
        />
      </Show>
    </div>
  );
}

function Grid(props: { l: NonNullable<ReturnType<typeof layout>>; sharedAt: number; maxFiles: number; current?: string; onSelect: (id: string) => void }) {
  const [hoverCol, setHoverCol] = createSignal<string | null>(null);
  const shared = (f: string) => (props.l.readers.get(f) ?? 0) >= props.sharedAt;
  const tone = (f: string) => (shared(f) ? "var(--plc-on-disabled)" : props.l.groupOf.has(f) ? "var(--plc-chart-6)" : "var(--plc-chart-1)");
  return (
    <div
      class="mt-3 grid w-max"
      style={{ "grid-template-columns": `210px 74px${props.l.cols.length ? ` repeat(${props.l.cols.length}, ${CELL}px)` : ""}` }}
      data-flows-grid=""
      onMouseLeave={() => setHoverCol(null)}
    >
      <div />
      <div />
      <For each={props.l.bands}>
        {(b) => (
          <div class="truncate border-l border-[var(--plc-border)] px-1 text-[10px] text-[var(--plc-on-subtle)]" style={{ "grid-column": `span ${b.span}` }} title={b.label}>
            {b.span >= 3 ? b.label : ""}
          </div>
        )}
      </For>
      <div class="self-end pb-1 text-[10.5px] font-semibold uppercase tracking-[0.06em] text-[var(--plc-on-muted)]">Flow</div>
      <div class="self-end pb-1 pr-2 text-right text-[10.5px] font-semibold uppercase tracking-[0.06em] text-[var(--plc-on-muted)]">Files</div>
      <For each={props.l.cols}>
        {(c) => (
          <div class="relative h-[118px]" classList={{ "bg-[var(--plc-surface-hover)]": hoverCol() === c }} onMouseEnter={() => setHoverCol(c)} data-flow-col={c}>
            <div
              class="absolute bottom-1 left-1/2 w-[114px] origin-bottom-left truncate whitespace-nowrap font-mono text-[10px] leading-[12px]"
              style={{ transform: "translateX(6px) rotate(-90deg)", color: shared(c) ? "var(--plc-on-disabled)" : props.l.groupOf.has(c) ? "var(--plc-chart-6)" : "var(--plc-on-muted)" }}
              classList={{ "font-semibold": hoverCol() === c }}
              title={`${c} · ${props.l.readers.get(c)} flows`}
            >
              {stem(c)}
            </div>
          </div>
        )}
      </For>
      <For each={props.l.rows}>
        {(f) => {
          const d = () => props.l.depth.get(f.id)!;
          const on = () => f.id === props.current;
          return (
            <>
              <button
                type="button"
                class="truncate pr-2 text-left text-[12px]"
                style={{ "line-height": `${ROW}px` }}
                classList={{ "bg-[var(--plc-surface-selected)] font-semibold": on(), "hover:bg-[var(--plc-surface-hover)]": !on() }}
                title={`${f.id}`}
                data-flow-row={f.id}
                aria-pressed={on()}
                onClick={() => props.onSelect(f.id)}
              >
                {f.name}
              </button>
              <div class="flex items-center justify-end gap-1.5 pr-2 font-mono text-[10.5px] tabular-nums text-[var(--plc-on-muted)]" classList={{ "bg-[var(--plc-surface-selected)]": on() }}>
                <span class="relative inline-block h-[5px] w-[30px] shrink-0 rounded-full bg-[var(--plc-surface-muted)]">
                  <span class="absolute inset-y-0 left-0 rounded-full bg-[var(--plc-chart-1)]" style={{ width: `${Math.min(1, f.files.length / props.maxFiles) * 100}%` }} />
                </span>
                <span class="w-5 text-right">{f.files.length}</span>
              </div>
              <For each={props.l.cols}>
                {(c) => {
                  const dep = () => d().get(c);
                  return (
                    <div
                      class="relative border-l border-[var(--plc-divider)]"
                      style={{ height: `${ROW}px` }}
                      classList={{ "bg-[var(--plc-surface-selected)]": on(), "bg-[var(--plc-surface-hover)]": !on() && hoverCol() === c }}
                      onMouseEnter={() => setHoverCol(c)}
                    >
                      <Show when={dep() !== undefined}>
                        <span
                          class="absolute left-1/2 top-1/2 h-[9px] w-[9px] -translate-x-1/2 -translate-y-1/2 rounded-[2px]"
                          style={{ background: tone(c), opacity: String(Math.max(0.3, 1 - dep()! * 0.17)) }}
                        />
                      </Show>
                    </div>
                  );
                }}
              </For>
            </>
          );
        }}
      </For>
    </div>
  );
}

function FlowRail(props: {
  flow: FlowItem;
  map: NonNullable<Parameters<typeof facts>[0]>;
  group: string;
  rootPath: string;
  onOpenAt: (at: string, line?: number) => void;
  clear?: () => void;
}) {
  const l = createMemo(() => layout(props.map, 0));
  const fx = createMemo(() => facts(props.map, l(), props.flow));
  return (
    <RailPanel close={props.clear ? { label: "Clear the selection", onClick: props.clear } : undefined} data-flows-rail="">
      <div>
        <div class="rail-kicker">Flow · {props.group}</div>
        <div class="rail-title font-mono !text-[15px]" data-flows-rail-title="">{props.flow.name}</div>
        <p class="rail-path">
          {props.flow.file}:{props.flow.line}
        </p>
      </div>
      <div class="rail-actions">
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
            { label: "Shared", value: <span class="tabular-nums">{fx().shared.length} files read by {props.map.sharedAt}+ flows</span> },
            { label: "Only this", value: <span class="tabular-nums">{fx().only.length} files no other flow reads</span> },
            { label: "Deepest", value: <span class="tabular-nums">{fx().deepest} hops below the entry</span> },
            ...(props.flow.cut ? [{ label: "Not followed", value: <span class="tabular-nums">{nf.format(props.flow.cut)} calls past {props.map.depth} hops</span> }] : []),
          ]}
        />
      </RailSection>
      <FileList flow={props.flow} readers={l().readers} sharedAt={props.map.sharedAt} onOpenAt={props.onOpenAt} />
      <RailSection title="Groups it crosses" count={fx().crossed.length}>
        <Show when={fx().crossed.length} fallback={<div class="text-[12px] text-[var(--plc-on-subtle)]">None: no files here always travel together.</div>}>
          <div class="flex flex-col gap-1">
            <For each={fx().crossed}>
              {(g) => (
                <div class="text-[12px]">
                  <span class="font-mono text-[11.5px]">{g.files.map(base).join(" + ")}</span>{" "}
                  <span class="tabular-nums text-[var(--plc-on-subtle)]">together in {g.flows} flows</span>
                </div>
              )}
            </For>
          </div>
        </Show>
      </RailSection>
    </RailPanel>
  );
}

/** Every file the flow reads, nearest first, each one a click from its code. Eight, then the rest on request. */
function FileList(props: { flow: FlowItem; readers: Map<string, number>; sharedAt: number; onOpenAt: (at: string, line?: number) => void }) {
  const [all, setAll] = createSignal(false);
  createEffect(on(() => props.flow.id, () => setAll(false), { defer: true }));
  const files = () => [...props.flow.files].sort((a, b) => a[1] - b[1] || a[0].localeCompare(b[0]));
  const shown = () => (all() ? files() : files().slice(0, 8));
  return (
    <RailSection title="Files" count={props.flow.files.length} data-flows-rail-list="">
      <div class="flex flex-col">
        <For each={shown()}>
          {([file, hops]) => {
            const n = () => props.readers.get(file) ?? 0;
            return (
              <button type="button" class="rail-row !py-[3px] text-left" onClick={() => props.onOpenAt(file)} title={file} data-flows-rail-file={file}>
                <span class="min-w-0 truncate font-mono text-[11.5px]">{file}</span>
                <span class="shrink-0 font-mono text-[11px] tabular-nums text-[var(--plc-on-subtle)]">
                  {hops === 0 ? "entry" : `${hops} hop${hops === 1 ? "" : "s"}`} · {n() >= props.sharedAt ? `shared, ${n()}` : n() === 1 ? "only here" : `${n()} flows`}
                </span>
              </button>
            );
          }}
        </For>
        <Show when={files().length > 8 && !all()}>
          <button type="button" class="rail-more" onClick={() => setAll(true)}>
            Show {files().length - 8} more
          </button>
        </Show>
      </div>
    </RailSection>
  );
}
