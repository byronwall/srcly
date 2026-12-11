import { For, Show, createSignal, type JSX } from "solid-js";
import { Check, ChevronDown } from "lucide-solid";
import Popover from "../../components/Popover";
import { LENSES, LENS_GROUPS, counted, type Lens, type LevelDef } from "./model";

/** A lens's count, or why there is none: still reading, no data, no selection yet, or too little history. Never a 0 that means "unknown". */
export type LensCount = number | "reading" | "n/a" | "select" | "few";

const fmt = (n: number) => Math.round(n).toLocaleString("en-US");
const filesWord = (n: number) => (n === 1 ? "file" : "files");
const NO_LAYERS = "srcly.toml has no [layers] rules. Add them to color the map by layer: data, surface, UI and so on.";

/**
 * The capability map's lens strip, one row above the map: the lens picker (every lens, grouped by
 * the question it answers, each with its count and what it shows), the lens's own controls, its color
 * key, and the active lens's sentence in the space left. The picker keeps one fixed width, so a new
 * lens or a count that arrives late never moves the key.
 */
export default function LensBar(props: {
  ref?: (el: HTMLDivElement) => void;
  lens: Lens;
  onLens: (l: Lens) => void;
  count: (id: Lens) => LensCount;
  /** Changes with: the selection's partners in unclaimed code, named after the count. */
  togetherLoose: number;
  /** Unclaimed code with no linked tests, under Tests. */
  loose: { files: number; loc: number } | null;
  /** The map's `[layers]` rules as key entries; null when srcly.toml has none. */
  layers: LevelDef[] | null;
  /** The active lens's hue (a CSS color). */
  hue: string;
  /** Short labels: the full row does not fit. */
  compact: boolean;
  /** Why the active lens shows no color yet; replaces the key. */
  note: string | null;
  /** Blast on one file: the file's name, and the way back to the whole capability. */
  reachFile: string | null;
  onWholeCapability: () => void;
  legend: LevelDef[];
  levelCounts: Record<string, number>;
  levelOnly: string | null;
  onLevelOnly: (id: string | null) => void;
  /** The level id of unclaimed code with no tests. */
  looseId: string;
  /** The active lens's own controls (the base or the history window), after the picker. */
  children?: JSX.Element;
  /** Controls at the row's right end, which never move. */
  end?: JSX.Element;
}) {
  const [open, setOpen] = createSignal(false);
  const def = (id: Lens) => LENSES.find((l) => l.id === id)!;
  const active = () => def(props.lens);

  const countText = (id: Lens) => {
    const c = props.count(id);
    // Every width keeps the unit: a bare number reads as "0 tests" (#548).
    if (c === "reading") return "…";
    if (c === "n/a") return "n/a";
    if (c === "select" || c === "few") return "–";
    const files = id === "together" ? props.togetherLoose : 0;
    return files ? `${counted(c, def(id).unit)} · ${files} unclaimed` : counted(c, def(id).unit);
  };
  /** The lens's count as a sentence, or why there is none: the picker's screen-reader name. */
  const says = (id: Lens) => {
    const c = props.count(id);
    const l = def(id);
    if (id === "layer" && !props.layers) return `Layer: n/a. ${NO_LAYERS}`;
    if (id === "weak" && typeof c === "number" && props.loose) return `${l.says(c)}. ${fmt(props.loose.files)} unclaimed ${filesWord(props.loose.files)} (${fmt(props.loose.loc)} LOC) have no linked tests`;
    if (typeof c === "number") return l.says(c);
    if (c === "reading") return `${l.label}: reading`;
    if (c === "select") return `${l.label}: select a capability to count the capabilities that change with it`;
    if (c === "few") return `${l.label}: too little history for the selection`;
    return `${l.label}: no data for this repo. Pick it to see why`;
  };

  const pick = (id: Lens) => {
    props.onLens(id);
    setOpen(false);
  };
  /** Arrow keys walk the lenses; the menu opens on the active one. */
  const onMenuKey = (e: KeyboardEvent) => {
    // Escape closes the menu only: the map keeps its selection (the view's own Escape skips a handled key).
    if (e.key === "Escape") e.preventDefault();
    const rows = [...(e.currentTarget as HTMLElement).querySelectorAll<HTMLButtonElement>("[data-cap-lens-option]")];
    const at = rows.indexOf(document.activeElement as HTMLButtonElement);
    const to = e.key === "ArrowDown" ? at + 1 : e.key === "ArrowUp" ? at - 1 : e.key === "Home" ? 0 : e.key === "End" ? rows.length - 1 : null;
    if (to === null) return;
    e.preventDefault();
    rows[(to + rows.length) % rows.length]?.focus();
  };
  const focusActive = (el: HTMLElement) => {
    // The popover shows its content after a microtask; focus once it can take focus.
    setTimeout(() => el.querySelector<HTMLButtonElement>('[aria-checked="true"]')?.focus(), 0);
  };

  return (
    <div ref={props.ref} class="cap-lens-strip" data-cap-lens={props.lens} data-cap-lens-strip>
      <Popover
        isOpen={open()}
        onOpenChange={setOpen}
        placement="bottom-start"
        trigger={(t) => (
          <button
            ref={t.ref}
            type="button"
            class="cap-lens-pick"
            classList={{ "cap-lens-pick-compact": props.compact }}
            aria-haspopup="menu"
            aria-expanded={open()}
            aria-label={`Color by ${active().label}. ${says(props.lens)}`}
            onClick={(e) => t.onClick(e)}
            data-cap-lens-picker
          >
            <Show when={!props.compact}>
              <span class="cap-lens-pick-pre">Color</span>
            </Show>
            <i style={{ background: props.hue }} aria-hidden="true" />
            <span class="cap-lens-pick-name">{active().label}</span>
            <span class="cap-lens-pick-count" data-cap-lens-active-count>
              {countText(props.lens)}
            </span>
            <ChevronDown size={13} class="cap-lens-pick-chev" aria-hidden="true" />
          </button>
        )}
      >
        <div class="plc-floating cap-lens-menu" role="menu" aria-label="Color the map by" onKeyDown={onMenuKey} ref={focusActive} data-cap-lens-menu>
          <For each={LENS_GROUPS}>
            {(g) => (
              <div class="cap-lens-group" role="group" aria-label={g.title}>
                <div class="cap-lens-group-title">{g.title}</div>
                <For each={g.lenses}>
                  {(id) => (
                    <button type="button" role="menuitemradio" aria-checked={props.lens === id} class="cap-lens-row" onClick={() => pick(id)} data-cap-lens-option={id}>
                      <span class="cap-lens-row-check" aria-hidden="true">
                        <Show when={props.lens === id}>
                          <Check size={13} />
                        </Show>
                      </span>
                      <span class="cap-lens-row-name">{def(id).label}</span>
                      <span class="cap-lens-row-count" data-cap-lens-count>
                        {countText(id)}
                      </span>
                      <span class="cap-lens-row-about">
                        {id === "layer" && !props.layers ? NO_LAYERS : `${def(id).shows()} ${def(id).use}`}
                      </span>
                      <Show when={id === "layer" && props.layers}>
                        {(ls) => (
                          <span class="cap-lens-row-layers" data-cap-lens-layers>
                            <For each={ls()}>
                              {(l) => (
                                <span>
                                  <i style={{ background: l.mark }} aria-hidden="true" />
                                  {l.label}
                                </span>
                              )}
                            </For>
                          </span>
                        )}
                      </Show>
                    </button>
                  )}
                </For>
              </div>
            )}
          </For>
          <p class="cap-lens-menu-foot">Each lens colors only the tiles that answer its question; the rest stay gray. Click a color in the key to show only those tiles.</p>
        </div>
      </Popover>
      {props.children}
      <Show
        when={!props.note && !props.reachFile}
        fallback={
          <Show
            when={!props.note}
            fallback={
              <span class="cap-lens-note" data-cap-lens-note>
                {props.note}
              </span>
            }
          >
            <button type="button" class="cap-weak" aria-pressed="true" title="Count the whole capability" onClick={() => props.onWholeCapability()} data-cap-reach-file>
              Importers of {props.reachFile} only ×
            </button>
          </Show>
        }
      >
        <div class="flex shrink-0 items-center gap-1" role="group" aria-label="Show one color">
          <For each={props.legend}>
            {(l) => (
              <button
                type="button"
                class="cap-weak"
                disabled={!props.levelCounts[l.id]}
                aria-pressed={props.levelOnly === l.id}
                title={l.hint}
                aria-label={`${l.label}: ${props.levelCounts[l.id] ?? 0}`}
                data-cap-level={l.id}
                onClick={() => props.onLevelOnly(props.levelOnly === l.id ? null : l.id)}
              >
                <i style={{ background: l.mark }} aria-hidden="true" />
                {/* The count first, then what it counts, in every width: a dot and a bare number read as "0 tests". */}
                <span class="tabular-nums">{props.levelCounts[l.id] ?? 0}</span>
                <span class="opacity-80">{props.compact ? l.short : l.label.toLowerCase()}</span>
              </button>
            )}
          </For>
          <Show when={props.lens === "weak" && props.loose}>
            {(l) => (
              <button
                type="button"
                class="cap-weak"
                aria-pressed={props.levelOnly === props.looseId}
                title={`No linked tests: ${fmt(l().loc)} LOC in ${fmt(l().files)} ${filesWord(l().files)} that no capability claims`}
                aria-label={`Unclaimed code with no linked tests: ${fmt(l().loc)} LOC in ${fmt(l().files)} ${filesWord(l().files)}`}
                data-cap-level={props.looseId}
                onClick={() => props.onLevelOnly(props.levelOnly === props.looseId ? null : props.looseId)}
              >
                <i class="cap-loose-mark" aria-hidden="true" />
                <span class="tabular-nums">{fmt(l().files)}</span>
                <span class="opacity-80">unclaimed · {fmt(l().loc)} LOC</span>
              </button>
            )}
          </Show>
        </div>
        {/* What the colors mean, in the space left; it gives way first when the row is tight. */}
        <span class="cap-lens-says" data-cap-lens-says>
          {active().shows()}
        </span>
      </Show>
      <span class="cap-lens-end">{props.end}</span>
    </div>
  );
}

