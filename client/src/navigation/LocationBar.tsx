import { createMemo, For, Show, type ComponentProps } from "solid-js";
import { ChevronRight, CornerLeftUp, FolderGit2, ZoomIn } from "lucide-solid";
import FolderMenu from "./FolderMenu";
import { baseName, crumbsFor, hasInspector, parentAt, type View } from "./location";
import { go, location } from "./store";
import { capTrail } from "../viz/capabilities/trail";
import GuideMenu from "../viz/capabilities/GuideMenu";

/** Views a folder path drives. Capabilities has its own trail (its areas); the other views have no path. */
const PATH_VIEWS = new Set<View>(["treemap", "graph", "scatter"]);

/** Whether the view on screen shows a path: a folder view, or Capabilities once its map is read. */
export const pathShown = () =>
  PATH_VIEWS.has(location().view) || (location().view === "capabilities" && capTrail() !== null);

// Every header control is 28px tall, so the row reads as one line.
const crumbClass =
  "flex h-7 min-w-0 items-center rounded-md px-1.5 transition-colors duration-150 hover:bg-[var(--plc-surface-hover)] hover:text-[var(--plc-on-surface)] active:bg-[var(--plc-surface-pressed)]";

/**
 * The path for the view on screen, or null when the view has none: the folder path down to the
 * treemap selection, or on Capabilities the area chain down to the selected capability.
 */
function usePath(rootPath: () => string) {
  const caps = () => (location().view === "capabilities" ? capTrail() : null);
  // The treemap and the 2x2 name the selection: the path runs down to it, not only to the zoom.
  const here = () => (hasInspector(location().view) && location().sel !== undefined ? location().sel! : location().at);
  const crumbs = createMemo(() => {
    const t = caps();
    return t ? t.crumbs.map((c) => ({ label: c.title, at: c.id })) : crumbsFor(here(), baseName(rootPath()));
  });
  const visit = (at: string) => {
    const t = caps();
    if (t) t.go(at);
    else go({ at });
  };
  /** One level up: on Capabilities the crumb before the last; elsewhere the zoom's parent (a selection is not a level). */
  const up = (): { label: string; at: string } | null => {
    const cs = crumbs();
    if (caps()) return cs.length > 1 ? cs[cs.length - 2] : null;
    const at = location().at;
    if (!at) return null;
    const parent = parentAt(at) ?? "";
    return { label: parent ? baseName(parent.split("#").pop()!.split("::").pop()!) : cs[0].label, at: parent };
  };
  return { caps, crumbs, visit, up };
}

/** The top row's left end: which codebase, with one fixed icon and the menu that switches or rescans it. */
export function RepoMenu(props: { rootPath: string; menu: Omit<ComponentProps<typeof FolderMenu>, "path"> }) {
  return (
    <div class="flex min-w-0 shrink items-center gap-1.5 text-[14px]">
      <FolderGit2 size={15} class="shrink-0 text-[var(--plc-on-subtle)]" aria-hidden="true" />
      <span class="max-w-[14rem] truncate font-medium text-[var(--plc-on-surface)]" title={props.rootPath} data-repo-name>
        {baseName(props.rootPath)}
      </span>
      <span class="-ml-1 flex shrink-0">
        <FolderMenu path={props.rootPath} {...props.menu} />
      </span>
    </div>
  );
}

/**
 * The view toolbar's left end: where you are, read left to right. In Treemap, Graph and 2x2 the repo
 * (the same fixed icon as the top row) then the folders down to the selection; on Capabilities the
 * areas, then its guide picker. Nothing in the other views.
 */
