import { For, Show, createMemo, createSignal, onCleanup, onMount } from "solid-js";
import { ChevronRight, FileCode, FlaskConical } from "lucide-solid";
import { ViewTools } from "../viewToolbar";
import { Button } from "../../components/ui/Button";
import {
  LEVEL_STYLE,
  TEST_LEVELS,
  UNCLAIMED,
  layout,
  testLevel,
  type CapMap,
  type CapNode,
  type CapRef,
} from "./model";

const fmt = (n: number) => Math.round(n).toLocaleString("en-US");
const LABEL_PX = 18;

function readParam(name: string): string | null {
  return new URLSearchParams(window.location.search).get(name);
}

/** Keep the selection and zoom in the URL (replace: a view setting, not a place). */
function writeParam(name: string, value: string | null) {
  const params = new URLSearchParams(window.location.search);
  if (value) params.set(name, value);
  else params.delete(name);
  window.history.replaceState(window.history.state, "", `${window.location.pathname}?${params}${window.location.hash}`);
}

/**
 * The snapshot view of a repo's capabilities map: each product area is a box of its
 * capabilities, sized by allocated LOC and colored by how much test code each links. A click
 * selects a capability and the rail shows its promise, files and tests; an area's label zooms in.
 */
export default function CapabilitiesView(props: {
  map: CapMap | undefined;
  onOpenAt: (at: string, line?: number) => void;
}) {
  let box: HTMLDivElement | undefined;
  const [size, setSize] = createSignal({ w: 0, h: 0 });
  const [zoom, setZoomSignal] = createSignal<string | null>(readParam("capzoom"));
  const [selected, setSelectedSignal] = createSignal<string | null>(readParam("cap"));
  const setZoom = (id: string | null) => {
    setZoomSignal(id);
    writeParam("capzoom", id);
  };
  const select = (id: string | null) => {
    setSelectedSignal(id);
    writeParam("cap", id);
  };

  onMount(() => {
    if (!box) return;
    const ro = new ResizeObserver(([e]) => e && setSize({ w: e.contentRect.width, h: e.contentRect.height }));
    ro.observe(box);
    onCleanup(() => ro.disconnect());
  });

  const byId = createMemo(() => new Map((props.map?.nodes ?? []).map((n) => [n.id, n])));
  const focus = () => {
    const z = zoom();
    return z && byId().get(z)?.children.length ? z : null;
  };
  const boxes = createMemo(() => {
    const m = props.map;
    const { w, h } = size();
    if (!m || m.status !== "checked" || w < 10 || h < 10) return null;
    return layout(m, focus(), w, h, LABEL_PX);
  });
  const current = (): CapNode | null => {
    const id = selected();
    return (id && byId().get(id)) || null;
  };
  const crumb = (id: string | null): CapNode[] => {
    const out: CapNode[] = [];
    for (let n = id ? byId().get(id) : undefined; n; n = n.parent ? byId().get(n.parent) : undefined) out.unshift(n);
    return out;
  };
  const weak = createMemo(() => (props.map?.nodes ?? []).filter((n) => ["thin", "none"].includes(testLevel(n))).length);
  const errors = () => (props.map?.diagnostics ?? []).filter((d) => d.severity === "error");

  return (
    <div class="flex h-full min-h-0 w-full" data-view="capabilities" data-cap-status={props.map?.status ?? "loading"}>
      <ViewTools>
        <div class="flex shrink-0 items-center gap-1 text-xs text-[var(--plc-on-muted)]">
          <Button variant="ghost" size="sm" onClick={() => setZoom(null)} disabled={!focus()} data-cap-crumb="all">
            All areas
          </Button>
          <For each={crumb(focus())}>
            {(n) => (
              <>
                <ChevronRight size={12} aria-hidden="true" />
                <span class="font-medium text-[var(--plc-on-surface)]">{n.title}</span>
              </>
            )}
          </For>
        </div>
        <Show when={props.map?.loc}>
          {(loc) => (
            <span class="shrink-0 text-xs tabular-nums text-[var(--plc-on-muted)]" data-cap-summary>
              {props.map!.nodes.length} capabilities · {loc().claimed_pct}% of code claimed · {weak()} with thin or no tests
            </span>
          )}
        </Show>
        <div class="flex shrink-0 items-center gap-2 text-[11px] text-[var(--plc-on-subtle)]" aria-label="Linked test lines per 100 LOC">
          <span>Tests / 100 LOC</span>
          <For each={TEST_LEVELS}>
            {(l) => (
              <span class="flex items-center gap-1" title={l.hint}>
                <i class="inline-block h-2.5 w-2.5 rounded-sm border-l-[3px]" style={{ background: LEVEL_STYLE[l.id].bg, "border-color": LEVEL_STYLE[l.id].edge }} />
                {l.label}
              </span>
            )}
          </For>
        </div>
      </ViewTools>

      <div ref={box} class="relative min-w-0 flex-1 overflow-hidden">
        <Show when={props.map === undefined}>
          <div class="p-4 text-sm text-[var(--plc-on-subtle)]">Reading the capabilities map…</div>
        </Show>
        <Show when={props.map && props.map.status !== "checked"}>
          <div class="max-w-prose p-4 text-sm text-[var(--plc-on-muted)]">
            {props.map?.status === "no-map"
              ? "This repo has no docs/capabilities/*.yaml files, so there is no capabilities map to show."
              : `The capabilities map could not be read: ${props.map?.reason ?? "unknown reason"}.`}
          </div>
        </Show>
        <Show when={boxes()}>
          {(lay) => (
            <>
              <For each={lay().groups}>
                {(g) => {
                  const n = () => byId().get(g.id);
                  const unclaimed = g.id === UNCLAIMED;
                  const canZoom = () => !unclaimed && (n()?.children.length ?? 0) > 0 && g.id !== focus();
                  return (
                    <div
                      class="absolute box-border overflow-hidden rounded-sm border border-[var(--plc-border)]"
                      style={{
                        left: `${g.x}px`,
                        top: `${g.y}px`,
                        width: `${g.w}px`,
                        height: `${g.h}px`,
                        background: unclaimed
                          ? "repeating-linear-gradient(45deg, var(--plc-surface-muted) 0 6px, var(--plc-surface) 6px 12px)"
                          : "var(--plc-surface)",
                      }}
                      data-cap-area={g.id}
                    >
                      <button
                        type="button"
                        class="flex h-[18px] w-full items-center gap-1 truncate px-1.5 text-left text-[11.5px] font-semibold text-[var(--plc-on-surface)] hover:bg-[var(--plc-surface-hover)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--plc-border-focus)]"
                        title={unclaimed ? "Code no capability claims" : canZoom() ? `Zoom into ${n()?.title}` : n()?.title}
                        onClick={() => (unclaimed ? select(UNCLAIMED) : canZoom() ? setZoom(g.id) : select(g.id))}
                      >
                        <span class="truncate">{unclaimed ? "Unclaimed" : n()?.title}</span>
                        <span class="shrink-0 font-mono text-[10px] font-normal text-[var(--plc-on-subtle)]">{fmt(g.value)}</span>
                      </button>
                    </div>
                  );
                }}
              </For>
              <For each={lay().tiles.filter((t) => t.id !== UNCLAIMED)}>
                {(t) => {
                  const n = () => byId().get(t.id)!;
                  const level = () => testLevel(n());
                  return (
                    <button
                      type="button"
                      class="absolute box-border overflow-hidden border-l-[3px] px-1 py-0.5 text-left text-[11px] leading-tight text-[var(--plc-on-surface)] hover:z-10 hover:outline hover:outline-2 hover:-outline-offset-2 hover:outline-[var(--plc-border-focus)] focus-visible:z-10 focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[var(--plc-border-focus)]"
                      classList={{ "z-10 outline outline-2 -outline-offset-2 outline-[var(--plc-accent)]": selected() === t.id }}
                      style={{
                        left: `${t.x}px`,
                        top: `${t.y}px`,
                        width: `${t.w}px`,
                        height: `${t.h}px`,
                        background: LEVEL_STYLE[level()].bg,
                        "border-color": LEVEL_STYLE[level()].edge,
                      }}
                      title={`${n().title} · ${fmt(t.value)} LOC`}
                      data-capability={t.id}
                      data-test-level={level()}
                      onClick={() => select(t.id)}
                    >
                      <Show when={t.w > 44 && t.h > 14}>
                        <span class="block truncate">{t.own && t.group === t.id && n().children.length ? `${n().title} (own files)` : n().title}</span>
                      </Show>
                      <Show when={t.w > 44 && t.h > 30}>
                        <span class="block font-mono text-[10px] text-[var(--plc-on-subtle)]">{fmt(t.value)}</span>
                      </Show>
                    </button>
                  );
                }}
              </For>
            </>
          )}
        </Show>
      </div>

      <aside class="flex w-[340px] shrink-0 flex-col gap-3 overflow-y-auto border-l border-[var(--plc-border)] bg-[var(--plc-surface)] p-3 text-[13px] max-lg:w-[280px]" data-cap-rail>
        <Show when={errors().length}>
          <div class="rounded border border-[var(--plc-error-border)] bg-[var(--plc-error-subtle)] p-2 text-xs" data-cap-errors>
            <div class="mb-1 font-semibold text-[var(--plc-error)]">{errors().length} check errors</div>
            <For each={errors().slice(0, 5)}>{(d) => <div class="break-words">{d.node ? `${d.node}: ` : ""}{d.message}</div>}</For>
          </div>
        </Show>
        <Show
          when={selected() === UNCLAIMED}
          fallback={
            <Show when={current()} fallback={<Overview map={props.map} onSelect={select} />}>
              {(n) => <Detail node={n()} byId={byId()} crumb={crumb(n().id)} onSelect={select} onOpenAt={props.onOpenAt} />}
            </Show>
          }
        >
          <Unclaimed map={props.map} onOpenAt={props.onOpenAt} />
        </Show>
      </aside>
    </div>
  );
}

