import { For, Show, createMemo, createSignal, type JSX } from "solid-js";
import { ChevronRight, Code2, GitFork, Network, ZoomIn } from "lucide-solid";
import FileList, { type FileItem } from "../../../components/rail/FileList";
import { RailRow, RailSection, Signals, type Signal } from "../../../components/rail/Rail";
import { RecentCommits } from "../../../components/CodeModal/RecentCommits";
import { atFromTreePath, splitAt, symbolIdOf } from "../../../navigation/location";
import { refsPatch } from "../../../navigation/nodeActions";
import { go } from "../../../navigation/store";
import { dataflowHint, formatMetricValue, metricDef, metricLabel } from "../../../utils/metricsStore";
import { witnessOf } from "../../../utils/explorerColumns";
import { extractFilePath } from "../../../utils/dataProcessing";
import { nodeSignal } from "../../signal/cutoffs";
import { signalFill, useCutoffs } from "../../signal/context";
import type { CapMap, CapNode } from "../../capabilities/model";

const fmt = (n: number) => Math.round(n).toLocaleString("en-US");
const LIST = 10;

/** A scan node's children as the map draws them: no function-body filler. */
export function shownChildren(node: any): any[] {
  return (node?.children ?? []).filter((c: any) => c?.type !== "function_body" && c?.name !== "(body)");
}

/** Whether acting on a node zooms into it (it has something inside) or opens its code. */
export const canZoom = (node: any) => shownChildren(node).length > 0;

const kindOf = (node: any): string => {
  const t = String(node?.type ?? "");
  if (t === "folder" || t === "file") return t;
  return t || "scope";
};
/** A scope's name and kind: classes and interfaces carry theirs in the name, `(class) X` or `X (interface)`. */
export function scopeLabel(node: any): { name: string; kind: string } {
  const name = String(node?.name ?? "");
  const m = /^\((class|interface)\) (.+)$/.exec(name) ?? /^(.+) \((class|interface)\)$/.exec(name);
  if (!m) return { name, kind: kindOf(node) };
  return m[1] === "class" || m[1] === "interface" ? { name: m[2], kind: m[1] } : { name: m[1], kind: m[2] };
}
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const plural = (n: number, one: string, many = `${one}s`) => `${fmt(n)} ${n === 1 ? one : many}`;
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** Every file under a folder node. */
function filesUnder(node: any, out: any[] = []): any[] {
  for (const c of node?.children ?? []) {
    if (c?.type === "file") out.push(c);
    else if (c?.type === "folder") filesUnder(c, out);
  }
  return out;
}

/**
 * The treemap's right-hand inspector: what the selection is (or, with nothing selected, the zoomed
 * node), how it measures, what is inside it, and which capabilities claim it. Laid out with the
 * same rail parts as the Capabilities view. Rows select; file names and the action buttons act.
 */
