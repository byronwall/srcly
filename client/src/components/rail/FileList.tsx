import { For, Show, createEffect, createMemo, createSignal, type JSX } from "solid-js";
import { ChevronRight } from "lucide-solid";

const fmt = (n: number) => Math.round(n).toLocaleString("en-US");

export type FileItem = {
  path: string;
  loc?: number;
  /** A file to start reading from: listed first in its folder, with a quiet mark. */
  start?: boolean;
  /** The file is missing, or a name it narrows to does not resolve. */
  bad?: boolean;
  /** Opens at this line (the first `only:` name). */
  line?: number;
  /** A short note beside the size, such as the lines a diff changed. */
  badge?: string;
  /** A neutral value beside the size, such as the map's color metric. */
  note?: string;
  /** One line on what the file does: its own docstring or header comment. */
  description?: string;
  /** The description is an agent's summary, not the file's own words; `stale` when the file changed since. */
  generated?: "current" | "stale";
  /** Rows under the file: its `only:` names or its tests. */
  below?: JSX.Element;
};

type Group = { dir: string; loc: number; files: FileItem[] };

/** The folder part of a path, without the trailing slash ("" for a file at the root). */
const dirOf = (path: string) => path.slice(0, Math.max(0, path.lastIndexOf("/")));
const nameOf = (path: string) => path.slice(path.lastIndexOf("/") + 1);

/** The longest folder every path sits in. */
export function commonDir(paths: string[]): string {
  if (!paths.length) return "";
  let parts = dirOf(paths[0]).split("/");
  for (const p of paths.slice(1)) {
    const q = dirOf(p).split("/");
    let i = 0;
    while (i < parts.length && i < q.length && parts[i] === q[i]) i++;
    parts = parts.slice(0, i);
  }
  return parts.filter(Boolean).join("/");
}

/** Group files by folder under `base`: the biggest folder first, its own files before its subfolders' rows. */
export function groupFiles(files: FileItem[], base: string): Group[] {
  const groups = new Map<string, Group>();
  for (const f of files) {
    const rel = base ? f.path.slice(base.length + 1) : f.path;
    const dir = dirOf(rel);
    const g = groups.get(dir) ?? { dir, loc: 0, files: [] };
    g.loc += f.loc ?? 0;
    g.files.push(f);
    groups.set(dir, g);
  }
  // Starting files lead; then files with a note (changed under the Changed lens), then the biggest.
  const byStart = (a: FileItem, b: FileItem) => Number(!!b.start) - Number(!!a.start) || Number(!!b.badge) - Number(!!a.badge) || (b.loc ?? 0) - (a.loc ?? 0);
  // Files right in the base folder lead; then folders by size, and by path when sizes are unknown.
  return [...groups.values()]
    .map((g) => ({ ...g, files: [...g.files].sort(byStart) }))
    .sort((a, b) => Number(!!b.files[0]?.start) - Number(!!a.files[0]?.start) || Number(a.dir !== "") - Number(b.dir !== "") || b.loc - a.loc || a.dir.localeCompare(b.dir));
}

/** A file name that may wrap only after `.`, `-` or `_`, never inside a word. */
function Name(props: { name: string }) {
  const parts = () => props.name.split(/(?<=[.\-_])/);
  return <For each={parts()}>{(p, i) => <>{i() ? <wbr /> : null}{p}</>}</For>;
}

/**
 * Files grouped by folder, each folder named once: a shared base line (`base`, or the folder every
 * file sits in), then a muted header per subfolder and bare file names under it. Long folders show
 * `limit` files and a row that shows the rest in place.
 */
