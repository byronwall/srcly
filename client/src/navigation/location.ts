// One "where I am" for the treemap and the dependency graph.
//
// `at` is repo-relative (relative to the scanned root):
//   ""                     the root
//   "client/src"           a folder
//   "client/src/App.tsx"   a file
//   "src/a.ts#Foo"         a scope in a file. The treemap writes its whole scope
//                          chain ("a.py#Foo (class)::run"); the graph writes bare
//                          top-level symbol names ("a.py#Foo").
//   "ext:react"            an external package (graph only)
//
// The file part ends at the first "#". Scope names may contain "#" (TS private
// members); file names with "#" are not supported.

export type View = "treemap" | "graph" | "scatter" | "changes" | "capabilities" | "flows" | "journeys" | "findings";

export interface Location {
  /** Absolute path of the analyzed codebase; "" before one is chosen. */
  repo: string;
  at: string;
  view: View;
  /**
   * The person picked the treemap themselves (`view=treemap` in the URL). A repo with a
   * capabilities map otherwise lands on the Capabilities view; this keeps the choice in links.
   */
  pinned?: boolean;
  /**
   * Graph only: folders and files opened in place (graph ids, which are `at`
   * values). Kept across focus changes, so a mixed-scale cut survives a drill.
   */
  open?: string[];
  /**
   * Graph only: Data flow mode for this route key instead of the import
   * graph. "" is Data flow mode with no route picked yet; absent is Imports.
   */
  flow?: string;
  /** Data flow mode: the selected origin (its node id); its proven destinations light up. */
  field?: string;
  /** Data flow mode: the selected destination (a node id). */
  dest?: string;
  /**
   * Route mode: `components` shows the route's render backbone. Absent, a
   * page route opens on its component's data trace (anchor mode) instead.
   */
  lens?: "components";
  /**
   * Graph only: Data flow mode anchored at an expression instead of a route
   * (`encodeAnchor`): `file:line:col-line:col`, or `file@name:line` for a
   * symbol. Replaces `flow`.
   */
  anchor?: string;
  /** Anchor mode: which way the value is traced; absent is both. */
  dir?: Direction;
  /** Anchor mode: `steps` draws every step the engine walked; absent draws one box per symbol. */
  model?: "steps";
  /** Anchor mode's symbol view: hops from the anchor to draw; absent fits the first screen. */
  depth?: number;
  /** Anchor mode's symbol view: `off` hides the links for what each function calls, reads and writes. */
  links?: "off";
  /**
   * Graph only: Symbols mode, centred on a symbol of the reference index
   * (`file#Qualified.name`, or a file for its module-level code and top-level
   * symbols). "" derives the focus from `at`; absent is not Symbols mode.
   */
  symbols?: string;
  /** Symbols mode: draw the shortest chain of references from the focus to this symbol instead of the neighbourhood. */
  to?: string;
  /**
   * Changes view only: its own parameters (`CHANGES_PARAMS`) as one query
   * string in a fixed order. `client/src/changelens/urlState.ts` reads and writes it.
   */
  changes?: string;
  /**
   * Treemap and 2x2 only (`hasInspector`): the selected node (an `at` inside the zoomed one), shown in the inspector.
   * A click selects and the map stays put; absent, the inspector shows the zoomed node.
   */
  sel?: string;
  /** Flows view only: the entry group (`fgroup`), the selected flow's entry id (`fsel`) and the selected file (`ffile`). */
  fgroup?: string;
  fsel?: string;
  ffile?: string;
  /** Flows view only: read the selected flow (`fread=1`) instead of the grid. */
  fread?: boolean;
  /**
   * Journeys view only: the map file (`jmap`), scenario (`jscen`), path (`jpath`), selected surface (`jsurf`), move
   * (`jedge`) or group (`jgroup`), focused step (`jstep`, 1-based), the view (`jmode`: graph, build, states, controls or proposals; the
   * scenarios when absent) and the proposal it is read with (`jprop`: today, a proposal's id, or all when absent).
   */
  jmap?: string;
  jscen?: string;
  jpath?: string;
  jsurf?: string;
  jstep?: string;
  jmode?: string;
  jprop?: string;
  jedge?: string;
  jgroup?: string;
  /** The States view of a map with a viewport block: the selected state (`jstate`) or finding (`jfind`). */
  jstate?: string;
  jfind?: string;
  /**
   * Findings view only: the picked rule (`frule`), the stakes level it is filtered to (`fstakes`: bug, dead or
   * style) and the selected row (`frow`, the finding's id in the scan), which stays marked after the code closes.
   */
  frule?: string;
  fstakes?: string;
  frow?: string;
  /**
   * Any view: the code view is open on this `at` (a file or a scope), over the view.
   * `encodeCode` adds an optional line (`src/a.ts@42`). Absent, the code view is closed.
   */
  code?: string;
}

