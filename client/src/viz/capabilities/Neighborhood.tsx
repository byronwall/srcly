import * as d3 from "d3";
import { For, Show, createMemo, type JSX } from "solid-js";
import type { CapEdge, CapMap, CapNode } from "./model";

/**
 * The links of one capability as a picture: what imports it on the left, what it imports on the
 * right, and the partners that go both ways under it. Each side is a small treemap grouped by area
 * (in the full map's area order, so areas never trade places) and sized by imports. A side holds
 * only as much room as its tiles need to be read, so a capability with two partners gets two
 * readable tiles beside it, not a screen of empty boxes. Everything else folds into one line.
 */
export default function Neighborhood(props: {
  map: CapMap;
  byId: Map<string, CapNode>;
  sel: string;
  usedBy: CapEdge[];
  uses: CapEdge[];
  w: number;
  h: number;
  onSelect: (id: string) => void;
  onExit: () => void;
  onHover: (id: string, el: HTMLElement) => void;
  onHoverOut: () => void;
}) {
  const n = () => props.byId.get(props.sel)!;
  const sum = (list: CapEdge[], key: "from" | "to") => {
    const m = new Map<string, number>();
    for (const e of list) m.set(e[key], (m.get(e[key]) ?? 0) + e.imports);
    return m;
  };
  const into = createMemo(() => sum(props.usedBy, "from"));
  const out = createMemo(() => sum(props.uses, "to"));
  const both = createMemo(() => new Map([...into()].filter(([id]) => out().has(id)).map(([id, v]) => [id, v + out().get(id)!])));
  const inOnly = createMemo(() => new Map([...into()].filter(([id]) => !both().has(id))));
  const outOnly = createMemo(() => new Map([...out()].filter(([id]) => !both().has(id))));
  const linked = () => new Set([...into().keys(), ...out().keys(), props.sel]);
  const rest = createMemo(() => props.map.nodes.filter((x) => x.loc.direct > 0 && !linked().has(x.id)));
  const areaOf = (id: string) => {
    let x = props.byId.get(id)!;
    while (x.parent && props.byId.get(x.parent)) x = props.byId.get(x.parent)!;
    return x.id;
  };
  const restAreas = () => new Set(rest().map((x) => areaOf(x.id))).size;
  const none = () =>
    [
      !inOnly().size && !both().size ? "No capability imports its code." : "",
      !outOnly().size && !both().size ? "Its code imports no other capability." : "",
    ]
      .filter(Boolean)
      .join(" ");

  const BAR = 30;
  const STRIP = 26;
  const narrow = () => props.w < 760;
  const avail = () => props.h - BAR - STRIP - 12;

  const card = (
    <div class="nb-sel" data-nb-sel={props.sel}>
      <div class="text-[11px] text-[var(--plc-on-subtle)]">{props.byId.get(areaOf(props.sel))?.title}</div>
      <div class="text-[14px] font-semibold leading-snug">{n().title}</div>
      <div class="nb-clamp mt-1 text-[12px] leading-snug text-[var(--plc-on-muted)]">{n().promise}</div>
      <div class="rail-loc mt-2">
        {Math.round(n().loc.direct).toLocaleString("en-US")} LOC · {n().loc.files} {n().loc.files === 1 ? "file" : "files"}
      </div>
      <Show when={none()}>
        <p class="mt-2 border-t border-[var(--plc-border)] pt-2 text-[12px] text-[var(--plc-on-subtle)]" data-nb-none>
          {none()}
        </p>
      </Show>
    </div>
  );
  const side = (ids: Map<string, number>, kind: "in" | "out" | "both", x: number, y: number, w: number, h: number, align: "start" | "end", title: string) => (
    <Show when={ids.size}>
      <Side {...props} ids={ids} kind={kind} x={x} y={y} w={w} h={h} align={align} title={title} />
    </Show>
  );

  return (
    <div class="nb" data-neighborhood={props.sel}>
      <div class="nb-bar" style={{ height: `${BAR}px` }}>
        <button type="button" class="nb-back" onClick={props.onExit} data-nb-exit>
          ← Map
        </button>
        <span class="min-w-0 truncate font-semibold">Links of {n().title}</span>
        <span class="shrink-0 whitespace-nowrap text-[var(--plc-on-subtle)]" data-nb-counts>
          <span style={{ color: "var(--plc-chart-2)" }}>{into().size} use it</span> · {out().size} it uses · {both().size} both ways
        </span>
        <Show when={!narrow()}>
          <span class="ml-auto shrink-0 whitespace-nowrap text-[11px] text-[var(--plc-on-subtle)]">Click one to center it · Esc for the map</span>
        </Show>
      </div>
      <Show
        when={!narrow()}
        fallback={(() => {
          // Narrow: users, then the selection with its two-way partners, then what it uses, each only as tall as it needs.
          const mid = 150;
          const need = (ids: Map<string, number>) => (ids.size ? sideBox(props, ids, props.w, 10_000).h + 24 : 0);
          const [hIn, hOut] = fit(avail() - mid - 8, need(inOnly()), need(outOnly()));
          return (
            <>
              {side(inOnly(), "in", 0, BAR + 4, props.w, hIn, "start", `Use it · ${inOnly().size}`)}
              <div class="absolute flex gap-2" style={{ left: "0px", top: `${BAR + 6 + hIn}px`, width: `${props.w}px`, height: `${mid}px` }}>
                <div class="w-1/2 overflow-hidden">{card}</div>
                <div class="relative w-1/2">{side(both(), "both", 0, 0, props.w / 2 - 4, mid, "start", `Both ways · ${both().size}`)}</div>
              </div>
              {side(outOnly(), "out", 0, BAR + 12 + hIn + mid, props.w, hOut, "start", `It uses · ${outOnly().size}`)}
            </>
          );
        })()}
      >
        {(() => {
          // Wide: a fixed frame (users · selection · uses); a side's width follows how many it holds, and its tiles hug the selection.
          const mw = Math.floor(Math.min(300, props.w * 0.24));
          const [lw, rw] = split(props.w - mw - 16, inOnly().size, outOnly().size);
          const cardH = 170;
          return (
            <>
              {side(inOnly(), "in", 0, BAR + 4, lw, avail(), "end", `Use it · ${inOnly().size}`)}
              <div class="absolute" style={{ left: `${lw + (lw ? 8 : 0)}px`, top: `${BAR + 28}px`, width: `${mw}px` }}>
                {card}
              </div>
              {side(both(), "both", lw + (lw ? 8 : 0), BAR + 36 + cardH, mw, avail() - cardH - 32, "start", `Both ways · ${both().size}`)}
              {side(outOnly(), "out", lw + mw + (lw ? 16 : 8), BAR + 4, rw - (lw ? 0 : 8), avail(), "start", `It uses · ${outOnly().size}`)}
            </>
          );
        })()}
      </Show>
      <div class="nb-strip" style={{ height: `${STRIP}px` }} data-nb-rest>
        Not linked: <b class="font-medium">{rest().length} capabilities</b> in {restAreas()} {restAreas() === 1 ? "area" : "areas"}.
      </div>
    </div>
  );
}