export default function FileList(props: {
  files: FileItem[];
  /** The folder to name once at the top; default: the folder every file sits in. */
  base?: string;
  /** Hide the base line (the title already names it). */
  hideBase?: boolean;
  limit?: number;
  /** A file picked on the map: marked here, scrolled into view, and never hidden behind "N more". */
  current?: string | null;
  onOpen: (path: string, line?: number) => void;
  /** Rows select: a click picks the file (`current`), a double-click or ⌘/Ctrl-click opens it, and so does the picked row's "open". */
  onSelect?: (path: string) => void;
  /** The pointer is over a file's row (`null` when it leaves): views link it to their own marks. */
  onHover?: (path: string | null) => void;
}) {
  const base = createMemo(() => props.base ?? commonDir(props.files.map((f) => f.path)));
  const groups = createMemo(() => groupFiles(props.files, base()));
  const showLoc = () => props.files.some((f) => f.loc !== undefined);
  return (
    <div class="rail-files" data-file-list>
      <Show when={base() && !props.hideBase}>
        <div class="rail-files-base" data-file-list-base>
          {base()}/
        </div>
      </Show>
      <For each={groups()}>
        {(g) => {
          const [open, setOpen] = createSignal(false);
          const cut = () => {
            if (!props.limit || open() || g.files.length <= props.limit + 1) return g.files.length;
            const at = g.files.findIndex((f) => f.path === props.current);
            return Math.max(props.limit, at + 1);
          };
          return (
            <div class="rail-fgroup" data-file-dir={g.dir}>
              <Show when={g.dir}>
                <div class="rail-fgroup-head">
                  <span class="rail-fgroup-dir">{g.dir}/</span>
                  <Show when={showLoc() && groups().length > 1}>
                    <span class="rail-loc">{fmt(g.loc)}</span>
                  </Show>
                </div>
              </Show>
              <ul class="rail-fgroup-files" classList={{ "rail-fgroup-nested": !!g.dir }}>
                <For each={g.files.slice(0, cut())}>
                  {(f) => (
                    <li
                      class="rail-file"
                      classList={{ "rail-file-bad": !!f.bad, "rail-file-current": props.current === f.path }}
                      ref={(el) => {
                        // Bring a file picked on the map into view in the rail.
                        createEffect(() => props.current === f.path && el.scrollIntoView({ block: "nearest", behavior: "smooth" }));
                      }}
                    >
                      <div class="rail-file-row" onPointerEnter={() => props.onHover?.(f.path)} onPointerLeave={() => props.onHover?.(null)}>
                        <button
                          type="button"
                          class="rail-file-path"
                          aria-pressed={props.onSelect ? props.current === f.path : undefined}
                          onClick={(e) => (!props.onSelect || e.metaKey || e.ctrlKey ? props.onOpen(f.path, f.line) : e.detail < 2 && props.onSelect(f.path))}
                          onDblClick={() => props.onSelect && props.onOpen(f.path, f.line)}
                          data-file={f.path}
                        >
                          <span class="rail-file-name">
                            <Name name={nameOf(f.path)} />
                          </span>
                          <Show when={f.start}>
                            <span class="rail-file-start">start</span>
                          </Show>
                        </button>
                        <span class="flex shrink-0 items-baseline gap-2">
                          <Show when={props.onSelect && props.current === f.path}>
                            <button type="button" class="rail-file-open" onClick={() => props.onOpen(f.path, f.line)} data-file-open={f.path}>
                              open
                            </button>
                          </Show>
                          <Show when={f.note}>
                            <span class="rail-file-note">{f.note}</span>
                          </Show>
                          <Show when={f.badge}>
                            <span class="rail-file-badge" data-file-badge>{f.badge}</span>
                          </Show>
                          <Show when={f.loc !== undefined}>
                            <span class="rail-loc">{fmt(f.loc!)}</span>
                          </Show>
                        </span>
                      </div>
                      <Show when={f.description}>
                        <p class="rail-file-desc" data-file-desc={f.path}>
                          <Show when={f.generated}>
                            <span class="rail-file-gen" classList={{ "rail-file-gen-stale": f.generated === "stale" }} data-file-gen={f.generated}>
                              {f.generated === "stale" ? "generated · may be stale" : "generated"}
                            </span>{" "}
                          </Show>
                          {f.description}
                        </p>
                      </Show>
                      {f.below}
                    </li>
                  )}
                </For>
                <Show when={cut() < g.files.length}>
                  <li>
                    <button type="button" class="rail-more" onClick={() => setOpen(true)}>
                      <ChevronRight size={11} aria-hidden="true" />
                      {g.files.length - cut()} more
                    </button>
                  </li>
                </Show>
              </ul>
            </div>
          );
        }}
      </For>
    </div>
  );
}

export type OutlineRow = { title: string | null; line: number; suite: boolean; depth: number };

/**
 * What a test file tests: its suites, each with its case count (a click lists the cases), and cases
 * outside any suite. A title built with `${...}` is counted, never guessed.
 */
export function TestOutline(props: { rows: OutlineRow[]; onOpen: (line: number) => void }) {
  type Suite = { row: OutlineRow; cases: OutlineRow[] };
  const items = createMemo(() => {
    const out: (Suite | OutlineRow)[] = [];
    const stack: Suite[] = [];
    for (const r of props.rows) {
      while (stack.length && stack.length > r.depth) stack.pop();
      if (r.suite) {
        const s = { row: r, cases: [] };
        // A nested suite is listed flat under the file, with its path in the title.
        out.push(s);
        stack.push(s);
      } else if (stack.length) stack[stack.length - 1].cases.push(r);
      else out.push(r);
    }
    // A suite holding only suites adds nothing: its children carry the cases.
    return out.filter((i) => !("cases" in i) || i.cases.length > 0);
  });
  const caseCount = (cases: OutlineRow[]) => `${cases.length} ${cases.length === 1 ? "test" : "tests"}`;
  return (
    <ul class="rail-outline" data-outline>
      <For each={items()}>
        {(i) =>
          "cases" in i ? (
            <SuiteRow suite={i} count={caseCount(i.cases)} onOpen={props.onOpen} />
          ) : (
            <li>
              <CaseTitle row={i} onOpen={props.onOpen} />
            </li>
          )
        }
      </For>
    </ul>
  );
}

function SuiteRow(props: { suite: { row: OutlineRow; cases: OutlineRow[] }; count: string; onOpen: (line: number) => void }) {
  const [open, setOpen] = createSignal(false);
  return (
    <li>
      <div class="rail-suite">
        <button type="button" class="rail-suite-toggle" aria-expanded={open()} aria-label={open() ? "Hide the tests" : "Show the tests"} onClick={() => setOpen(!open())}>
          <ChevronRight size={11} aria-hidden="true" />
        </button>
        <button type="button" class="rail-test-title rail-suite-title" onClick={() => props.onOpen(props.suite.row.line)}>
          {props.suite.row.title ?? <i>a dynamic name</i>}
        </button>
        <button type="button" class="rail-suite-count" onClick={() => setOpen(!open())}>
          {props.count}
        </button>
      </div>
      <Show when={open()}>
        <ul class="rail-outline rail-outline-cases">
          <For each={props.suite.cases}>
            {(c) => (
              <li>
                <CaseTitle row={c} onOpen={props.onOpen} />
              </li>
            )}
          </For>
        </ul>
      </Show>
    </li>
  );
}

function CaseTitle(props: { row: OutlineRow; onOpen: (line: number) => void }) {
  return (
    <button type="button" class="rail-test-title" classList={{ "rail-test-dynamic": props.row.title === null }} onClick={() => props.onOpen(props.row.line)}>
      {props.row.title ?? "a test with a dynamic name"}
    </button>
  );
}