/** The `code` value for an `at` and an optional line: `at@line`. */
export function encodeCode(at: string, line?: number): string {
  return typeof line === "number" && line > 0 ? `${at}@${line}` : at;
}

/** Inverse of `encodeCode`. Only a file takes a line: a scope's `@295` or `@type` is part of its id. */
export function parseCode(code: string): { at: string; line?: number } {
  const m = /^([^#]*)@(\d+)$/.exec(code);
  return m ? { at: m[1], line: Number(m[2]) } : { at: code };
}

export type Direction = "forward" | "backward" | "both";

/** An anchor as the engine takes it: an exact span, or a symbol by name on a line. */
export type Anchor =
  | { file: string; span: { startLine: number; startColumn: number; endLine: number; endColumn: number } }
  | { file: string; name: string; line: number }
  /** A file or folder anchor (T19): one box per export, each traced on demand. */
  | { file: string; exports: true }
  /** A drawn box by the engine's element id (T20): added to a trace from the inspector. */
  | { file: string; element: string };

export function encodeAnchor(anchor: Anchor): string {
  if ("exports" in anchor) return `${anchor.file}@*`;
  if ("element" in anchor) return `${anchor.file}@el:${anchor.element}`;
  if ("name" in anchor) return `${anchor.file}@${anchor.name}:${anchor.line}`;
  const s = anchor.span;
  return `${anchor.file}:${s.startLine}:${s.startColumn}-${s.endLine}:${s.endColumn}`;
}

/** At most this many anchors on one canvas (T20): each is its own query, joined only within one generation. */
export const MAX_ANCHORS = 3;
const ANCHOR_SEP = "|";

/** Several anchors in one `anchor` value (T20): `a|b|c`. */
export function encodeAnchors(anchors: readonly Anchor[]): string {
  return anchors.map(encodeAnchor).join(ANCHOR_SEP);
}

/**
 * Every anchor in an `anchor` value, in order; empty when any part is not
 * one, when there are more than `MAX_ANCHORS`, or when a file or folder
 * anchor (which fans out on its own) is combined with another.
 */
export function parseAnchors(raw: string | undefined): Anchor[] {
  if (!raw) return [];
  const parts = raw.split(ANCHOR_SEP).map((part) => parseAnchor(part));
  if (parts.length > MAX_ANCHORS || parts.some((part) => part === null)) return [];
  const anchors = parts as Anchor[];
  if (anchors.length > 1 && anchors.some((anchor) => "exports" in anchor)) return [];
  return anchors;
}

export function parseAnchor(raw: string | undefined): Anchor | null {
  if (!raw) return null;
  const exports = /^(.*)@\*$/.exec(raw);
  if (exports) return { file: exports[1], exports: true };
  const element = /^(.+)@el:(.+)$/.exec(raw);
  if (element) return { file: element[1], element: element[2] };
  const named = /^(.+)@([^@:]+):(\d+)$/.exec(raw);
  if (named) return { file: named[1], name: named[2], line: Number(named[3]) };
  const span = /^(.+):(\d+):(\d+)-(\d+):(\d+)$/.exec(raw);
  if (!span) return null;
  const [, file, a, b, c, d] = span;
  return { file, span: { startLine: Number(a), startColumn: Number(b), endLine: Number(c), endColumn: Number(d) } };
}

export const ROOT_LOCATION: Location = { repo: "", at: "", view: "treemap" };

const REPO_PARAM = "repo";
const AT_PARAM = "at";
const VIEW_PARAM = "view";
const OPEN_PARAM = "open";
const FLOW_PARAM = "flow";
const FIELD_PARAM = "field";
const DEST_PARAM = "dest";
const ANCHOR_PARAM = "anchor";
const DIR_PARAM = "dir";
const LENS_PARAM = "lens";
const MODEL_PARAM = "model";
const DEPTH_PARAM = "depth";
const LINKS_PARAM = "links";
const SYMBOLS_PARAM = "symbols";
const TO_PARAM = "to";
const SEL_PARAM = "sel";
const CODE_PARAM = "code";
const FGROUP_PARAM = "fgroup";
const FSEL_PARAM = "fsel";
const FFILE_PARAM = "ffile";
const FREAD_PARAM = "fread";
const JOURNEY_PARAMS = ["jmap", "jprop", "jmode", "jscen", "jpath", "jstep", "jsurf", "jedge", "jgroup", "jstate", "jfind"] as const;
const FINDINGS_PARAMS = ["frule", "fstakes", "frow"] as const;
/** The Changes view's parameters, in the order `changes` keeps them. */
export const CHANGES_PARAMS = ["cw", "cm", "cl", "cc", "cs", "cbase", "chead", "csince", "cuntil", "clens", "chist", "cpanel", "cpath", "cpside", "cpline", "cworktree"] as const;
/** Pre-location graph focus parameter. Read as an alias of `at` + graph view. */
const LEGACY_FOCUS_PARAM = "depFocus";

const EXTERNAL_PREFIX = "ext:";

/** The views where a click selects and the right inspector shows the selection (`sel`). */
export const hasInspector = (view: View) => view === "treemap" || view === "scatter";

export function parseLocation(search: string): Location {
  const params = new URLSearchParams(search);
  const legacy = params.get(LEGACY_FOCUS_PARAM);
  const rawAt = params.get(AT_PARAM) ?? (legacy !== null ? legacy : "");
  const rawView = params.get(VIEW_PARAM);
  const named: View =
    rawView === "graph" || rawView === "treemap" || rawView === "scatter" || rawView === "changes" || rawView === "capabilities" || rawView === "flows" || rawView === "journeys" || rawView === "findings"
      ? rawView
      : legacy !== null
        ? "graph"
        : "treemap";
  // A 2x2 preset (`preset=findings`) belongs to the 2x2 view: on any other view it opens that view, not a plain treemap.
  const view: View = params.get("preset") && named !== "scatter" ? "scatter" : named;
  const open = (params.get(OPEN_PARAM) ?? "").split(",").map(normalizeAt).filter(Boolean);
  // An anchor replaces the route: the graph is in Data flow mode either way, never both.
  const anchor = view === "graph" && parseAnchors(params.get(ANCHOR_PARAM) ?? undefined).length ? params.get(ANCHOR_PARAM) : null;
  const rawDir = anchor !== null ? params.get(DIR_PARAM) : null;
  const dir = rawDir === "forward" || rawDir === "backward" ? rawDir : null;
  const model = anchor !== null && params.get(MODEL_PARAM) === "steps" ? "steps" : null;
  const rawDepth = anchor !== null && model === null ? Number(params.get(DEPTH_PARAM)) : NaN;
  const depth = Number.isInteger(rawDepth) && rawDepth > 0 ? rawDepth : null;
  const links = anchor !== null && model === null && params.get(LINKS_PARAM) === "off" ? "off" : null;
  // Symbols mode is the third graph mode: it yields to an anchor or a route in the same URL.
  const symbols = view === "graph" && anchor === null && params.get(FLOW_PARAM) === null ? params.get(SYMBOLS_PARAM) : null;
  const to = symbols ? params.get(TO_PARAM) : null;
  const flow = view === "graph" && anchor === null && symbols === null ? params.get(FLOW_PARAM) : null;
  const field = flow !== null ? params.get(FIELD_PARAM) : null;
  const dest = field !== null ? params.get(DEST_PARAM) : null;
  const lens = flow !== null && params.get(LENS_PARAM) === "components" ? "components" : null;
  const sel = hasInspector(view) ? params.get(SEL_PARAM) : null;
  const code = params.get(CODE_PARAM);
  const fgroup = view === "flows" ? params.get(FGROUP_PARAM) : null;
  const fsel = view === "flows" ? params.get(FSEL_PARAM) : null;
  const ffile = view === "flows" ? params.get(FFILE_PARAM) : null;
  const fread = view === "flows" && params.get(FREAD_PARAM) === "1";
  const journey: Partial<Location> = {};
  if (view === "journeys") for (const k of JOURNEY_PARAMS) { const v = params.get(k); if (v) journey[k] = v; }
  if (view === "findings") for (const k of FINDINGS_PARAMS) { const v = params.get(k); if (v) journey[k] = v; }
  const changes = new URLSearchParams();
  if (view === "changes") for (const key of CHANGES_PARAMS) if (params.get(key)) changes.set(key, params.get(key)!);
  return {
    repo: params.get(REPO_PARAM) ?? "",
    at: normalizeAt(rawAt),
    view,
    ...(view === "treemap" && rawView === "treemap" ? { pinned: true } : {}),
    ...(open.length ? { open } : {}),
    ...(flow !== null ? { flow } : {}),
    ...(field ? { field } : {}),
    ...(dest ? { dest } : {}),
    ...(lens ? { lens } : {}),
    ...(anchor !== null ? { anchor } : {}),
    ...(dir ? { dir } : {}),
    ...(model ? { model } : {}),
    ...(depth ? { depth } : {}),
    ...(links ? { links } : {}),
    ...(symbols !== null ? { symbols } : {}),
    ...(to ? { to } : {}),
    ...(changes.size ? { changes: changes.toString() } : {}),
    ...(sel !== null ? { sel: normalizeAt(sel) } : {}),
    ...(code ? { code: normalizeAt(code) } : {}),
    ...(fgroup ? { fgroup } : {}),
    ...(fsel ? { fsel } : {}),
    ...(ffile ? { ffile } : {}),
    ...(fread ? { fread } : {}),
    ...journey,
  };
}

/**
 * The query string for `loc`, keeping every parameter the location doesn't own
 * (e.g. `compare`) and dropping the legacy alias. Defaults are omitted, so the
 * root treemap is a bare URL.
 */
export function toSearch(loc: Location, currentSearch = ""): string {
  const params = new URLSearchParams(currentSearch);
  params.delete(LEGACY_FOCUS_PARAM);
  params.delete(REPO_PARAM);
  params.delete(AT_PARAM);
  params.delete(VIEW_PARAM);
  params.delete(OPEN_PARAM);
  params.delete(FLOW_PARAM);
  params.delete(FIELD_PARAM);
  params.delete(DEST_PARAM);
  params.delete(ANCHOR_PARAM);
  params.delete(DIR_PARAM);
  params.delete(LENS_PARAM);
  params.delete(MODEL_PARAM);
  params.delete(DEPTH_PARAM);
  params.delete(LINKS_PARAM);
  params.delete(SYMBOLS_PARAM);
  params.delete(TO_PARAM);
  params.delete(SEL_PARAM);
  params.delete(CODE_PARAM);
  params.delete(FGROUP_PARAM);
  params.delete(FSEL_PARAM);
  params.delete(FFILE_PARAM);
  params.delete(FREAD_PARAM);
  for (const key of JOURNEY_PARAMS) params.delete(key);
  for (const key of FINDINGS_PARAMS) params.delete(key);
  for (const key of CHANGES_PARAMS) params.delete(key);
  if (loc.view === "changes" && loc.changes) for (const [key, value] of new URLSearchParams(loc.changes)) params.set(key, value);
  if (loc.repo) params.set(REPO_PARAM, loc.repo);
  if (loc.at) params.set(AT_PARAM, loc.at);
  if (loc.view !== "treemap" || loc.pinned) params.set(VIEW_PARAM, loc.view);
  if (loc.open?.length) params.set(OPEN_PARAM, loc.open.join(","));
  if (hasInspector(loc.view) && loc.sel !== undefined) params.set(SEL_PARAM, loc.sel);
  if (loc.code) params.set(CODE_PARAM, loc.code);
  if (loc.view === "flows" && loc.fgroup) params.set(FGROUP_PARAM, loc.fgroup);
  if (loc.view === "flows" && loc.fsel) params.set(FSEL_PARAM, loc.fsel);
  if (loc.view === "flows" && loc.ffile) params.set(FFILE_PARAM, loc.ffile);
  if (loc.view === "flows" && loc.fread) params.set(FREAD_PARAM, "1");
  if (loc.view === "journeys") for (const k of JOURNEY_PARAMS) { const v = loc[k]; if (v) params.set(k, v); }
  if (loc.view === "findings") for (const k of FINDINGS_PARAMS) { const v = loc[k]; if (v) params.set(k, v); }
  if (loc.view === "graph" && loc.anchor) {
    params.set(ANCHOR_PARAM, loc.anchor);
    if (loc.dir && loc.dir !== "both") params.set(DIR_PARAM, loc.dir);
    if (loc.model) params.set(MODEL_PARAM, loc.model);
    else {
      if (loc.depth) params.set(DEPTH_PARAM, String(loc.depth));
      if (loc.links) params.set(LINKS_PARAM, loc.links);
    }
  } else if (loc.view === "graph" && loc.symbols !== undefined) {
    params.set(SYMBOLS_PARAM, loc.symbols);
    if (loc.to && loc.symbols) params.set(TO_PARAM, loc.to);
  } else if (loc.view === "graph" && loc.flow !== undefined) {
    params.set(FLOW_PARAM, loc.flow);
    if (loc.lens) params.set(LENS_PARAM, loc.lens);
    if (loc.field) {
      params.set(FIELD_PARAM, loc.field);
      if (loc.dest) params.set(DEST_PARAM, loc.dest);
    }
  }
  const s = params.toString();
  return s ? `?${s}` : "";
}

export function sameLocation(a: Location, b: Location): boolean {
  return (
    samePlace(a, b) && (a.open ?? []).join(",") === (b.open ?? []).join(",") && a.field === b.field && a.dest === b.dest && (a.dir ?? "both") === (b.dir ?? "both") && a.model === b.model && a.depth === b.depth && a.links === b.links && a.sel === b.sel && a.code === b.code && a.fgroup === b.fgroup && a.fsel === b.fsel && a.ffile === b.ffile && !!a.fread === !!b.fread && JOURNEY_PARAMS.every((k) => a[k] === b[k]) && FINDINGS_PARAMS.every((k) => a[k] === b[k]) &&
    (a.view !== "changes" || (a.changes ?? "") === (b.changes ?? ""))
  );
}

/** Same repo, focus, view and graph mode, whatever is opened in place or selected in Data flow mode (one history entry per place). */
export function samePlace(a: Location, b: Location): boolean {
  return a.repo === b.repo && a.at === b.at && a.view === b.view && a.flow === b.flow && a.lens === b.lens && a.anchor === b.anchor && a.symbols === b.symbols && a.to === b.to;
}

/** Symbols mode: the reference graph centred on a symbol. */
export function isSymbols(loc: Pick<Location, "symbols">): boolean {
  return loc.symbols !== undefined;
}

/**
 * The symbol id `at` names in the reference index: a file is its module,
 * a scope chain (`a.py#Foo (class)::run`) its qualified name (`a.py#Foo.run`).
 * Null for the root, a folder-looking path with scopes, an external package
 * or a scope with no name (a JSX tag, a lambda).
 */
export function symbolIdOf(at: string): string | null {
  if (!at || isExternal(at)) return null;
  const { file, scopes } = splitAt(at);
  if (!scopes.length) return file;
  const names = scopes.map((s) => normalizeScopeName(s));
  if (names.some((n) => !/^[A-Za-z_$#][\w$#]*$/.test(n))) return null;
  // A type that shares its name with a value keeps its own id (`src/a.ts#A@type`).
  const suffix = scopes[scopes.length - 1].endsWith(TYPE_ID_SUFFIX) ? TYPE_ID_SUFFIX : "";
  return `${file}#${names.join(".")}${suffix}`;
}

/** Data flow mode: a route, or an anchor. */
export function isDataFlow(loc: Pick<Location, "flow" | "anchor">): boolean {
  return loc.flow !== undefined || loc.anchor !== undefined;
}

/** Trims slashes; the legacy graph param used "/" for the root. */
function normalizeAt(at: string): string {
  const hash = at.indexOf("#");
  const file = (hash < 0 ? at : at.slice(0, hash)).replace(/^\/+|\/+$/g, "");
  return hash < 0 ? file : `${file}${at.slice(hash)}`;
}

export function isExternal(at: string): boolean {
  return at.startsWith(EXTERNAL_PREFIX);
}

/** `"a/b.ts#Foo::bar"` → `{ file: "a/b.ts", scopes: ["Foo", "bar"] }`. */
export function splitAt(at: string): { file: string; scopes: string[] } {
  const hash = at.indexOf("#");
  if (hash < 0) return { file: at, scopes: [] };
  const rest = at.slice(hash + 1);
  return { file: at.slice(0, hash), scopes: rest ? rest.split("::") : [] };
}

/** One step up: scope → outer scope → file → folder → root. null at the root. */
export function parentAt(at: string): string | null {
  if (at === "") return null;
  if (isExternal(at)) return "";
  const { file, scopes } = splitAt(at);
  if (scopes.length > 1) return `${file}#${scopes.slice(0, -1).join("::")}`;
  if (scopes.length === 1) return file;
  const slash = file.lastIndexOf("/");
  return slash < 0 ? "" : file.slice(0, slash);
}

/** `at` and each of its ancestors, nearest first, ending with the root. */
export function ancestorsOf(at: string): string[] {
  const out: string[] = [];
  for (let cur: string | null = at; cur !== null; cur = parentAt(cur)) out.push(cur);
  return out;
}

function joinRoot(root: string, rel: string): string {
  if (!rel) return root;
  return root.endsWith("/") ? `${root}${rel}` : `${root}/${rel}`;
}

/**
 * The location of a scan-tree node path (absolute; scopes joined with "::").
 * null when the path is outside the root.
 */
export function atFromTreePath(path: string, root: string): string | null {
  if (path === root) return "";
  const prefix = root.endsWith("/") ? root : `${root}/`;
  if (!path.startsWith(prefix)) return null;
  const rel = path.slice(prefix.length);
  const sep = rel.indexOf("::");
  return sep < 0 ? rel : `${rel.slice(0, sep)}#${rel.slice(sep + 2)}`;
}

/** Inverse of `atFromTreePath`. */
export function treePathFromAt(at: string, root: string): string {
  const { file, scopes } = splitAt(at);
  const abs = joinRoot(root, file);
  return scopes.length ? `${abs}::${scopes.join("::")}` : abs;
}

/**
 * Scope names in the scan tree carry decorations ("Foo (class)",
 * "(class) Foo", "run (async)"), and one that shares its name with a sibling
 * ends in its line ("run@42"); graph symbols are bare. Compare them bare.
 */
export function normalizeScopeName(name: string): string {
  const bare = name.replace(SCOPE_LINE, "").replace(/\([^)]*\)/g, "").trim();
  return bare.endsWith(TYPE_ID_SUFFIX) ? bare.slice(0, -TYPE_ID_SUFFIX.length) : bare;
}

/** The line in the path of a scope that shares its name with a sibling (`_sibling_paths` in the server's analysis.py). */
export const SCOPE_LINE = /@\d+(\.\d+)?$/;

/** The symbol index's id suffix for a type-only declaration named like a value of its file. */
export const TYPE_ID_SUFFIX = "@type";

/** Last path segment ("/a/b/" → "b"). */
export function baseName(path: string): string {
  const parts = path.split(/[\\/]/).filter(Boolean);
  return parts[parts.length - 1] ?? path;
}

export interface Crumb {
  label: string;
  at: string;
}

/** Breadcrumbs from the root to `at`, shared by both views. */
export function crumbsFor(at: string, rootLabel: string): Crumb[] {
  const crumbs: Crumb[] = [{ label: rootLabel || "root", at: "" }];
  if (!at) return crumbs;
  if (isExternal(at)) {
    crumbs.push({ label: at.slice(EXTERNAL_PREFIX.length) || "external", at });
    return crumbs;
  }
  const { file, scopes } = splitAt(at);
  const parts = file.split("/");
  parts.forEach((label, i) => crumbs.push({ label, at: parts.slice(0, i + 1).join("/") }));
  scopes.forEach((label, i) =>
    crumbs.push({ label, at: `${file}#${scopes.slice(0, i + 1).join("::")}` })
  );
  return crumbs;
}

/**
 * The graph node that shows `at`: itself, or for a treemap scope chain the
 * file's top-level symbol by bare name, else the nearest ancestor the graph
 * has (graphs hold only source files, so a README falls back to its folder).
 */
export function graphIdFor(at: string, has: (id: string) => boolean): string {
  if (has(at)) return at;
  const { file, scopes } = splitAt(at);
  if (scopes.length) {
    const symbol = `${file}#${normalizeScopeName(scopes[0])}`;
    if (has(symbol)) return symbol;
  }
  for (const id of ancestorsOf(at)) if (has(id)) return id;
  return "";
}

/**
 * The folder that holds `at`: a scope's or file's folder, a folder's parent.
 * The root (and external packages) show the root.
 */
export function folderOf(at: string): string {
  if (!at || isExternal(at)) return "";
  const { file } = splitAt(at);
  const slash = file.lastIndexOf("/");
  return slash < 0 ? "" : file.slice(0, slash);
}