/** Two sides share `total` by the square root of their counts (a non-empty side gets at least a fifth); an empty side gets none. */
function split(total: number, a: number, b: number): [number, number] {
  if (!a && !b) return [0, 0];
  if (!a) return [0, total];
  if (!b) return [total, 0];
  const share = Math.min(0.8, Math.max(0.2, Math.sqrt(a) / (Math.sqrt(a) + Math.sqrt(b))));
  return [Math.round(total * share), total - Math.round(total * share)];
}

/** Heights for two stacked sides: what each needs, or a square-root share of the room when both do not fit. */
function fit(total: number, a: number, b: number): [number, number] {
  if (a + b <= total) return [a, b];
  if (!a || !b) return [Math.min(a, total), Math.min(b, total)];
  const share = Math.min(0.8, Math.max(0.2, Math.sqrt(a) / (Math.sqrt(a) + Math.sqrt(b))));
  return [Math.round(total * share), total - Math.round(total * share)];
}

/** Room for one readable tile: two title lines and the import count. */
const TILE_AREA = 200 * 88;

/** The box a side's tiles need inside `w` × `h`: about one TILE_AREA per tile plus a head per area, never more than given. */
function sideBox(p: { map: CapMap; byId: Map<string, CapNode> }, ids: Map<string, number>, w: number, h: number) {
  const areas = new Set([...ids.keys()].map((id) => rootId(p.byId, id))).size;
  const area = ids.size * TILE_AREA * 1.1;
  const bw = Math.min(w, Math.max(220, Math.sqrt(area * 1.8)));
  const bh = Math.min(h, Math.ceil(area / bw) + areas * 24);
  return { w: bw, h: bh };
}

