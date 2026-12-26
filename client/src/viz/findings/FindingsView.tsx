import { createEffect, createMemo, createResource, createSignal, For, Match, on, Show, Switch } from "solid-js";
import { ChevronRight, X } from "lucide-solid";
import { useViewEscape } from "../../navigation/escape";
import { baseName, crumbsFor, parentAt } from "../../navigation/location";
import { go, location, replace } from "../../navigation/store";
import { scanStore } from "../../state/scanStore";
import { ViewTools } from "../viewToolbar";
import { DataflowChecks } from "../../components/CodeModal/DataflowChecks";
import { byFolder, cellAt, fetchFindingCounts, fetchFindingRows, filterRows, scopeOf, STAKES, type FindingRow, type FindingsPayload, type RuleEntry, type Stakes } from "./model";

const PAGE = 50;
const nf = new Intl.NumberFormat("en-US");
/** A cell's text: "–" where it reads N/A (never 0), and a star on a count that is only a lower bound. */
const countText = (count: number | null | undefined, status?: string) => (count === null || count === undefined ? "–" : `${nf.format(count)}${status === "ran" ? "" : "*"}`);
const DOT: Record<Stakes, string> = { bug: "var(--plc-error)", dead: "var(--plc-warning)", style: "var(--plc-on-disabled)" };

/**
 * Every finding of the scan's checks in one place, ranked as `srcly findings` ranks them: a rule list grouped by
 * stakes, and the rows with full messages. The file tree or the path over the rows sets the folder (`at`), and
 * Escape steps up one; a row opens the code at its line.
 */