export default function TreemapInspector(props: {
  node: any;
  rootPath: string;
  /** The node is the zoomed one, not a selection. */
  zoomed: boolean;
  metricId: string;
  capMap: CapMap | undefined;
  onSelect: (node: any) => void;
  onAct: (node: any) => void;
  onOpenAt: (at: string, line?: number) => void;
}) {
  const at = () => atFromTreePath(String(props.node?.path ?? ""), props.rootPath) ?? "";
  const kind = () => kindOf(props.node);
  const m = () => (props.node?.metrics ?? {}) as Record<string, unknown>;
  const file = () => splitAt(at()).file;
  const isCode = () => kind() !== "folder";
  const lines = () => {
    const s = num(props.node?.start_line);
    const e = num(props.node?.end_line);
    return s && e && s > 0 ? (s === e ? `L${s}` : `L${s}–${e}`) : "";
  };
  const metricValue = (node: any) => num(node?.metrics?.[props.metricId]);
  const cutoffs = useCutoffs();
  // A dot only where the scope's cutoffs flag the node, as on the treemap.
  const dot = (node: any) => {
    const fill = cutoffs().metricId === props.metricId ? signalFill(nodeSignal(cutoffs(), node)) : undefined;
    return <i class="rail-dot" style={{ background: fill ?? "transparent" }} aria-hidden="true" />;
  };
  const showMetric = () => props.metricId !== "loc";

  const signals = createMemo((): Signal[] => {
    const rows: Signal[] = [];
    const loc = num(m().loc) ?? 0;
    const files = num(m().file_count);
    const fns = num(m().function_count);
    const extent =
      kind() === "folder"
        ? [files !== null ? plural(files, "file") : "", fns ? plural(fns, "function") : ""]
        : kind() === "file"
          ? [fns ? plural(fns, "function") : ""]
          : [lines()];
    rows.push({
      label: "Code",
      value: (
        <span class="tabular-nums">
          {fmt(loc)} LOC
          <span class="text-[var(--plc-on-subtle)]">{extent.filter(Boolean).map((x) => ` · ${x}`).join("")}</span>
        </span>
      ),
    });
    const ccn = num(m().complexity);
    if (ccn !== null) {
      const w = witnessOf(props.node, "complexity");
      const avg = num(m().complexity_avg);
      rows.push({
        label: "Complexity",
        value: (
          <span class="tabular-nums">
            {kind() === "folder" || kind() === "file" ? "max " : ""}
            {formatMetricValue("complexity", ccn)}
            <Show when={w}>
              {(wit) => (
                <>
                  {" in "}
                  <button type="button" class="rail-link" title="Select it" onClick={() => selectPath(wit().path)} data-inspector-witness>
                    {wit().name}
                  </button>
                </>
              )}
            </Show>
            <Show when={avg !== null && kind() !== "function"}>
              <span class="text-[var(--plc-on-subtle)]"> · avg {formatMetricValue("complexity_avg", avg)}</span>
            </Show>
          </span>
        ),
      });
    }
    const commits = num(m().commit_count);
    const churn = num(m().churn_lines);
    if (commits !== null) {
      rows.push({
        label: "Activity",
        value: (
          <span class="tabular-nums">
            {plural(commits, "commit")}
            <Show when={churn !== null}>
              <span class="text-[var(--plc-on-subtle)]"> · {plural(churn!, "line")} churned</span>
            </Show>
          </span>
        ),
      });
    }
    const findings = num(m().finding_count);
    if (findings !== null && findings > 0) {
      const errors = num(m().error_count) ?? 0;
      rows.push({
        label: "Findings",
        value: (
          <span class="tabular-nums" style={{ color: errors ? "var(--plc-error)" : undefined }}>
            {plural(findings, "finding")}
            {errors ? ` · ${plural(errors, "error")}` : ""}
          </span>
        ),
      });
    }
    // The map's color, when it is not already a row above.
    if (!["loc", "complexity", "commit_count", "churn_lines", "finding_count"].includes(props.metricId)) {
      const v = m()[props.metricId];
      if (v !== undefined) rows.push({ label: "Color", value: <span class="flex items-center gap-1.5">{dot(props.node)}{metricLabel(props.metricId)} {formatMetricValue(props.metricId, v)}{v === null && dataflowHint(props.metricId) ? <span class="text-[var(--plc-on-subtle)]" title={dataflowHint(props.metricId)}> · run srcly report --dataflow</span> : null}</span> });
    }
    return rows;
  });

  /** Select a node by its scan path, when the tree has it. */
  const selectPath = (path: string) => {
    const stack = [props.node];
    while (stack.length) {
      const n = stack.pop();
      if (n?.path === path) return props.onSelect(n);
      stack.push(...(n?.children ?? []));
    }
  };

  /** Inside a folder: its subfolders, biggest first. */
  const folders = createMemo(() => shownChildren(props.node).filter((c) => c.type === "folder").sort((a, b) => (b.metrics?.loc ?? 0) - (a.metrics?.loc ?? 0)));
  /** Inside a file or scope: its scopes, by the color metric, then size. */
  const scopes = createMemo(() =>
    kind() === "folder"
      ? []
      : shownChildren(props.node).sort((a, b) => (metricValue(b) ?? -1) - (metricValue(a) ?? -1) || (b.metrics?.loc ?? 0) - (a.metrics?.loc ?? 0)),
  );
  /** A folder's files that stand out on the map's color (its biggest under LOC). */
  const topFiles = createMemo((): FileItem[] => {
    if (kind() !== "folder") return [];
    const files = filesUnder(props.node);
    const key = (f: any) => (showMetric() ? (metricValue(f) ?? -1) : (f.metrics?.loc ?? 0));
    return files
      .sort((a, b) => key(b) - key(a) || (b.metrics?.loc ?? 0) - (a.metrics?.loc ?? 0))
      .slice(0, 12)
      .map((f) => {
        const v = metricValue(f);
        return {
          path: atFromTreePath(f.path, props.rootPath) ?? f.path,
          loc: f.metrics?.loc ?? undefined,
          note: showMetric() && v !== null ? `${formatMetricValue(props.metricId, v)} ${metricDef(props.metricId)?.short_label ?? ""}`.trim() : undefined,
        };
      });
  });
  const claims = createMemo((): { n: CapNode; files: number }[] => {
    const map = props.capMap;
    // At the top level every capability claims something: the Capabilities view is the overview.
    if (map?.status !== "checked" || !at()) return [];
    const here = kind() === "folder" ? at() : file();
    const under = (p: string) => (kind() === "folder" ? !here || p === here || p.startsWith(`${here}/`) : p === here);
    const byId = new Map(map.nodes.map((n) => [n.id, n]));
    return map.nodes
      .map((n) => ({ n, files: n.refs.filter((r) => r.role !== "tests" && under(r.path)).length }))
      .filter((c) => c.files > 0 && !c.n.children.some((k) => byId.get(k)?.refs.some((r) => r.role !== "tests" && under(r.path))))
      .sort((a, b) => b.files - a.files || b.n.loc.total - a.n.loc.total);
  });
  const areaOf = (n: CapNode) => props.capMap?.nodes.find((x) => x.id === n.parent)?.title ?? "Area";
  const openCapability = (id: string) => {
    // The Capabilities view reads its selection from the URL when it opens.
    const params = new URLSearchParams(window.location.search);
    params.set("cap", id);
    params.delete("capzoom");
    window.history.replaceState(window.history.state, "", `${window.location.pathname}?${params}${window.location.hash}`);
    go({ view: "capabilities" });
  };
  const meta = (n: any) => {
    if (n.type === "folder") props.onAct(n);
    else props.onOpenAt(atFromTreePath(String(n.path ?? ""), props.rootPath) ?? "", num(n.start_line) ?? undefined);
  };
  const symbol = () => (isCode() ? symbolIdOf(at()) : null);
  const commitsPath = () => (isCode() ? extractFilePath(props.node?.path, props.node?.type) : null);

  return (
    <div class="flex flex-col gap-3" data-inspector={at()} data-inspector-kind={kind()}>
      <div>
        <div class="rail-kicker">
          {props.zoomed ? `${cap(kind())} · showing` : cap(kind())}
          <Show when={lines() && kind() !== "file"}> · {lines()}</Show>
        </div>
        <h2 class="rail-title">
          <Show when={kind() === "folder"} fallback={<span class="font-mono text-[15px]">{String(props.node?.name ?? "")}</span>}>
            <span class="rail-title-path">{at() ? `${String(props.node?.name ?? "")}/` : baseNameOf(props.rootPath)}</span>
          </Show>
        </h2>
        <Show when={at()}>
          <p class="rail-path" title={at()}>{at()}</p>
        </Show>
      </div>
      <div class="rail-actions" style={{ "flex-wrap": "nowrap" }}>
        <Show when={isCode()}>
          <ActionButton icon={<Code2 size={13} />} label="Open code" onClick={() => props.onOpenAt(at(), num(props.node?.start_line) ?? undefined)} data-inspector-open="" />
        </Show>
        <Show when={canZoom(props.node) && !props.zoomed}>
          <ActionButton icon={<ZoomIn size={13} />} label="Zoom in" onClick={() => props.onAct(props.node)} data-inspector-zoom="" />
        </Show>
        <ActionButton icon={<Network size={13} />} label="Graph" title="Show it in the dependency graph" onClick={() => go({ view: "graph", at: at() })} />
        <Show when={symbol()}>
          <ActionButton icon={<GitFork size={13} />} label="References" title="Who uses it, in the symbol graph" onClick={() => go(refsPatch({ at: at() }))} />
        </Show>
      </div>
      <Signals rows={signals()} />
      <Show when={claims().length}>
        <RailSection title="Capabilities" count={claims().length} data-inspector-caps="">
          <ul class="flex flex-col">
            <For each={claims().slice(0, 6)}>
              {(c) => (
                <li>
                  <RailRow
                    title={c.n.title}
                    sub={areaOf(c.n)}
                    right={kind() === "folder" ? <span class="rail-loc">{plural(c.files, "file")}</span> : undefined}
                    onClick={() => openCapability(c.n.id)}
                    data-inspector-cap={c.n.id}
                  />
                </li>
              )}
            </For>
          </ul>
        </RailSection>
      </Show>
      <Show when={folders().length}>
        <RailSection title="Folders" count={folders().length}>
          <NodeRows nodes={folders()} sub={(f) => plural(f.metrics?.file_count ?? 0, "file")} right={(f) => <span class="rail-loc">{fmt(f.metrics?.loc ?? 0)}</span>} lead={dot} onSelect={props.onSelect} onMeta={meta} />
        </RailSection>
      </Show>
      <Show when={topFiles().length}>
        <RailSection title={showMetric() ? `Files by ${metricLabel(props.metricId)}` : "Biggest files"} count={filesUnder(props.node).length}>
          <FileList files={topFiles()} base={at()} hideBase onOpen={props.onOpenAt} />
        </RailSection>
      </Show>
      <Show when={scopes().length}>
        <RailSection title="Inside" count={scopes().length}>
          <NodeRows
            nodes={scopes()}
            sub={(s) => [cap(scopeLabel(s).kind), num(s.start_line) ? `L${s.start_line}` : ""].filter(Boolean).join(" · ")}
            right={(s) => (
              <span class="flex items-baseline gap-2">
                <Show when={showMetric() && metricValue(s) !== null}>
                  <span class="text-[11.5px] tabular-nums">
                    {formatMetricValue(props.metricId, metricValue(s))}
                    <span class="text-[var(--plc-on-subtle)]"> {metricDef(props.metricId)?.short_label}</span>
                  </span>
                </Show>
                <span class="rail-loc">{fmt(s.metrics?.loc ?? 0)} LOC</span>
              </span>
            )}
            lead={dot}
            onSelect={props.onSelect}
            onMeta={meta}
          />
        </RailSection>
      </Show>
      <Show when={commitsPath()} keyed>
        {(path) => <RecentCommits path={path} bare />}
      </Show>
    </div>
  );
}