function LevelChip(props: { node: CapNode }) {
  const level = () => testLevel(props.node);
  const label = () => {
    const t = props.node.tests;
    if (level() === "group") return "No code of its own";
    if (level() === "none") return "No linked test";
    return `${t.lines_per_100_loc} test lines / 100 LOC`;
  };
  return (
    <span
      class="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px]"
      style={{ "border-color": LEVEL_STYLE[level()].edge, background: LEVEL_STYLE[level()].bg }}
      data-cap-level={level()}
    >
      <FlaskConical size={11} aria-hidden="true" />
      {label()}
    </span>
  );
}

function Overview(props: { map: CapMap | undefined; onSelect: (id: string) => void }) {
  const areas = () =>
    (props.map?.roots ?? [])
      .map((id) => props.map!.nodes.find((n) => n.id === id)!)
      .sort((a, b) => b.loc.total - a.loc.total);
  return (
    <Show when={props.map?.status === "checked"}>
      <div class="flex flex-col gap-2">
        <h2 class="text-sm font-semibold">Product areas</h2>
        <p class="text-xs text-[var(--plc-on-muted)]">
          Select a capability to read its promise, files and tests. An area's label zooms into it.
        </p>
        <div class="flex flex-col gap-1">
          <For each={areas()}>
            {(a) => (
              <button
                type="button"
                class="flex items-baseline justify-between gap-2 rounded px-1.5 py-1 text-left hover:bg-[var(--plc-surface-hover)]"
                onClick={() => props.onSelect(a.id)}
              >
                <span class="min-w-0">
                  <span class="block font-medium">{a.title}</span>
                  <span class="block text-xs text-[var(--plc-on-muted)]">{a.promise}</span>
                </span>
                <span class="shrink-0 font-mono text-[11px] text-[var(--plc-on-subtle)]">{fmt(a.loc.total)}</span>
              </button>
            )}
          </For>
        </div>
      </div>
    </Show>
  );
}

