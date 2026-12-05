// The Flows view: every flow of an entry group against every file it reads, as one grid.
// A row is an entry function; a square is a file its static call tree reaches, darker when
// reached sooner. A full column is shared code; a lone square is a file one flow needs.
// Group (`fgroup`), flow (`fsel`) and file (`ffile`) live in the URL, like Capabilities' `cap`.
import { For, Match, Show, Switch, createEffect, createMemo, createResource, createSignal, on, onCleanup, onMount } from "solid-js";
import { Search } from "lucide-solid";
import "../../components/ui/toolbar.css";
import { Button } from "../../components/ui/Button";
import { SymbolApiError, fetchFlows } from "../../symbols/api";
import type { FlowItem } from "../../symbols/contract";
import { go, location, replace } from "../../navigation/store";
import { PAGE, base, label, layout, type Sort } from "./model";
import { FlowGrid, type Hover } from "./FlowGrid";
import { FileRail, FlowRail } from "./FlowRail";
import FlowReader from "./FlowReader";

const nf = new Intl.NumberFormat("en-US");
const files = (n: number) => `${nf.format(n)} file${n === 1 ? "" : "s"}`;
/** Under this width the rail lays over the grid, like Capabilities' inspector. */
const NARROW_PX = 980;
const SORTS: { id: Sort; label: string; hint: string }[] = [
  { id: "files", label: "Files", hint: "Most files first" },
  { id: "own", label: "Own", hint: "Most files no other flow reads first" },
  { id: "name", label: "Name", hint: "A to Z" },
];