const rootId = (byId: Map<string, CapNode>, id: string) => {
  let x = byId.get(id)!;
  while (x.parent && byId.get(x.parent)) x = byId.get(x.parent)!;
  return x.id;
};

function Side(p: {
  map: CapMap;
  byId: Map<string, CapNode>;
  ids: Map<string, number>;
  kind: "in" | "out" | "both";
  x: number;
  y: number;
  w: number;
  h: number;
  align: "start" | "end";
  title: string;
  onSelect: (id: string) => void;
  onHover: (id: string, el: HTMLElement) => void;
  onHoverOut: () => void;
}) {
  const box = createMemo(() => sideBox(p, p.ids, p.w, p.h - 24));
  const lay = createMemo(() => {
    const rank = new Map((p.map.roots ?? []).map((id, i) => [id, i]));
    const byArea = new Map<string, { id: string; value: number }[]>();
    for (const [id, v] of p.ids) {
      const a = rootId(p.byId, id);
      byArea.set(a, [...(byArea.get(a) ?? []), { id, value: v }]);
    }
    type D = { id: string; value?: number; rank?: number; children?: D[] };
    const root = d3
      .hierarchy<D>({ id: "", children: [...byArea].map(([a, kids]) => ({ id: a, rank: rank.get(a) ?? 1e9, children: kids })) })
      // A floor per tile, so a one-import partner still has room for its name.
      .sum((d) => (d.children ? 0 : Math.max(d.value ?? 0, 1)))
      .sort((a, b) => (a.depth === 1 ? (a.data.rank ?? 0) - (b.data.rank ?? 0) : (b.value ?? 0) - (a.value ?? 0)));
    d3.treemap<D>()
      .size([box().w, box().h])
      .tile(d3.treemapBinary)
      .paddingOuter((d) => (d.depth === 1 ? 1 : 0))
      .paddingTop((d) => (d.depth === 1 ? 22 : 0))
      .paddingInner((d) => (d.depth === 0 ? 3 : 1))(root);
    const rect = root as d3.HierarchyRectangularNode<D>;
    return {
      groups: (rect.children ?? []).map((g) => ({ id: g.data.id, x: g.x0, y: g.y0, w: g.x1 - g.x0, h: g.y1 - g.y0, n: (g.children ?? []).length })),
      tiles: rect.leaves().map((t) => ({ id: t.data.id, x: t.x0, y: t.y0, w: t.x1 - t.x0, h: t.y1 - t.y0, value: p.ids.get(t.data.id) ?? 0 })),
    };
  });
  const left = () => (p.align === "end" ? p.w - box().w : 0);
  const fill = (v: number): string =>
    p.kind === "out" ? "var(--plc-surface)" : `color-mix(in oklab, var(--plc-chart-2) ${10 + Math.min(26, v * 2)}%, var(--plc-surface))`;
  return (
    <div class="nb-side" style={{ left: `${p.x}px`, top: `${p.y}px`, width: `${p.w}px`, height: `${p.h}px` }} data-nb-side={p.kind}>
      <div class="nb-head" style={{ "padding-left": `${left()}px` }}>
        {p.title}
      </div>
      <div class="relative" style={{ "margin-left": `${left()}px`, width: `${box().w}px`, height: `${box().h}px` }}>
        <For each={lay().groups}>
          {(g) => (
            <div class="cap-area" style={{ left: `${g.x}px`, top: `${g.y}px`, width: `${g.w}px`, height: `${g.h}px` }}>
              <div class="cap-area-head">
                <span class="cap-area-title">
                  <span class="truncate">{p.byId.get(g.id)?.title ?? g.id}</span>
                  <Show when={g.w > 150}>
                    <span class="rail-loc ml-auto pr-1">{g.n}</span>
                  </Show>
                </span>
              </div>
            </div>
          )}
        </For>
        <For each={lay().tiles}>
          {(t): JSX.Element => (
            <button
              type="button"
              class="cap-tile"
              classList={{ "nb-tile-out": p.kind !== "in" }}
              style={{ left: `${t.x}px`, top: `${t.y}px`, width: `${t.w}px`, height: `${t.h}px`, "--cap-bg": fill(t.value), "--cap-bg-hover": `color-mix(in oklab, var(--plc-chart-2) ${18 + Math.min(26, t.value * 2)}%, var(--plc-surface))` }}
              aria-label={`Center ${p.byId.get(t.id)?.title}, ${t.value} imports`}
              data-nb-tile={t.id}
              onClick={() => p.onSelect(t.id)}
              onPointerEnter={(e) => p.onHover(t.id, e.currentTarget)}
              onPointerLeave={p.onHoverOut}
            >
              <Show when={t.w > 46 && t.h > 18}>
                <span class="cap-tile-title" style={{ "-webkit-line-clamp": 2 }}>
                  {p.byId.get(t.id)?.title}
                </span>
                <Show when={t.h > 36}>
                  <span class="rail-loc">
                    {t.value} {t.value === 1 ? "import" : "imports"}
                  </span>
                </Show>
              </Show>
            </button>
          )}
        </For>
      </div>
    </div>
  );
}