export const LENS_BAR_CSS = `
.cap-lens-strip { display: flex; flex: none; align-items: center; gap: 6px; height: 34px; padding: 0 8px; border-bottom: 1px solid var(--plc-divider); background: var(--plc-surface); overflow: hidden; }
.cap-lens-pick { display: inline-flex; flex: none; align-items: center; gap: 6px; width: 232px; height: 26px; padding: 0 6px 0 8px; border: 1px solid var(--plc-border); border-radius: 6px; background: var(--plc-surface); font-size: 12px; color: var(--plc-on-surface); white-space: nowrap; transition: background-color 120ms ease; }
.cap-lens-pick-compact { width: 184px; }
.cap-lens-pick i { flex: none; width: 8px; height: 8px; border-radius: 2px; }
.cap-lens-pick-pre { flex: none; color: var(--plc-on-subtle); }
.cap-lens-pick-name { flex: none; font-weight: 500; }
.cap-lens-pick-count { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; text-align: left; font-size: 11px; font-variant-numeric: tabular-nums; color: var(--plc-on-subtle); }
.cap-lens-pick-chev { flex: none; margin-left: auto; color: var(--plc-on-subtle); }
@media (hover: hover) { .cap-lens-pick:hover { background: var(--plc-surface-hover); } }
.cap-lens-pick:active { background: var(--plc-surface-pressed); }
.cap-lens-pick[aria-expanded="true"] { background: var(--plc-surface-selected); }
.cap-lens-pick:focus-visible { outline: 2px solid var(--plc-border-focus); outline-offset: 1px; }
.cap-lens-says { min-width: 0; flex: 1 1 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: 12px; color: var(--plc-on-subtle); }
.cap-lens-end { display: inline-flex; flex: none; align-items: center; gap: 4px; margin-left: auto; }
.cap-lens-menu { width: 440px; max-height: min(680px, calc(100vh - 132px)); overflow-y: auto; padding: 6px; border-radius: 8px; font-size: 12px; }
.cap-lens-group + .cap-lens-group { margin-top: 4px; padding-top: 4px; border-top: 1px solid var(--plc-divider); }
.cap-lens-group-title { padding: 4px 8px 2px 28px; font-size: 11px; font-weight: 600; color: var(--plc-on-subtle); }
.cap-lens-row { display: grid; grid-template-columns: 14px minmax(0, 1fr) auto; column-gap: 6px; row-gap: 1px; width: 100%; padding: 3px 8px; border-radius: 6px; text-align: left; color: var(--plc-on-surface); cursor: pointer; }
@media (hover: hover) { .cap-lens-row:hover { background: var(--plc-surface-hover); } }
.cap-lens-row:active { background: var(--plc-surface-pressed); }
.cap-lens-row[aria-checked="true"] { background: var(--plc-surface-selected); }
.cap-lens-row:focus-visible { outline: 2px solid var(--plc-border-focus); outline-offset: -2px; }
.cap-lens-row-check { display: grid; place-items: center; height: 18px; color: var(--plc-accent); }
.cap-lens-row-name { font-weight: 500; line-height: 18px; }
.cap-lens-row-count { font-size: 11px; line-height: 18px; font-variant-numeric: tabular-nums; color: var(--plc-on-subtle); }
.cap-lens-row-about, .cap-lens-row-layers { grid-column: 2 / 4; font-size: 11.5px; line-height: 1.4; color: var(--plc-on-subtle); text-wrap: pretty; }
.cap-lens-row-layers { display: flex; flex-wrap: wrap; gap: 2px 10px; margin-top: 2px; color: var(--plc-on-muted); }
.cap-lens-row-layers span { display: inline-flex; align-items: center; gap: 4px; }
.cap-lens-row-layers i { width: 8px; height: 8px; border-radius: 2px; }
.cap-lens-menu-foot { margin: 4px 0 0; padding: 6px 8px 2px 28px; border-top: 1px solid var(--plc-divider); font-size: 11px; line-height: 1.4; color: var(--plc-on-subtle); }
`;
