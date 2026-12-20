import { createMemo, For, Show, type ComponentProps } from "solid-js";
import { ChevronRight, CornerLeftUp, FolderGit2, ZoomIn } from "lucide-solid";
import FolderMenu from "./FolderMenu";
import { baseName, crumbsFor, hasInspector, parentAt, type View } from "./location";
import { go, location } from "./store";
import { capTrail } from "../viz/capabilities/trail";
import GuideMenu from "../viz/capabilities/GuideMenu";

// MOCKUP (TASK-0190, nav-tabs-top): the old one-row LocationBar is split in three. The repo and its
// menu sit in the top bar beside the view tabs; the path and Up sit in the view's own toolbar row,
// and only in the views a folder path drives.

/** Views whose content follows the folder path. Capabilities keeps its own area trail. */
export const PATH_VIEWS = new Set<View>(["treemap", "graph", "scatter"]);

// Every header control is 28px tall, so the row reads as one line.
const crumbClass =
  "flex h-7 min-w-0 items-center rounded-md px-1.5 transition-colors duration-150 hover:bg-[var(--plc-surface-hover)] hover:text-[var(--plc-on-surface)] active:bg-[var(--plc-surface-pressed)]";

/** The crumbs, Up's target and the visit action, shared by the path row and the Up button. */
function useLocationModel(rootPath: () => string) {
  const caps = () => (location().view === "capabilities" ? capTrail() : null);
  // The treemap and the 2x2 name the selection: the path runs down to it, not only to the zoom.
  const here = () => (hasInspector(location().view) && location().sel !== undefined ? location().sel! : location().at);
  const crumbs = createMemo(() => {
    const t = caps();
    const top = crumbsFor(here(), baseName(rootPath()))[0];
    if (!t) return crumbsFor(here(), baseName(rootPath()));
    return [{ ...top, label: "All areas" }, ...t.crumbs.map((c) => ({ label: c.title, at: c.id }))];
  });
  const root = () => crumbs()[0];
  const path = () => crumbs().slice(1);
  const visit = (at: string | null) => {
    const t = caps();
    if (t) t.go(at);
    else go({ at: at ?? root().at });
  };
  const isZoom = (at: string) => !caps() && hasInspector(location().view) && at !== "" && at === location().at;
  const up = (): { label: string; at: string | null } | null => {
    if (caps()) return path().length ? { label: path().length > 1 ? path()[path().length - 2].label : root().label, at: path().length > 1 ? path()[path().length - 2].at : null } : null;
    const at = location().at;
    if (!at) return null;
    const parent = parentAt(at) ?? "";
    return { label: parent ? baseName(parent.split("#").pop()!.split("::").pop()!) : root().label, at: parent || null };
  };
  return { caps, crumbs, root, path, visit, isZoom, up };
}

/** Top bar: which codebase. One fixed icon, the name, and the menu that switches or rescans it. */
export function RepoMenu(props: { rootPath: string; menu: Omit<ComponentProps<typeof FolderMenu>, "path"> }) {
  return (
    <div class="flex min-w-0 shrink items-center gap-1.5 text-[14px]" data-repo-menu>
      <FolderGit2 size={15} class="shrink-0 text-[var(--plc-on-subtle)]" aria-hidden="true" />
      <span class="max-w-[14rem] truncate font-medium text-[var(--plc-on-surface)]" title={props.rootPath}>
        {baseName(props.rootPath)}
      </span>
      <span class="-ml-1 flex shrink-0">
        <FolderMenu path={props.rootPath} {...props.menu} />
      </span>
    </div>
  );
}

/** The view toolbar's left end: the folder path (or Capabilities' area trail). */
export function PathCrumbs(props: { rootPath: string }) {
  const m = useLocationModel(() => props.rootPath);
  return (
    <nav aria-label="Location" class="flex min-w-0 shrink items-center overflow-hidden pr-1 text-[14px]" data-path-row>
      <button
        type="button"
        class={`${crumbClass} max-w-[12rem] shrink-[4] gap-1.5 font-medium text-[var(--plc-on-surface)]`}
        aria-current={m.path().length === 0 ? "location" : undefined}
        title={m.caps() ? "Show every capability area" : `${props.rootPath}\nBack to the top level`}
        onClick={() => m.visit(null)}
        data-crumb-root
      >
        <Show when={!m.caps()}>
          <FolderGit2 size={14} class="shrink-0 text-[var(--plc-on-subtle)]" aria-hidden="true" />
        </Show>
        <span class="truncate">{m.root().label}</span>
      </button>
      <For each={m.path()}>
        {(crumb, i) => (
          <>
            <ChevronRight size={14} class="shrink-0 text-[var(--plc-on-disabled)]" aria-hidden="true" />
            <Show
              when={i() < m.path().length - 1}
              fallback={
                <span aria-current="location" data-crumb={crumb.at} class="min-w-[4rem] max-w-[20rem] shrink truncate px-1.5 font-semibold text-[var(--plc-on-surface)]">
                  <Show when={m.isZoom(crumb.at)}>
                    <ZoomIn size={12} class="mr-1 inline shrink-0 text-[var(--plc-accent)]" aria-hidden="true" />
                  </Show>
                  {crumb.label}
                </span>
              }
            >
              <button
                type="button"
                class={`${crumbClass} min-w-[2.75rem] max-w-[12rem] shrink-[8] text-[var(--plc-on-muted)]`}
                title={m.caps() ? undefined : crumb.at}
                onClick={() => m.visit(crumb.at)}
                data-crumb={crumb.at}
              >
                <Show when={m.isZoom(crumb.at)}>
                  <ZoomIn size={12} class="mr-1 shrink-0 text-[var(--plc-accent)]" aria-hidden="true" />
                </Show>
                <span class="truncate">{crumb.label}</span>
              </button>
            </Show>
          </>
        )}
      </For>
      <Show when={m.caps()?.guides?.length && m.caps()!.pickGuide}>
        <span class="flex shrink-0">
          <GuideMenu guides={m.caps()!.guides!} current={m.caps()!.guide ?? null} pick={m.caps()!.pickGuide!} />
        </span>
      </Show>
    </nav>
  );
}

/** The view toolbar's right end: up one level, with where it goes in the label. Fixed width. */
export function UpButton(props: { rootPath: string }) {
  const m = useLocationModel(() => props.rootPath);
  return (
    <button
      type="button"
      class={`${crumbClass} w-[8.5rem] shrink-0 justify-start gap-1.5 text-[13px] text-[var(--plc-on-muted)] disabled:opacity-45 disabled:hover:bg-transparent`}
      disabled={!m.up()}
      aria-label={m.up() ? `Up to ${m.up()!.label}` : "At the top level"}
      title={m.up() ? `Up to ${m.up()!.label} (Esc)` : "At the top level"}
      onClick={() => {
        const u = m.up();
        if (u) m.visit(u.at);
      }}
      data-crumb-up
    >
      <CornerLeftUp size={14} class="shrink-0" aria-hidden="true" />
      <span class="truncate">{m.up() ? `Up: ${m.up()!.label}` : "Top level"}</span>
    </button>
  );
}
