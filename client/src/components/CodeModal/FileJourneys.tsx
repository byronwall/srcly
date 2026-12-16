import { For, Show, createResource } from "solid-js";
import { go, location } from "../../navigation/store";
import { fetchJourneyFiles, type FileJourney } from "../../viz/journeys/model";

// "In journeys": the user flow map surfaces that link this file, so a change here says which maps to review.
// Absent when no map links the file. One request per repo, reused for 30 s across files.

const cache = new Map<string, { at: number; files: Promise<Record<string, FileJourney[]>> }>();
function journeysFor(repo: string) {
  const hit = cache.get(repo);
  if (hit && Date.now() - hit.at < 30_000) return hit.files;
  const files = fetchJourneyFiles(repo)
    .then((r) => r.files)
    .catch(() => ({}) as Record<string, FileJourney[]>);
  cache.set(repo, { at: Date.now(), files });
  return files;
}

export function FileJourneys(props: { path: string }) {
  const rel = () => {
    const repo = location().repo.replace(/[\\/]+$/, "");
    return repo && props.path.startsWith(`${repo}/`) ? { repo, rel: props.path.slice(repo.length + 1) } : null;
  };
  const [entries] = createResource(rel, async (k) => (await journeysFor(k.repo))[k.rel] ?? []);
  const open = (e: FileJourney) =>
    go({ view: "journeys", jmap: e.map, jsurf: e.surface, jscen: undefined, jpath: undefined, jstep: undefined, jmode: undefined });
  return (
    <Show when={entries()?.length}>
      <section class="mt-4 border-t border-[var(--plc-divider)] pt-2.5" aria-label="In journeys" data-file-journeys>
        <h3 class="mb-1.5 pl-1.5 text-[11px] font-semibold uppercase tracking-wide text-[var(--plc-on-subtle)]">In journeys</h3>
        <ol class="flex flex-col">
          <For each={entries()}>
            {(e) => (
              <li>
                <button
                  type="button"
                  class="w-full cursor-pointer rounded px-1.5 py-1 text-left outline-none hover:bg-[var(--plc-surface-hover)] active:bg-[var(--plc-surface-pressed)]"
                  title={`Open ${e.surface_title} in ${e.map}`}
                  onClick={() => open(e)}
                  data-file-journey={`${e.map}#${e.surface}`}
                >
                  <div class="truncate text-[12px] text-[var(--plc-on-surface)]">{e.surface_title}</div>
                  <div class="flex items-baseline gap-2 text-[11px] text-[var(--plc-on-subtle)]">
                    <span class="min-w-0 truncate">{e.map_title}</span>
                    <span class="ml-auto shrink-0">
                      {e.state === "changed" ? (
                        <span class="font-semibold text-[var(--plc-warning)]">changed since stamp</span>
                      ) : e.steps ? (
                        `${e.steps} scenario ${e.steps === 1 ? "step" : "steps"}`
                      ) : (
                        ""
                      )}
                    </span>
                  </div>
                </button>
              </li>
            )}
          </For>
        </ol>
      </section>
    </Show>
  );
}
