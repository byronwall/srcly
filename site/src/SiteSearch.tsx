import { Search } from 'lucide-solid';
import { For, Show, createMemo, createSignal, onCleanup, onMount } from 'solid-js';
import catalog from './data/catalog.json';
import { CHANGELOG_KEY, docKey, docs, docsVersion, loadRepoDocs } from './docsSource';
import { commandList } from './generated';
import { plain, sections } from './markdown';
import { docPath, groups } from './pages';

/** `rank` moves whole pages: a guide comes before a file for people who work on srcly. */
type Entry = { title: string; kind: string; href: string; text: string; rank: number; slug?: string };
const RANK: Record<string, number> = { Start: 1, Guides: 1, Reference: 1, 'How it works': 0, Project: -3 };

/** Every docs heading, metric and flag, and the sections of the landing page. */
function buildIndex(base: string): Entry[] {
  const entries: Entry[] = [
    ['How to read the treemap', 'read', 'area color gray N/A folders rollup zoom'],
    ['How I built it', 'built', 'architecture fastapi solidjs lizard tree-sitter node engine'],
  ].map(([title, id, text]) => ({ title, kind: 'Home', href: `${base}#${id}`, text, rank: 0 }));
  for (const group of groups) for (const page of group.pages) {
    const href = `${base}${docPath(page.slug)}`;
    const rank = RANK[group.title];
    const source = docs[docKey(page.slug)];
    const [intro, ...parts] = sections(source ?? '');
    entries.push({ title: page.title, kind: group.title, href, text: `${page.description} ${intro.text}`, rank: rank + 1, slug: page.slug });
    for (const part of parts) entries.push({ title: part.title, kind: page.title, href: `${href}#${part.id}`, text: part.text.trim(), rank, slug: page.slug });
  }
  // The changelog text loads only on its own page, so every other page finds it by title and topic.
  if (!docs[CHANGELOG_KEY]) entries.find(entry => entry.slug === 'changelog')!.text += ' release notes features bug fixes versions';
  for (const metric of catalog.metrics) {
    entries.push({ title: metric.label, kind: 'Metric', href: `${base}docs/metrics/#${metric.group.toLowerCase().replace(' ', '-')}`, text: plain(`${metric.description} (${metric.id})`), rank: 1 });
  }
  // A flag that many commands share, such as --format, finds nothing useful on its own.
  const uses = new Map<string, number>();
  const flags = commandList.flatMap(({ command, flags }) => flags.filter(flag => /^--\w/.test(flag.name)).map(flag => ({ ...flag, command: command.slice(6) })));
  for (const flag of flags) uses.set(flag.name, (uses.get(flag.name) ?? 0) + 1);
  for (const flag of flags) if (uses.get(flag.name)! <= 4) {
    entries.push({ title: `${flag.command} ${flag.name}`, kind: 'Flag', href: `${base}docs/cli/#${flag.command.replace(' ', '-')}`, text: plain(flag.help), rank: 0 });
  }
  return entries;
}

function search(entries: Entry[], query: string) {
  const phrase = query.toLowerCase().trim();
  const words = phrase.split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  return entries.flatMap(entry => {
    const title = entry.title.toLowerCase();
    const text = entry.text.toLowerCase();
    if (!words.every(word => title.includes(word) || text.includes(word))) return [];
    const named = title === phrase ? 12 : title.startsWith(phrase) ? 8 : title.includes(phrase) ? 6 : 0;
    const score = named + (text.includes(phrase) ? 2 : 0) + words.reduce((sum, word) => sum + (title.includes(word) ? 2 : 0), 0) + entry.rank;
    return [{ entry, score }];
  }).sort((a, b) => b.score - a.score).map(({ entry }) => entry);
}