export default function FindingsView(props: { rootPath: string; onOpenAt: (at: string, line?: number) => void }) {
  const scope = () => scopeOf(location().at);
  // The tree's findings status changes when the checks finish: read the rows again then.
  const status = () => (scanStore.data()?.findings as { status?: string } | undefined)?.status;
  const [data, { refetch }] = createResource(
    () => (scanStore.scanId() ? { id: scanStore.scanId()!, at: scope(), status: status() } : null),
    (k) => fetchFindingRows(k.id, k.at),
  );
  const latest = () => data.latest as FindingsPayload | undefined;
  const rule = () => location().frule;
  const stakes = () => location().fstakes as Stakes | undefined;
  const rows = createMemo(() => filterRows(latest()?.rows ?? [], rule(), stakes()));
  // The rows a count holds: those on files the scan skips are listed, named apart, and counted nowhere.
  const skippedRows = createMemo(() => rows().filter((r) => r.outside).length);
  // A picked rule's cells, from the route the Explorer column reads: N/A where the rule did not run, partial where it ran on part.
  const [ruleCounts] = createResource(
    () => (rule() && scanStore.scanId() ? { id: scanStore.scanId()!, rule: rule()!, stakes: stakes() ?? "", status: status() } : null),
    (k) => fetchFindingCounts(k.id, k.rule, k.stakes),
  );
  // No check covered this scope (its cell, the tree's too, is N/A): say why rather than "0 findings".
  const unchecked = () => latest()?.here ?? null;
  // Data flow ran, but no file in this scope is in its program: not a 0.
  const flowUnchecked = () => (latest()?.dataflow.status === "ok" && latest()?.dataflow.here) || null;
  // The picked rule's cell here, else the scope's: why the listed rows are not a clean 0, or only a partial count.
  const ruleCell = () => (rule() && ruleCounts.state === "ready" && ruleCounts() ? cellAt(ruleCounts()!, scope()) : null);
  // A picked level's cell here: the one the Explorer column reads for that level.
  const levelCell = () => (stakes() && latest()?.at === scope() ? latest()!.levels[stakes()!] : undefined);
  // The cell for this pick is not read yet: an empty list is not a clean one.
  const reading = () => (rule() ? ruleCounts.loading : Boolean(stakes()) && !levelCell());
  const listUnchecked = () => {
    if (rule()) return ruleCounts.error ? String(ruleCounts.error.message ?? ruleCounts.error) : ruleCell() && ruleCell()!.n === null ? ruleCounts()!.na[scope()] : null;
    if (!stakes()) return unchecked();
    return levelCell()?.count === null ? levelCell()!.reason : null;
  };
  // Why the list here is only a lower bound: the pick's cell, else the folder's own (a checker failed or was skipped).
  const listPartial = () => {
    if (rule()) return ruleCell()?.partial ?? null;
    if (!stakes()) return latest()?.partial ?? null;
    return levelCell()?.status === "partial" ? levelCell()!.reason : null;
  };
  const [shown, setShown] = createSignal(PAGE);
  createEffect(on([rule, stakes, scope], () => setShown(PAGE), { defer: true }));

  useViewEscape(() => {
    if (location().view === "findings" && scope()) go({ at: parentAt(scope()) ?? "" });
  });

  const pick = (r?: Pick<RuleEntry, "rule" | "stakes">, level?: Stakes) => replace({ frule: r?.rule, fstakes: r?.stakes ?? level, frow: undefined });
  const open = (row: FindingRow, at = row.open) => {
    if (!at) return;
    replace({ frow: String(row.id) });
    props.onOpenAt(at.path, at.line);
  };

  return (
    <div class="flex h-full min-h-0 w-full bg-[var(--plc-surface)]" data-view="findings" data-findings-status={latest()?.status ?? "loading"}>
      <Show when={latest()?.status === "ok"}>
        <ViewTools>
          <div class="flex min-w-0 items-baseline gap-2 whitespace-nowrap px-1 text-[12px] tabular-nums text-[var(--plc-on-muted)]" data-findings-summary>
            <span class="font-semibold text-[var(--plc-on-surface)]" title={unchecked() ?? latest()!.partial ?? undefined} data-findings-total>
              {!latest()!.total && unchecked()
                ? "Not checked here"
                : `${latest()!.partial ? "At least " : ""}${nf.format(latest()!.total ?? 0)} ${latest()!.total === 1 ? "finding" : "findings"}`}
            </span>
            <Show when={latest()!.outside}>
              <span title="Checkers reported these on files the scan skips (git-ignored, or outside this folder): listed below, in no folder's count" data-findings-outside>
                + {nf.format(latest()!.outside)} on skipped files
              </span>
            </Show>
            <Show
              when={latest()!.dataflow.status === "ok" && !flowUnchecked()}
              fallback={<span title={flowUnchecked() ?? latest()!.dataflow.reason}>{flowUnchecked() ? "data flow not analyzed here" : "data flow not checked"}</span>}
            >
              <span data-findings-dataflow-total>+ {nf.format(latest()!.dataflow.total ?? 0)} from data flow</span>
            </Show>
            <Show when={!latest()!.complete}>
              <span
                class="text-[var(--plc-warning)]"
                title={latest()!.not_checked.map((c) => `${c.checker}: ${c.reason}`).join("\n")}
                data-findings-incomplete
              >
                {latest()!.not_checked.length} not checked
              </span>
            </Show>
          </div>
        </ViewTools>
      </Show>
      <Switch>
        <Match when={!latest() && data.error}>
          <Note>{String(data.error?.message ?? data.error)}</Note>
        </Match>
        <Match when={!latest()}>
          <Note>Reading the findings…</Note>
        </Match>
        <Match when={latest()!.status === "running"}>
          <Note>Checks are still running. The findings show here when they finish.</Note>
        </Match>
        <Match when={latest()!.status !== "ok"}>
          <Note>Not checked: {latest()!.reason || "the checks did not run"}.</Note>
        </Match>
        <Match when={latest()}>
          {(d) => (
            <>
              <RuleList data={d()} rule={rule()} stakes={stakes()} onPick={pick} onDataflow={() => void refetch()} flowUnchecked={flowUnchecked()} />
              <section class="min-w-0 flex-1 overflow-y-auto px-4 py-3" aria-label="Findings" data-findings-list>
                <ScopePath rootPath={props.rootPath} at={scope()} />
                <div class="mb-2 flex min-h-6 items-center gap-2 text-[13px] tabular-nums">
                  <span class="font-semibold" data-findings-shown title={listUnchecked() ?? undefined}>
                    {rows().length === 0 && reading()
                      ? "Reading…"
                      : rows().length === skippedRows() && listUnchecked()
                        ? "Not checked"
                        : `${nf.format(rows().length - skippedRows())} ${rows().length - skippedRows() === 1 ? "finding" : "findings"}`}
                  </span>
                  <Show when={skippedRows()}>
                    <span class="text-[var(--plc-on-subtle)]" data-findings-shown-outside>+ {nf.format(skippedRows())} on skipped files</span>
                  </Show>
                  <span class="truncate text-[var(--plc-on-subtle)]">
                    {rule() ? (stakes() ? `${rule()}, ${stakes()}` : rule()) : stakes() ? STAKES.find((s) => s.id === stakes())!.label : "all rules"}
                  </span>
                  <Show when={rule() || stakes()}>
                    <ClearButton label="Show all rules" onClick={() => pick()} data-findings-clear />
                  </Show>
                </div>
                <Show when={rule() || stakes()}>
                  {/* The chips come from these rows' folder, not from `at`, which moves before the next rows load. */}
                  <Where rows={rows()} onPick={(name) => go({ at: d().at ? `${d().at}/${name}` : name })} />
                </Show>
                <Show when={rows().length} fallback={
                    <p class="text-[13px] text-[var(--plc-on-muted)]" data-findings-empty={reading() ? "reading" : listUnchecked() ? "na" : listPartial() ? "partial" : "clean"}>
                      {reading()
                        ? "Reading…"
                        : listUnchecked()
                        ? `Not checked here: ${listUnchecked()}`
                        : listPartial()
                          ? `No findings in the files checked here. ${listPartial()}`
                          : "No findings here."}
                    </p>
                  }
                >
                  <ol class="flex flex-col">
                    <For each={rows().slice(0, shown())}>
                      {(row) => <Row row={row} selected={location().frow === String(row.id)} onOpen={open} />}
                    </For>
                  </ol>
                  <Show when={rows().length > shown()}>
                    <button type="button" class="rail-more mt-1" onClick={() => setShown((n) => n + PAGE)} data-findings-more>
                      Show {Math.min(PAGE, rows().length - shown())} more of {nf.format(rows().length - shown())}
                    </button>
                  </Show>
                </Show>
              </section>
            </>
          )}
        </Match>
      </Switch>
    </div>
  );
}