const baseNameOf = (p: string) => p.split("/").filter(Boolean).pop() ?? p;

function ActionButton(props: { icon: JSX.Element; label: string; title?: string; onClick: () => void } & Record<`data-${string}`, string | undefined>) {
  const data = () => Object.fromEntries(Object.entries(props).filter(([k]) => k.startsWith("data-")));
  return (
    <button type="button" class="rail-action rail-action-icon" title={props.title ?? props.label} aria-label={props.label} onClick={() => props.onClick()} {...data()}>
      {props.icon}
    </button>
  );
}

/**
 * Rows of child nodes: a click selects one (the panel then shows it, so there is no double-click
 * here, as in the Capabilities rail); ⌘/Ctrl-click acts. Long lists show `LIST` and a row for the rest.
 */
function NodeRows(props: {
  nodes: any[];
  sub: (n: any) => JSX.Element;
  right: (n: any) => JSX.Element;
  lead: (n: any) => JSX.Element;
  onSelect: (n: any) => void;
  /** ⌘/Ctrl-click: a folder zooms, anything else opens its code. */
  onMeta: (n: any) => void;
}) {
  const [all, setAll] = createSignal(false);
  const shown = () => (all() || props.nodes.length <= LIST + 1 ? props.nodes : props.nodes.slice(0, LIST));
  return (
    <ul class="flex flex-col">
      <For each={shown()}>
        {(n) => (
          <li>
            <RailRow
              title={<span class={n.type === "folder" ? "" : "font-mono text-[12.5px]"}>{scopeLabel(n).name}{n.type === "folder" ? "/" : ""}</span>}
              sub={props.sub(n)}
              inline
              right={props.right(n)}
              lead={props.lead(n)}
              onClick={(e) => ((e.metaKey || e.ctrlKey) ? props.onMeta(n) : props.onSelect(n))}
              data-inspector-row={String(n.path ?? "")}
            />
          </li>
        )}
      </For>
      <Show when={shown().length < props.nodes.length}>
        <li>
          <button type="button" class="rail-more" onClick={() => setAll(true)}>
            <ChevronRight size={11} aria-hidden="true" />
            {props.nodes.length - shown().length} more
          </button>
        </li>
      </Show>
    </ul>
  );
}