/** The text around the first match, or its start when only the title matches. */
function snippet(text: string, query: string) {
  const phrase = query.toLowerCase().trim();
  const lower = text.toLowerCase();
  const word = lower.includes(phrase) ? phrase : phrase.split(/\s+/).find(part => lower.includes(part)) ?? '';
  const at = word ? lower.indexOf(word) : 0;
  const start = at > 40 ? text.indexOf(' ', at - 40) + 1 : 0;
  const cut = (start ? '…' : '') + text.slice(start, start + 120) + (text.length > start + 120 ? '…' : '');
  return highlight(cut, word);
}
function highlight(text: string, word: string) {
  const hit = word ? text.toLowerCase().indexOf(word.toLowerCase()) : -1;
  return hit < 0 ? text : <>{text.slice(0, hit)}<mark>{text.slice(hit, hit + word.length)}</mark>{text.slice(hit + word.length)}</>;
}

const SHOWN = 8;
/** The header search: `/` focuses it, arrows move, Enter opens, Esc closes. Results float over the page. */
export function SiteSearch(props: { base: string }) {
  const [used, setUsed] = createSignal(false);
  // Built on the first focus, and again when the reference text arrives.
  const index = createMemo(() => { docsVersion(); return used() ? buildIndex(props.base) : []; });
  const [query, setQuery] = createSignal('');
  const [active, setActive] = createSignal(0);
  const [open, setOpen] = createSignal(false);
  const matches = createMemo(() => query().trim() ? search(index(), query()) : []);
  const results = () => matches().slice(0, SHOWN);
  let input!: HTMLInputElement;
  let box!: HTMLDivElement;

  onMount(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if ((event.key === '/' && !/INPUT|TEXTAREA/.test(target.tagName)) || (event.key === 'k' && (event.metaKey || event.ctrlKey))) {
        event.preventDefault();
        input.focus();
      }
    };
    const onDown = (event: PointerEvent) => { if (!box.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('keydown', onKey);
    document.addEventListener('pointerdown', onDown);
    onCleanup(() => { document.removeEventListener('keydown', onKey); document.removeEventListener('pointerdown', onDown); });
  });

  const go = (entry: Entry | undefined) => {
    if (!entry) return;
    setOpen(false);
    input.blur();
    window.location.href = entry.href;
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'ArrowDown') { event.preventDefault(); setActive(i => Math.min(i + 1, results().length - 1)); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setActive(i => Math.max(i - 1, 0)); }
    else if (event.key === 'Enter') { event.preventDefault(); go(results()[active()]); }
    else if (event.key === 'Escape') { event.preventDefault(); setQuery(''); setOpen(false); input.blur(); }
  };

  return <div class="site-search" ref={box}>
    <Search size={14} aria-hidden="true"/>
    <input ref={input} type="search" placeholder="Search docs, commands, rules, metrics" aria-label="Search the site" data-site-search
      role="combobox" aria-expanded={open() && !!query().trim()} aria-controls="site-search-results" aria-autocomplete="list"
      value={query()} onInput={event => { setQuery(event.currentTarget.value); setActive(0); setOpen(true); }}
      onFocus={() => { setUsed(true); setOpen(true); void loadRepoDocs(); }} onKeyDown={onKeyDown}/>
    <kbd aria-hidden="true">/</kbd>
    <Show when={open() && query().trim()}>
      <div class="site-results" id="site-search-results" role="listbox">
        <Show when={results().length} fallback={<p class="site-empty">Nothing matches “{query()}”. Try “complexity”, “ratchet” or “N/A”.</p>}>
          <For each={results()}>{(entry, i) => <a href={entry.href} role="option" data-search-result={entry.slug} aria-selected={i() === active()} classList={{ active: i() === active() }}
            onPointerMove={() => setActive(i())} onClick={() => setOpen(false)}>
            <span class="site-result-head"><strong>{highlight(entry.title, query().trim())}</strong><small>{entry.kind}</small></span>
            <span class="site-result-text">{snippet(entry.text, query())}</span>
          </a>}</For>
          <Show when={matches().length > SHOWN}><p class="site-more">{SHOWN} of {matches().length} matches. Add a word to narrow the list.</p></Show>
        </Show>
      </div>
    </Show>
  </div>;
}