function ClearButton(props: { label: string; onClick: () => void; "data-findings-clear"?: boolean; "data-findings-clear-path"?: boolean }) {
  return (
    <button
      type="button"
      class="flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded text-[var(--plc-on-muted)] outline-none hover:bg-[var(--plc-surface-hover)] hover:text-[var(--plc-on-surface)] active:bg-[var(--plc-surface-pressed)]"
      aria-label={props.label}
      title={props.label}
      onClick={props.onClick}
      data-findings-clear={props["data-findings-clear"] ? "" : undefined}
      data-findings-clear-path={props["data-findings-clear-path"] ? "" : undefined}
    >
      <X size={14} aria-hidden="true" />
    </button>
  );
}

/** The folder or file the rows are limited to: a click on a segment widens to it, × to the whole repo. */
function ScopePath(props: { rootPath: string; at: string }) {
  const crumbs = createMemo(() => crumbsFor(props.at, baseName(props.rootPath)));
  return (
    <nav class="-ml-1 flex min-h-6 flex-wrap items-center text-[13px]" aria-label="Findings in" data-findings-path>
      <For each={crumbs()}>
        {(crumb, i) => (
          <>
            <Show when={i() > 0}>
              <ChevronRight size={12} class="shrink-0 text-[var(--plc-on-disabled)]" aria-hidden="true" />
            </Show>
            <Show
              when={i() < crumbs().length - 1}
              fallback={<span class="px-1 font-semibold" aria-current="location">{crumb.label}</span>}
            >
              <button
                type="button"
                class="h-6 cursor-pointer rounded px-1 text-[var(--plc-accent)] outline-none hover:bg-[var(--plc-surface-hover)] active:bg-[var(--plc-surface-pressed)]"
                title={`Show the findings in ${crumb.at || "the whole repo"}`}
                onClick={() => go({ at: crumb.at })}
                data-findings-crumb={crumb.at}
              >
                {crumb.label}
              </button>
            </Show>
          </>
        )}
      </For>
      <Show when={props.at}>
        <ClearButton label="Show the whole repo (Esc goes up one folder)" onClick={() => go({ at: "" })} data-findings-clear-path />
      </Show>
    </nav>
  );
}