export function PathCrumbs(props: { rootPath: string }) {
  const p = usePath(() => props.rootPath);
  /** The map's zoom, marked in the trail: the selection can sit deeper than the zoom. */
  const isZoom = (at: string) => !p.caps() && hasInspector(location().view) && at !== "" && at === location().at;
  const last = () => p.crumbs().length - 1;
  return (
    <Show when={pathShown()}>
      <nav aria-label="Location" class="-my-[3px] flex min-w-0 shrink items-center overflow-hidden py-[3px] pr-1 text-[14px]">
        <For each={p.crumbs()}>
          {(crumb, i) => (
            <>
              <Show when={i() > 0}>
                <ChevronRight size={14} class="shrink-0 text-[var(--plc-on-disabled)]" aria-hidden="true" />
              </Show>
              <Show
                when={i() < last()}
                fallback={
                  <span
                    aria-current="location"
                    data-crumb={crumb.at}
                    data-crumb-root={i() === 0 && !p.caps() ? "" : undefined}
                    class="flex min-w-[4rem] max-w-[20rem] shrink items-center gap-1.5 truncate px-1.5 font-semibold text-[var(--plc-on-surface)]"
                  >
                    <Show when={i() === 0 && !p.caps()}>
                      <FolderGit2 size={14} class="shrink-0 text-[var(--plc-on-subtle)]" aria-hidden="true" />
                    </Show>
                    <Show when={isZoom(crumb.at)}>
                      <ZoomIn size={12} class="shrink-0 text-[var(--plc-accent)]" aria-hidden="true" />
                    </Show>
                    <span class="truncate">{crumb.label}</span>
                  </span>
                }
              >
                {/* Middle crumbs give way first, then the root, then the current place. */}
                <button
                  type="button"
                  class={`${crumbClass} min-w-[2.75rem] max-w-[12rem] gap-1.5 text-[var(--plc-on-muted)]`}
                  classList={{ "shrink-[8]": i() > 0, "shrink-[4]": i() === 0 }}
                  title={p.caps() ? undefined : i() === 0 ? `${props.rootPath}\nBack to the top level` : crumb.at}
                  onClick={() => p.visit(crumb.at)}
                  data-crumb={crumb.at}
                  data-crumb-root={i() === 0 && !p.caps() ? "" : undefined}
                >
                  <Show when={i() === 0 && !p.caps()}>
                    <FolderGit2 size={14} class="shrink-0 text-[var(--plc-on-subtle)]" aria-hidden="true" />
                  </Show>
                  <Show when={isZoom(crumb.at)}>
                    <ZoomIn size={12} class="shrink-0 text-[var(--plc-accent)]" aria-hidden="true" />
                  </Show>
                  <span class="truncate">{crumb.label}</span>
                </button>
              </Show>
            </>
          )}
        </For>
        <Show when={p.caps()?.guides?.length && p.caps()!.pickGuide}>
          <span class="flex shrink-0">
            <GuideMenu guides={p.caps()!.guides!} current={p.caps()!.guide ?? null} pick={p.caps()!.pickGuide!} />
          </span>
        </Show>
      </nav>
    </Show>
  );
}

/** The view toolbar's right end, wherever the path shows: up one level, naming where it goes. Escape does the same. */
export function UpButton(props: { rootPath: string }) {
  const p = usePath(() => props.rootPath);
  return (
    <Show when={pathShown()}>
      <button
        type="button"
        class={`${crumbClass} plc-up shrink-0 gap-1.5 text-[13px] text-[var(--plc-on-muted)] disabled:opacity-45 disabled:hover:bg-transparent`}
        disabled={!p.up()}
        aria-label={p.up() ? `Up to ${p.up()!.label}` : "At the top level"}
        title={p.up() ? `Up to ${p.up()!.label} (Esc)` : "At the top level"}
        onClick={() => {
          const u = p.up();
          if (u) p.visit(u.at);
        }}
        data-crumb-up
      >
        <CornerLeftUp size={14} class="shrink-0" aria-hidden="true" />
        <span class="plc-up-label truncate">{p.up() ? `Up: ${p.up()!.label}` : "Top level"}</span>
      </button>
    </Show>
  );
}