export default function FlowsView(props: { rootPath: string; onOpenAt: (at: string, line?: number) => void }) {
  // Group and selection live in the location, so a repo switch, Back and a reload all agree.
  const group = createMemo(() => location().fgroup ?? null);
  const selected = createMemo(() => location().fsel ?? null);
  const file = createMemo(() => location().ffile ?? null);
  const reading = createMemo(() => !!location().fread);
  const [shown, setShown] = createSignal(PAGE);
  const [query, setQuery] = createSignal("");
  const [sort, setSort] = createSignal<Sort>("files");
  const [hideShared, setHideShared] = createSignal(false);
  const [hover, setHover] = createSignal<Hover>({ row: null, col: null });
  createEffect(on(() => props.rootPath, () => setShown(PAGE), { defer: true }));
  const [map, { refetch }] = createResource(
    () => ({ path: props.rootPath, group: group() ?? undefined }),
    async (req) => {
      try {
        return await fetchFlows(req);
      } catch (error) {
        // A saved link can name a group this repo doesn't have: open the default one instead.
        // Only the request for the current place may correct the URL.
        // Clearing the group starts the one default request; a superseded 404 changes nothing.
        if (error instanceof SymbolApiError && error.status === 404 && req.group && location().fgroup === req.group && props.rootPath === req.path) {
          replace({ fgroup: undefined, fsel: undefined, ffile: undefined });
          return undefined;
        }
        throw error;
      }
    },
  );
  const data = () => (map.state === "ready" || map.state === "refreshing" ? map.latest : undefined);
  const l = createMemo(() => {
    const m = data();
    return m ? layout(m, shown(), { query: query(), sort: sort(), hideShared: hideShared() }) : undefined;
  });
  // The rail's counts are against the whole group, whatever the search keeps.
  const whole = createMemo(() => {
    const m = data();
    return m ? layout(m, 0) : undefined;
  });
  const setGroup = (name: string) => {
    replace({ fgroup: name, fsel: undefined, ffile: undefined });
    setShown(PAGE);
  };
  const setSelected = (id: string | null) => replace({ fsel: id ?? undefined, ffile: undefined });
  const setFile = (f: string | null) => replace({ ffile: f ?? undefined });
  // Read mode is its own step in history: Back returns to the grid.
  const read = (id: string) => go({ fread: true, fsel: id, ffile: undefined });
  const toGrid = () => go({ fread: undefined });
  // "Read from here" is a step in history too. The trail holds the functions read that way, so the
  // reader can name the one Back returns to; any other change of flow starts a new trail.
  const [trail, setTrail] = createSignal<{ id: string; name: string }[]>([]);
  const [pos, setPos] = createSignal(0);
  createEffect(
    on(selected, (id) => {
      const at = trail().findIndex((s) => s.id === id);
      if (at >= 0) setPos(at);
      else setTrail([]);
    }),
  );
  const readFrom = (id: string, from: { id: string; name: string }) => {
    const t = trail().length ? trail().slice(0, pos() + 1) : [from];
    setTrail([...t, { id, name: label({ id, name: id.slice(id.indexOf("#") + 1).split(".").pop()! }) }]);
    setPos(t.length);
    go({ fread: true, fsel: id, ffile: undefined });
  };
  const back = () => {
    const t = trail();
    return pos() > 0 && t[pos() - 1] ? { name: t[pos() - 1].name, go: () => history.back() } : undefined;
  };
  const inGroup = () => data()?.flows.find((f) => f.id === selected());
  // Check a saved row or file only against the answer for the group now in the URL (Back can restore one mid-load).
  const settled = () => {
    const m = data();
    return m && !map.loading && (group() === null || m.group === group()) ? m : undefined;
  };
  createEffect(() => {
    const m = settled();
    const id = selected();
    if (!m || !id) return;
    // The reader can start at any function ("Read from here"): only the grid needs a flow of the group.
    if (!m.flows.some((f) => f.id === id)) return reading() ? undefined : setSelected(null);
    // A saved selection past the first page opens the grid far enough to show its row.
    const at = l()?.matched.findIndex((f) => f.id === id) ?? -1;
    if (at >= shown()) setShown(Math.ceil((at + 1) / PAGE) * PAGE);
  });
  createEffect(() => {
    const m = settled();
    const f = file();
    if (m && f && !whole()?.readers.has(f)) setFile(null);
  });
  // The rail always has a flow: the chosen one, else the first the search keeps.
  const current = createMemo<FlowItem | undefined>(() => {
    const m = data();
    if (!m) return undefined;
    return m.flows.find((f) => f.id === selected()) ?? l()?.matched[0] ?? m.flows[0];
  });
  const maxFiles = () => Math.max(1, ...(data()?.flows.slice(0, 1).map((f) => f.files.length) ?? [1]));
  const repoName = () => base(props.rootPath.replace(/\/+$/, ""));

  // Narrow views put the rail over the grid, and only for something picked.
  let root!: HTMLDivElement;
  let scroller!: HTMLDivElement;
  let search!: HTMLInputElement;
  const [width, setWidth] = createSignal(1200);
  // The heads above the grid stay put while it scrolls sideways: they take the visible width.
  const [visible, setVisible] = createSignal(800);
  const ro = new ResizeObserver(() => {
    setWidth(root.clientWidth);
    if (scroller?.isConnected) setVisible(scroller.clientWidth - 40);
  });
  onMount(() => ro.observe(root));
  onCleanup(() => ro.disconnect());
  const scrollerRef = (el: HTMLDivElement) => {
    scroller = el;
    ro.observe(el);
  };
  const narrow = () => width() < NARROW_PX;
  const railOpen = () => !!data() && !!current() && (!narrow() || !!selected() || !!file());

  const scrollToRow = (id: string) =>
    requestAnimationFrame(() => root.querySelector<HTMLElement>(`[data-flow-row="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "nearest" }));
  const step = (by: number) => {
    const rows = l()?.matched ?? [];
    if (!rows.length) return;
    const at = rows.findIndex((f) => f.id === selected());
    const next = Math.max(0, Math.min(rows.length - 1, at < 0 ? 0 : at + by));
    if (next >= shown()) setShown(Math.ceil((next + 1) / PAGE) * PAGE);
    setSelected(rows[next].id);
    scrollToRow(rows[next].id);
  };
  // Keys: / finds, ↑ ↓ move between flows, Enter opens the code, Esc steps back out.
  const onKey = (e: KeyboardEvent) => {
    // A dialog over the view (the code view) owns the keys while it is open.
    // The reader has its own keys.
    if (reading() || e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented || document.querySelector('[aria-modal="true"]')) return;
    const t = e.target as HTMLElement | null;
    if (t?.closest("input, textarea, select, [contenteditable=true], [role=dialog]")) return;
    if (e.key === "/") {
      e.preventDefault();
      search.focus();
      search.select();
    } else if (e.key === "ArrowDown" || e.key === "j") {
      e.preventDefault();
      step(1);
    } else if (e.key === "ArrowUp" || e.key === "k") {
      e.preventDefault();
      step(-1);
    } else if (e.key === "Enter" && (selected() || file()) && !t?.closest("button, a")) {
      e.preventDefault();
      const f = file();
      if (f) props.onOpenAt(f);
      else if (current()) read(current()!.id);
    } else if (e.key === "Escape") {
      if (file()) setFile(null);
      else if (selected()) setSelected(null);
      else return;
      e.preventDefault();
    }
  };
  onMount(() => {
    window.addEventListener("keydown", onKey);
    onCleanup(() => window.removeEventListener("keydown", onKey));
  });

  const close = () => (file() ? { label: "Back to the flow", onClick: () => setFile(null) } : selected() || narrow() ? { label: "Clear the selection", onClick: () => setSelected(null) } : undefined);

  return (
    <div ref={root} class="relative flex h-full min-h-0" data-flows-view="" data-flows-state={map.loading ? "loading" : map.error ? "error" : "ready"}>
      <Show when={reading() && data() && whole() && (selected() ?? current()?.id)} fallback={<>
      <div ref={scrollerRef} class="min-w-0 flex-1 overflow-auto px-5 pb-4 pt-3" style={{ "scrollbar-gutter": "stable" }} data-flows-scroll="">
        <Switch>
          <Match when={map.error}>
            <div class="flex max-w-[640px] flex-col items-start gap-2 py-6 text-[13px]" data-flows-error="">
              <div class="font-semibold">Flows could not be read</div>
              <p class="m-0 font-mono text-[12px] text-[var(--plc-on-muted)] [overflow-wrap:anywhere]">{String((map.error as Error)?.message ?? map.error)}</p>
              <p class="m-0 text-[12px] text-[var(--plc-on-subtle)]">Flows come from the symbol index, the same one the graph's Symbols mode reads. If it fails there too, the index is the cause.</p>
              <button type="button" class="rail-action cursor-pointer" onClick={() => refetch()} data-flows-retry="">
                Try again
              </button>
            </div>
          </Match>
          <Match when={!data()}>
            <div class="flex flex-col gap-1 py-6 text-[13px] text-[var(--plc-on-subtle)]" data-flows-loading="">
              <span>Reading every entry's call tree…</span>
              <span class="text-[12px]">The first read builds the symbol index; a large repo takes about 15 seconds.</span>
            </div>
          </Match>
          <Match when={data()}>
            {(m) => (
              <>
                <div class="sticky left-0 z-[5] flex flex-wrap items-start justify-between gap-x-4 gap-y-2 bg-[var(--plc-surface)]" style={{ width: `${Math.max(0, visible())}px` }}>
                  <div class="min-w-0 flex-[1_1_420px]">
                    <div class="text-[15px] font-semibold">
                      Flows × files <span class="font-normal text-[var(--plc-on-subtle)]">{repoName()}</span>
                    </div>
                    <div class="flex flex-wrap items-baseline gap-x-4 gap-y-0.5 text-[12px] tabular-nums text-[var(--plc-on-muted)]">
                      <span data-flows-summary="">
                        {nf.format(m().flows.length)} flows read {nf.format(whole()!.readers.size)} files, {nf.format(whole()!.total)} file reads in all.
                      </span>
                      <Show when={m().flows.length}>
                        <span class="flex flex-wrap items-center gap-x-3 text-[11px] text-[var(--plc-on-subtle)]" data-flows-legend="">
                          <Swatch color="var(--plc-on-disabled)" label={`shared (${m().sharedAt}+ flows)`} />
                          <Swatch color="var(--plc-chart-6)" label="read together" />
                          <Swatch color="var(--plc-chart-1)" label="other" />
                          <span class="inline-flex items-center gap-1 whitespace-nowrap">
                            <span class="inline-flex gap-[2px]">
                              <For each={[0, 1, 2, 3]}>{(d) => <i class="h-[7px] w-[7px] rounded-[2px] bg-[var(--plc-chart-1)]" style={{ opacity: String(1 - d * 0.17) }} />}</For>
                            </span>
                            darker = fewer hops
                          </span>
                        </span>
                      </Show>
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

                  <Show when={m().flows.length}>
                    <div class="flex w-full flex-wrap items-center gap-x-3 gap-y-2" data-flows-toolbar="">
                      <label class="cap-search !flex-[0_1_260px]">
                        <Search size={13} aria-hidden="true" />
                        <input
                          ref={search}
                          type="search"
                          placeholder="Find a flow or entry file"
                          aria-label="Find a flow or entry file"
                          value={query()}
                          data-flows-search=""
                          onInput={(e) => {
                            setQuery(e.currentTarget.value);
                            setShown(PAGE);
                          }}
                          onKeyDown={(e) => {
                            if (e.key === "Escape") {
                              e.preventDefault();
                              if (query()) setQuery("");
                              else e.currentTarget.blur();
                            } else if (e.key === "Enter" || e.key === "ArrowDown") {
                              const first = l()?.matched[0];
                              if (!first) return;
                              e.preventDefault();
                              setSelected(first.id);
                              e.currentTarget.blur();
                              scrollToRow(first.id);
                            }
                          }}
                        />
                        {/* Like Capabilities: the match count sits in the box while searching, the "/" hint otherwise. */}
                        {/* The slot keeps the widest count's room, so the field never resizes as you type. */}
                        <span class="flex shrink-0 justify-end" style={{ "min-width": `${String(m().flows.length).length * 2 * 7 + 22}px` }}>
                          <Show when={query()} fallback={<kbd>/</kbd>}>
                            <span class="whitespace-nowrap text-[11px] tabular-nums text-[var(--plc-on-subtle)]" data-flows-count="">
                              {nf.format(l()!.matched.length)} of {nf.format(m().flows.length)}
                            </span>
                          </Show>
                        </span>
                      </label>
                      <div class="cap-seg" role="radiogroup" aria-label="Order rows by">
                        <For each={SORTS}>
                          {(s) => (
                            <button type="button" role="radio" aria-checked={sort() === s.id} title={s.hint} data-flows-sort={s.id} onClick={() => setSort(s.id)}>
                              {s.label}
                            </button>
                          )}
                        </For>
                      </div>
                      <button type="button" class="cap-weak" aria-pressed={hideShared()} data-flows-hide-shared="" onClick={() => setHideShared((v) => !v)}>
                        <i style={{ background: "var(--plc-on-disabled)" }} />
                        Hide shared
                      </button>
                    </div>
                  </Show>
                </div>

                <Switch>
                  <Match when={!m().flows.length}>
                    <div class="py-6 text-[13px] text-[var(--plc-on-muted)]">
                      No entry in this group calls into another file. Name entry groups in <span class="font-mono text-[12px]">srcly.toml</span> under{" "}
                      <span class="font-mono text-[12px]">[flows]</span>.
                    </div>
                  </Match>
                  <Match when={!l()!.matched.length}>
                    <div class="py-6 text-[13px] text-[var(--plc-on-muted)]" data-flows-none="">
                      No flow or entry file matches “{query()}”.{" "}
                      <button type="button" class="rail-link !font-sans !text-[13px]" onClick={() => setQuery("")}>
                        Clear the search
                      </button>
                    </div>
                  </Match>
                  <Match when={true}>
                    <FlowGrid
                      l={l()!}
                      total={m().flows.length}
                      together={m().together}
                      sharedAt={m().sharedAt}
                      maxFiles={maxFiles()}
                      flow={selected() ?? undefined}
                      file={file() ?? undefined}
                      hover={hover()}
                      compact={narrow()}
                      onHover={setHover}
                      onSelect={setSelected}
                      onFile={setFile}
                    />
                    <div class="sticky left-0 mt-1 flex flex-col items-start gap-1" style={{ width: `${Math.max(0, visible())}px` }}>
                      <Show when={shown() < l()!.matched.length}>
                        <button type="button" class="rail-more" data-flows-more="" onClick={() => setShown((n) => n + PAGE)}>
                          Show {Math.min(PAGE, l()!.matched.length - shown())} more of {nf.format(l()!.matched.length - shown())}
                        </button>
                      </Show>
                      <p class="m-0 max-w-[760px] text-[11.5px] tabular-nums text-[var(--plc-on-subtle)]" data-flows-foot="">
                        <Show when={!l()!.cols.length && l()!.sharedHidden}>Every column here is shared code: turn off Hide shared to see them. </Show>
                        {files(l()!.hidden)} only one of these rows reads {l()!.hidden === 1 ? "is" : "are"} left out
                        {l()!.sharedHidden ? `, and ${files(l()!.sharedHidden)} of shared code` : ""}. Calls are followed {m().depth} hops; calls through a registry or a handler map are not.
                      </p>
                    </div>
                  </Match>
                </Switch>
              </>
            )}
          </Match>
        </Switch>
      </div>

      <Show when={railOpen()}>
        <Show
          when={file()}
          fallback={
            <FlowRail
              flow={current()!}
              map={data()!}
              l={whole()!}
              over={narrow()}
              close={close()}
              onOpenAt={props.onOpenAt}
              onFile={setFile}
              onRead={() => read(current()!.id)}
              onHoverFile={(c) => setHover({ row: null, col: c })}
              onHoverFlow={(id) => setHover({ row: id, col: null })}
            />
          }
        >
          {(f) => (
            <FileRail
              file={f()}
              map={data()!}
              l={whole()!}
              over={narrow()}
              close={close()}
              onOpenAt={props.onOpenAt}
              onFlow={(id) => {
                setSelected(id);
                scrollToRow(id);
              }}
              onFile={setFile}
              onHoverFile={(c) => setHover({ row: null, col: c })}
              onHoverFlow={(id) => setHover({ row: id, col: null })}
            />
          )}
        </Show>
      </Show>
      </>}>
        <FlowReader
          rootPath={props.rootPath}
          map={data()!}
          whole={whole()!}
          ranked={l()!.matched}
          id={selected() ?? current()!.id}
          flow={selected() ? inGroup() : current()}
          back={back()}
          onSelect={setSelected}
          onRead={(id) => {
            const from = selected() ?? current()!.id;
            readFrom(id, { id: from, name: inGroup()?.name ?? from.slice(from.indexOf("#") + 1).split(".").pop()! });
          }}
          onGrid={toGrid}
        />
      </Show>
    </div>
  );
}

function Swatch(props: { color: string; label: string }) {
  return (
    <span class="inline-flex items-center gap-1 whitespace-nowrap">
      <i class="h-[7px] w-[7px] rounded-[2px]" style={{ background: props.color }} />
      {props.label}
    </span>
  );
}