/** Where the picked findings sit one level down, most first: the folder to start in, and a click to go there. */
function Where(props: { rows: FindingRow[]; onPick: (name: string) => void }) {
  const [all, setAll] = createSignal(false);
  const folders = createMemo(() => byFolder(props.rows));
  return (
    <Show when={folders().length > 1}>
      <div class="mb-3 flex flex-wrap items-center gap-1.5 text-[12px]" aria-label="By folder" data-findings-where>
        <span class="text-[var(--plc-on-subtle)]">By folder</span>
        <For each={all() ? folders() : folders().slice(0, 8)}>
          {(f) => (
            <button
              type="button"
              class="relative inline-flex items-baseline gap-1.5 overflow-hidden rounded border border-[var(--plc-border)] px-1.5 py-0.5 hover:bg-[var(--plc-surface-hover)]"
              title={`Show the findings in ${f.name}`}
              data-findings-folder={f.name}
              onClick={() => props.onPick(f.name)}
            >
              <span class="font-mono text-[11.5px]">{f.name}</span>
              <span class="plc-data-sm tabular-nums text-[var(--plc-on-muted)]">{nf.format(f.count)}</span>
            </button>
          )}
        </For>
        <Show when={folders().length > 8 && !all()}>
          <button type="button" class="rail-more" onClick={() => setAll(true)}>
            {folders().length - 8} more
          </button>
        </Show>
      </div>
    </Show>
  );
}

function Note(props: { children: any }) {
  return <p class="px-4 py-6 text-[13px] text-[var(--plc-on-muted)]" data-findings-note>{props.children}</p>;
}

/** Bug, Dead, Style, each with its rules and true counts. A click picks a rule; a group head picks the level. */
function RuleList(props: {
  data: FindingsPayload;
  rule?: string;
  stakes?: Stakes;
  onPick: (r?: Pick<RuleEntry, "rule" | "stakes">, level?: Stakes) => void;
  onDataflow: () => void;
  flowUnchecked: string | null;
}) {
  return (
    <nav class="w-[248px] shrink-0 overflow-y-auto border-r border-[var(--plc-border)] px-2 py-3" aria-label="Rules" data-findings-rules>
      <For each={STAKES}>
        {(level) => {
          const rules = () => props.data.rules.filter((r) => r.stakes === level.id);
          const cell = () => props.data.levels[level.id];
          return (
            <Show when={rules().length}>
              <div class="mb-3">
                <button
                  type="button"
                  class="flex w-full items-baseline gap-2 rounded px-1.5 py-0.5 text-left text-[11px] font-semibold hover:bg-[var(--plc-surface-hover)]"
                  classList={{ "text-[var(--plc-accent)]": props.stakes === level.id && !props.rule, "text-[var(--plc-on-subtle)]": !(props.stakes === level.id && !props.rule) }}
                  title={cell()?.reason ? `${level.hint}\n${cell()!.reason}` : level.hint}
                  aria-pressed={props.stakes === level.id && !props.rule}
                  data-stakes={level.id}
                  onClick={() => props.onPick(undefined, props.stakes === level.id && !props.rule ? undefined : level.id)}
                >
                  <i class="h-[7px] w-[7px] shrink-0 self-center rounded-full" style={{ background: DOT[level.id] }} />
                  {level.label}
                  <span class="plc-data-sm ml-auto font-normal" data-level-count>
                    {countText(cell()?.count, cell()?.status)}
                  </span>
                </button>
                <For each={rules()}>
                  {(r) => {
                    const on = () => props.rule === r.rule && props.stakes === r.stakes;
                    return (
                      <button
                        type="button"
                        class="group relative flex w-full items-baseline gap-2 rounded px-1.5 py-[3px] text-left text-[12px] hover:bg-[var(--plc-surface-hover)]"
                        classList={{ "bg-[var(--plc-surface-muted)] font-semibold": on() }}
                        aria-pressed={on()}
                        title={[
                          r.source === "dataflow" ? `${r.rule}: from the saved data-flow run` : r.status === "ran" ? r.rule : `${r.rule}: ${r.reason}`,
                          r.outside ? `+ ${nf.format(r.outside)} on skipped files, listed, in no count` : "",
                        ].filter(Boolean).join("\n")}
                        data-rule={r.rule}
                        data-rule-stakes={r.stakes}
                        onClick={() => props.onPick(on() ? undefined : r)}
                      >
                        <span class="min-w-0 flex-1 truncate font-mono text-[11.5px]">{r.rule}</span>
                        <Show when={r.source === "dataflow"}>
                          <span class="shrink-0 text-[10.5px] text-[var(--plc-on-subtle)]">flow</span>
                        </Show>
                        <span class="plc-data-sm shrink-0 tabular-nums text-[var(--plc-on-muted)]" data-rule-count>
                          {countText(r.count, r.status)}
                        </span>
                      </button>
                    );
                  }}
                </For>
              </div>
            </Show>
          );
        }}
      </For>
      <DataflowSource
        data={props.data}
        rule={props.rule}
        stakes={props.stakes}
        onPick={props.onPick}
        onDone={props.onDataflow}
        unchecked={props.flowUnchecked}
      />
    </nav>
  );
}