function RefRow(props: { r: CapRef; onOpenAt: (at: string, line?: number) => void }) {
  const names = () => props.r.only ?? [];
  return (
    <li class="flex flex-col">
      <button
        type="button"
        class="flex min-w-0 items-center gap-1 break-all text-left font-mono text-[11.5px] hover:underline disabled:no-underline disabled:opacity-60"
        classList={{ "text-[var(--plc-error)]": !props.r.resolves }}
        disabled={!props.r.exists}
        onClick={() => props.onOpenAt(props.r.path, names()[0]?.resolved?.line)}
      >
        <FileCode size={12} class="shrink-0" aria-hidden="true" />
        {props.r.path}
      </button>
      <Show when={names().length}>
        <span class="pl-4 font-mono text-[11px] text-[var(--plc-on-subtle)]">
          <For each={names()}>
            {(a, i) => (
              <>
                {i() > 0 ? ", " : ""}
                <button
                  type="button"
                  class="hover:underline"
                  classList={{ "text-[var(--plc-error)]": !a.resolved }}
                  disabled={!a.resolved}
                  onClick={() => props.onOpenAt(props.r.path, a.resolved?.line)}
                >
                  {a.name}
                </button>
              </>
            )}
          </For>
        </span>
      </Show>
    </li>
  );
}