export const NEIGHBORHOOD_CSS = `
.nb { position: absolute; inset: 0; z-index: 6; background: var(--plc-surface-muted); }
.nb-bar { position: absolute; left: 0; right: 0; top: 0; display: flex; align-items: center; gap: 10px; padding: 0 8px 0 4px; font-size: 12.5px; background: var(--plc-surface); border-bottom: 1px solid var(--plc-border); }
.nb-back { flex: none; height: 24px; padding: 0 8px; border-radius: 4px; color: var(--plc-accent); transition: background-color 120ms ease; }
@media (hover: hover) { .nb-back:hover { background: var(--plc-surface-hover); } }
.nb-back:active { background: var(--plc-surface-pressed); }
.nb-back:focus-visible { outline: 2px solid var(--plc-border-focus); outline-offset: 1px; }
.nb-side { position: absolute; }
.nb-head { height: 22px; padding-top: 4px; font-size: 11px; font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase; color: var(--plc-on-subtle); white-space: nowrap; }
.nb-sel { padding: 10px 12px; border-radius: 6px; background: var(--plc-surface); box-shadow: inset 0 0 0 2px var(--plc-accent); }
.nb-clamp { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; }
.nb-tile-out { box-shadow: inset 0 0 0 1.5px var(--plc-on-muted); }
.nb-strip { position: absolute; left: 0; right: 0; bottom: 0; display: flex; align-items: center; gap: 4px; padding: 0 10px; font-size: 12px; color: var(--plc-on-muted); background: repeating-linear-gradient(135deg, var(--plc-surface) 0 7px, color-mix(in oklab, var(--plc-on-surface) 5%, var(--plc-surface)) 7px 8px); }
`;