/**
 * The data-flow source under the rules: its subtotal by kind when its findings are in the list, else why not (never run,
 * or run on older source, whose findings stay hidden) with the data-flow check that saves them, and the CLI.
 */
function DataflowSource(props: {
  data: FindingsPayload;
  rule?: string;
  stakes?: Stakes;
  onPick: (r?: Pick<RuleEntry, "rule" | "stakes">) => void;
  onDone: () => void;
  unchecked: string | null;
}) {
  const flow = () => props.data.dataflow;
  const stale = () => flow().reason.startsWith("Checked on older source");
  return (
    <div
      class="mt-1 border-t border-[var(--plc-divider)] px-1.5 pt-2 text-[12px]"
      data-findings-dataflow={props.unchecked ? "na-here" : flow().status}
    >
      <div class="flex items-baseline gap-2">
        <span class="text-[11px] font-semibold text-[var(--plc-on-subtle)]">Data flow</span>
        <span class="plc-data-sm ml-auto text-[var(--plc-on-muted)]">
          {props.unchecked ? "not analyzed here" : flow().status === "ok" ? nf.format(flow().total ?? 0) : stale() ? "older source" : "not checked"}
        </span>
      </div>
      <Show when={props.unchecked}>
        <p class="mt-1 text-[11.5px] leading-snug text-[var(--plc-on-muted)]">{props.unchecked}</p>
      </Show>
      <Show when={!props.unchecked && flow().status === "ok"}>
        <div class="-mx-1.5 mt-0.5">
          <For each={flow().kinds}>
            {(k) => {
              const on = () => props.rule === k.rule && props.stakes === k.stakes;
              return (
                <button
                  type="button"
                  class="flex w-full items-baseline gap-2 rounded px-1.5 py-[3px] text-left text-[12px] outline-none enabled:cursor-pointer enabled:hover:bg-[var(--plc-surface-hover)] enabled:active:bg-[var(--plc-surface-pressed)] disabled:text-[var(--plc-on-subtle)]"
                  classList={{ "bg-[var(--plc-surface-muted)]": on() }}
                  disabled={!k.count && !on()}
                  aria-pressed={on()}
                  title={k.status === "ran" ? `${k.rule}: also listed under ${STAKES.find((s) => s.id === k.stakes)!.label}` : `${k.rule}: ${k.reason}`}
                  data-flow-kind={k.rule}
                  onClick={() => props.onPick(on() ? undefined : k)}
                >
                  <i class="h-[7px] w-[7px] shrink-0 self-center rounded-full" style={{ background: DOT[k.stakes] }} />
                  <span class="min-w-0 flex-1 truncate font-mono text-[11.5px]">{k.rule}</span>
                  <span class="plc-data-sm shrink-0 tabular-nums text-[var(--plc-on-muted)]" data-flow-count>
                    {k.count === null ? "N/A" : nf.format(k.count)}
                    {k.count === null || k.status === "ran" ? "" : "*"}
                  </span>
                </button>
              );
            }}
          </For>
        </div>
        <p class="mt-1 text-[11.5px] leading-snug text-[var(--plc-on-subtle)]">
          Outside writes and I/O sites are metrics, not findings: pick them as the treemap's color.
        </p>
      </Show>
      <Show when={flow().status !== "ok"}>
        <p class="mt-1 text-[11.5px] leading-snug text-[var(--plc-on-muted)]">{flow().reason}</p>
        <DataflowChecks offers={[{ kind: "facts", refresh: stale() }]} onDone={props.onDone} />
      </Show>
    </div>
  );
}