function Detail(props: {
  node: CapNode;
  byId: Map<string, CapNode>;
  crumb: CapNode[];
  onSelect: (id: string | null) => void;
  onOpenAt: (at: string, line?: number) => void;
}) {
  const role = (r: CapRef["role"]) => props.node.refs.filter((x) => x.role === r);
  const kids = () => props.node.children.map((c) => props.byId.get(c)!).sort((a, b) => b.loc.total - a.loc.total);
  const t = () => props.node.tests;
  return (
    <div class="flex flex-col gap-2" data-cap-detail={props.node.id}>
      <div class="flex flex-wrap items-center gap-1 font-mono text-[11px] text-[var(--plc-on-subtle)]">
        <button type="button" class="hover:underline" onClick={() => props.onSelect(null)}>
          All
        </button>
        <For each={props.crumb}>
          {(c) => (
            <>
              <ChevronRight size={11} aria-hidden="true" />
              <button type="button" class="hover:underline" onClick={() => props.onSelect(c.id)}>
                {c.id}
              </button>
            </>
          )}
        </For>
      </div>
      <h2 class="text-base font-semibold leading-snug">
        {props.node.title}
        <Show when={props.node.state === "planned"}>
          <span class="ml-2 text-xs font-normal text-[var(--plc-on-muted)]">planned</span>
        </Show>
      </h2>
      <p class="leading-relaxed">{props.node.promise}</p>
      <div class="flex flex-wrap items-center gap-2 text-xs text-[var(--plc-on-muted)]">
        <LevelChip node={props.node} />
        <span class="tabular-nums">
          {fmt(props.node.loc.total)} LOC · {props.node.loc.files} files
          {props.node.loc.shared_files ? ` (${props.node.loc.shared_files} shared)` : ""}
        </span>
      </div>
      <Show when={t().unit_lines + t().e2e_lines > 0}>
        <div class="text-xs tabular-nums text-[var(--plc-on-muted)]">
          Linked tests: {fmt(t().unit_lines)} unit lines, {fmt(t().e2e_lines)} e2e lines
        </div>
      </Show>
      <Show when={kids().length}>
        <h3 class="mt-1 text-[11px] font-semibold uppercase tracking-wide text-[var(--plc-on-muted)]">Capabilities inside</h3>
        <div class="flex flex-col gap-0.5">
          <For each={kids()}>
            {(k) => (
              <button
                type="button"
                class="flex items-baseline justify-between gap-2 border-l-[3px] px-1.5 py-0.5 text-left hover:bg-[var(--plc-surface-hover)]"
                style={{ "border-color": LEVEL_STYLE[testLevel(k)].edge }}
                onClick={() => props.onSelect(k.id)}
              >
                <span class="min-w-0 truncate">{k.title}</span>
                <span class="shrink-0 font-mono text-[11px] text-[var(--plc-on-subtle)]">{fmt(k.loc.total)}</span>
              </button>
            )}
          </For>
        </div>
      </Show>
      <For each={[["entry", "Entry"], ["implementation", "Implementation"], ["tests", "Tests"]] as const}>
        {([r, label]) => (
          <Show when={role(r).length}>
            <h3 class="mt-1 text-[11px] font-semibold uppercase tracking-wide text-[var(--plc-on-muted)]">{label}</h3>
            <ul class="flex flex-col gap-1" data-cap-role={r}>
              <For each={role(r)}>{(x) => <RefRow r={x} onOpenAt={props.onOpenAt} />}</For>
            </ul>
          </Show>
        )}
      </For>
      <Show when={props.node.docs.length}>
        <h3 class="mt-1 text-[11px] font-semibold uppercase tracking-wide text-[var(--plc-on-muted)]">Docs</h3>
        <ul class="flex flex-col gap-1">
          <For each={props.node.docs}>
            {(d) => <RefRow r={{ role: "entry", path: d, exists: true, resolves: true }} onOpenAt={props.onOpenAt} />}
          </For>
        </ul>
      </Show>
      <div class="mt-1 font-mono text-[11px] text-[var(--plc-on-subtle)]">docs/capabilities/{props.node.file.split("/").pop()}</div>
    </div>
  );
}

function Unclaimed(props: { map: CapMap | undefined; onOpenAt: (at: string, line?: number) => void }) {
  return (
    <div class="flex flex-col gap-2" data-cap-detail="unclaimed">
      <h2 class="text-base font-semibold">Unclaimed code</h2>
      <p class="text-xs text-[var(--plc-on-muted)]">
        {fmt(props.map?.loc?.unclaimed ?? 0)} LOC in {fmt(props.map?.loc?.unclaimed_files ?? 0)} files that no capability claims.
        A new file here fails <code>srcly capabilities check</code>.
      </p>
      <ul class="flex flex-col gap-0.5">
        <For each={(props.map?.unclaimed ?? []).slice(0, 60)}>
          {(u) => (
            <li class="flex gap-2 font-mono text-[11.5px]">
              <span class="w-12 shrink-0 text-right tabular-nums text-[var(--plc-on-subtle)]">{fmt(u.loc)}</span>
              <button type="button" class="min-w-0 break-all text-left hover:underline" onClick={() => props.onOpenAt(u.path)}>
                {u.path}
              </button>
            </li>
          )}
        </For>
      </ul>
    </div>
  );
}
