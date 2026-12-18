import { createMemo, For, Show, type ComponentProps } from "solid-js";
import { ChevronRight, CornerLeftUp, FolderGit2, House, ZoomIn } from "lucide-solid";
import FolderMenu from "./FolderMenu";
import { baseName, crumbsFor, hasInspector, parentAt } from "./location";
import { go, location } from "./store";
import { capTrail } from "../viz/capabilities/trail";
import GuideMenu from "../viz/capabilities/GuideMenu";

// Every header control is 28px tall, so the row reads as one line.
const crumbClass =
  "flex h-7 min-w-0 items-center rounded-md px-1.5 transition-colors duration-150 hover:bg-[var(--plc-surface-hover)] hover:text-[var(--plc-on-surface)] active:bg-[var(--plc-surface-pressed)]";

/**
 * Where you are, read left to right: the analyzed folder (its menu switches
 * or rescans it), then the path inside it. One breadcrumb for every view: on Capabilities, the
 * path is the area chain down to the selected capability, since a folder means nothing there.
 */
export default function LocationBar(props: {
  rootPath: string;
  menu: Omit<ComponentProps<typeof FolderMenu>, "path">;
}) {
  const caps = () => (location().view === "capabilities" ? capTrail() : null);
  // The treemap and the 2x2 name the selection, like Capabilities: the path runs down to it, not only to the zoom.
  const here = () => (hasInspector(location().view) && location().sel !== undefined ? location().sel! : location().at);
  const crumbs = createMemo(() => {
    const t = caps();
    const top = crumbsFor(here(), baseName(props.rootPath))[0];
    if (!t) return crumbsFor(here(), baseName(props.rootPath));
    return [top, ...t.crumbs.map((c) => ({ label: c.title, at: c.id }))];
  });
  const root = () => crumbs()[0];
  const path = () => crumbs().slice(1);
  /** A crumb's target: a folder `at`, or on Capabilities an area ID (null: every area). */
  const visit = (at: string | null) => {
    const t = caps();
    if (t) t.go(at);
    else go({ at: at ?? root().at });
  };
  /** The map's zoom, marked in the trail: the selection can sit deeper than the zoom. */
  const isZoom = (at: string) => !caps() && hasInspector(location().view) && at !== "" && at === location().at;
  /** Zoomed or drilled in below the top level. */
  const below = () => (caps() ? path().length > 0 : location().at !== "");
  /**
   * One level up: on Capabilities the crumb before the last; elsewhere the zoom's parent (a
   * selection is not a level). Null at the top.
   */
  const up = (): { label: string; at: string | null } | null => {
    if (caps()) return path().length ? { label: path().length > 1 ? path()[path().length - 2].label : root().label, at: path().length > 1 ? path()[path().length - 2].at : null } : null;
    const at = location().at;
    if (!at) return null;
    const parent = parentAt(at) ?? "";
    return { label: parent ? baseName(parent.split("#").pop()!.split("::").pop()!) : root().label, at: parent || null };
  };

  return (
    <nav aria-label="Location" class="-m-[3px] flex min-w-0 flex-1 items-center overflow-hidden p-[3px] text-[14px]">
      {/* Up one level, with no keyboard needed (Escape does the same). */}
      <button
        type="button"
        class={`${crumbClass} w-7 shrink-0 justify-center px-0 text-[var(--plc-on-muted)] disabled:opacity-40 disabled:hover:bg-transparent`}
        disabled={!up()}
        aria-label={up() ? `Up to ${up()!.label}` : "At the top level"}
        title={up() ? `Up to ${up()!.label} (Esc)` : "At the top level"}
        onClick={() => {
          const u = up();
          if (u) visit(u.at);
        }}
        data-crumb-up
      >
        <CornerLeftUp size={15} aria-hidden="true" />
      </button>
      {/* Where Up goes, readable without a hover. Reserved width, so the crumbs do not shift. */}
      <span class="w-[5.5rem] shrink-[6] truncate pr-1.5 text-[12px] text-[var(--plc-on-subtle)]" data-crumb-up-target>
        {up() ? `Up: ${up()!.label}` : "Top level"}
      </span>
      <button
        type="button"
        class={`${crumbClass} min-w-[6rem] max-w-[16rem] shrink-[4] gap-1.5 font-medium text-[var(--plc-on-surface)]`}
        aria-current={path().length === 0 ? "location" : undefined}
        title={caps() ? `${props.rootPath}\nShow every capability area` : `${props.rootPath}\nBack to the top level`}
        onClick={() => visit(null)}
        data-crumb-root
      >
        {/* Below the top, the root reads as the way home. */}
        <Show when={below()} fallback={<FolderGit2 size={15} class="shrink-0 text-[var(--plc-on-subtle)]" aria-hidden="true" />}>
          <House size={15} class="shrink-0 text-[var(--plc-accent)]" aria-hidden="true" />
        </Show>
        <span class="truncate">{root().label}</span>
      </button>
      <span class="flex shrink-0">
        <FolderMenu path={props.rootPath} {...props.menu} />
      </span>
      <For each={path()}>
        {(crumb, i) => (
          <>
            <ChevronRight size={14} class="shrink-0 text-[var(--plc-on-disabled)]" aria-hidden="true" />
            <Show
              when={i() < path().length - 1}
              fallback={
                <span aria-current="location" data-crumb={crumb.at} class="min-w-[5rem] max-w-[24rem] shrink truncate px-1.5 font-semibold text-[var(--plc-on-surface)]">
                  <Show when={isZoom(crumb.at)}>
                    <ZoomIn size={12} class="mr-1 inline shrink-0 text-[var(--plc-accent)]" aria-hidden="true" />
                  </Show>
                  {crumb.label}
                </span>
              }
            >
              {/* Middle crumbs give way first, then the folder name, then the current place. */}
              <button
                type="button"
                class={`${crumbClass} min-w-[2.75rem] max-w-[14rem] shrink-[8] text-[var(--plc-on-muted)]`}
                title={caps() ? undefined : crumb.at}
                onClick={() => visit(crumb.at)}
                data-crumb={crumb.at}
              >
                <Show when={isZoom(crumb.at)}>
                  <ZoomIn size={12} class="mr-1 shrink-0 text-[var(--plc-accent)]" aria-hidden="true" />
                </Show>
                <span class="truncate">{crumb.label}</span>
              </button>
            </Show>
          </>
        )}
      </For>
      <Show when={caps()?.guides?.length && caps()!.pickGuide}>
        <span class="flex shrink-0">
          <GuideMenu guides={caps()!.guides!} current={caps()!.guide ?? null} pick={caps()!.pickGuide!} />
        </span>
      </Show>
    </nav>
  );
}