function Row(props: { row: FindingRow; selected: boolean; onOpen: (row: FindingRow, at?: FindingRow["open"]) => void }) {
  const r = () => props.row;
  return (
    <li
      class="border-b border-[var(--plc-divider)]"
      classList={{ "bg-[var(--plc-surface-selected)]": props.selected }}
      aria-current={props.selected ? "true" : undefined}
      data-finding={r().id}
      data-finding-rule={r().rule}
    >
      <button
        type="button"
        class="block w-full px-2 py-1.5 text-left hover:bg-[var(--plc-surface-hover)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--plc-border-focus)] disabled:cursor-default"
        disabled={!r().open}
        title={r().open ? `Open ${r().open!.path} at line ${r().open!.line}` : "Outside the scan: no code to open"}
        onClick={() => props.onOpen(r())}
      >
        <div class="flex items-baseline gap-2 text-[11.5px] text-[var(--plc-on-subtle)]">
          <i class="h-[7px] w-[7px] shrink-0 self-center rounded-full" style={{ background: DOT[r().stakes] }} title={r().stakes} />
          <span class="shrink-0 whitespace-nowrap font-mono text-[var(--plc-on-muted)]">{r().rule}</span>
          <span class="min-w-0 truncate font-mono">
            {r().path}:{r().line}
          </span>
          <span class="ml-auto flex shrink-0 gap-2.5" title={`Found by ${r().tool.split(":")[0]}`}>
            <Show when={r().confidence !== "medium"}>
              <span>{r().confidence} confidence</span>
            </Show>
            <Show when={r().has_safe_fix}>
              <span>safe fix</span>
            </Show>
          </span>
        </div>
        <div class="whitespace-pre-line [overflow-wrap:anywhere] text-[12.5px] leading-snug text-[var(--plc-on-surface)]">{r().message}</div>
        <Show when={r().why || r().pushed_down}>
          <div class="text-[11.5px] text-[var(--plc-on-subtle)]">
            {r().why}
            {r().why && r().pushed_down ? ". " : ""}
            {r().pushed_down ? `ranked last: ${r().pushed_down}` : ""}
          </div>
        </Show>
      </button>
      <Show when={r().sites.length}>
        <div class="flex flex-wrap gap-x-3 px-2 pb-1.5 pl-[23px] text-[11.5px]" data-finding-sites>
          <span class="text-[var(--plc-on-subtle)]">Also at</span>
          <For each={r().sites}>
            {(s) => (
              <button
                type="button"
                class="rail-link min-w-0 text-left font-mono !text-[11.5px] [overflow-wrap:anywhere] disabled:no-underline"
                disabled={!s.inside}
                onClick={() => props.onOpen(r(), { path: s.path, line: s.line })}
                data-finding-site
              >
                {s.path}:{s.line}
              </button>
            )}
          </For>
        </div>
      </Show>
    </li>
  );
}
