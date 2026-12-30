import { For, Show, createEffect, createSignal, onCleanup, onMount } from 'solid-js';
import { BookOpen, ChevronDown, ChevronLeft, ChevronRight, ExternalLink } from 'lucide-solid';
import { CopyButton, copy } from './copy';
import { docKey, docs } from './docsSource';
import { Landing } from './Landing';
import { renderDoc } from './markdown';
import { docPath, groups, pages, type Page } from './pages';
import { repoDocs } from './repoDocs';
import { ScreenshotViewer } from './ScreenshotViewer';
import { Footer, Header } from './SiteChrome';

const base = import.meta.env.BASE_URL;

export default function App(props: { path?: string }) {
  const pathname = props.path ?? '/';
  const localPath = pathname.startsWith(base) ? pathname.slice(base.length) : pathname.replace(/^\//, '');
  const normalizedPath = localPath.replace(/^\/+|\/+$/g, '');
  if (normalizedPath === '' || normalizedPath === 'index.html') return <Landing base={base}/>;
  if (normalizedPath === 'docs') return <DocsPage page={pages[0]} base={base}/>;
  const slug = normalizedPath.startsWith('docs/') ? normalizedPath.slice(5) : '';
  const page = pages.find(item => item.slug === slug);
  if (page) return <DocsPage page={page} base={base}/>;
  return <NotFound base={base}/>;
}

function DocsPage(props: { page: Page; base: string }) {
  const source = docs[docKey(props.page.slug)];
  const { html, headings } = renderDoc(source, props.base);
  const link = (page: Page) => `${props.base}${docPath(page.slug)}`;
  const [menuOpen, setMenuOpen] = createSignal(false);
  const [current, setCurrent] = createSignal(headings[0]?.id ?? '');
  const index = pages.indexOf(props.page);
  const previous = pages[index - 1];
  const next = pages[index + 1];
  let toc!: HTMLElement;
  let sidebar!: HTMLElement;

  onMount(() => {
    // The heading in view is the last one above a line 30% down the window. After a click on a link, that link
    // stays marked until the reader scrolls. At the end of the page, the last heading is in view.
    const targets = headings.map(heading => document.getElementById(heading.id)!);
    let picked = false;
    const mark = () => {
      if (picked || !targets.length) return;
      const atEnd = innerHeight + scrollY >= document.documentElement.scrollHeight - 4;
      const at = atEnd ? targets.length - 1 : targets.findLastIndex(target => target.getBoundingClientRect().top < innerHeight * 0.3);
      setCurrent(targets[Math.max(0, at)].id);
    };
    const pick = () => {
      const id = decodeURIComponent(location.hash.slice(1));
      if (headings.some(heading => heading.id === id)) { picked = true; setCurrent(id); }
    };
    const release = () => { picked = false; };
    pick();
    mark();
    const moves = ['wheel', 'touchmove', 'keydown', 'pointerdown'] as const;
    addEventListener('scroll', mark, { passive: true });
    addEventListener('hashchange', pick);
    moves.forEach(name => addEventListener(name, release, { passive: true }));
    onCleanup(() => {
      removeEventListener('scroll', mark);
      removeEventListener('hashchange', pick);
      moves.forEach(name => removeEventListener(name, release));
    });
    reveal(sidebar, sidebar.querySelector('[aria-current]'));
  });
  createEffect(() => reveal(toc, toc.querySelector(`[href="#${current()}"]`)));

  const nav = () => <For each={groups}>{group => <section class="nav-group"><h2>{group.title}</h2>
    <For each={group.pages}>{page => <a class="side-link" classList={{ current: page === props.page }} href={link(page)} aria-current={page === props.page ? 'page' : undefined}>{page.title}</a>}</For>
  </section>}</For>;

  return <ScreenshotViewer>
    <div class="site-shell docs-shell">
      <Header base={props.base} active={props.page.slug === 'changelog' ? 'changelog' : 'docs'}/>
      <a class="skip-link" href="#article">Skip to guide</a>
      <div class="docs-layout">
        <nav class="docs-sidebar" aria-label="Documentation" ref={sidebar}>{nav()}</nav>
        <main id="article" class="docs-article">
          <div class="mobile-doc-tools">
            <button type="button" class="topics-toggle" data-topics-toggle aria-expanded={menuOpen()} onClick={() => setMenuOpen(!menuOpen())}><BookOpen size={16}/> All pages <ChevronDown size={15} classList={{ rotated: menuOpen() }}/></button>
            <Show when={menuOpen()}><div class="mobile-topics" data-mobile-topics>{nav()}</div></Show>
          </div>
          <div class="article-head">
            <div><h1>{props.page.title}</h1><p class="article-summary">{props.page.description}</p></div>
            <div class="article-links">
              <CopyButton class="page-copy" label="Copy as Markdown" text={async () => (await fetch(`${link(props.page)}index.md`)).text()}/>
              <a class="edit-link" href={`https://github.com/byronwall/srcly/blob/main/${sourceFile(props.page.slug)}`} target="_blank" rel="noreferrer">Source <ExternalLink size={13}/></a>
            </div>
          </div>
          <div class="article-grid">
            <article class="markdown" innerHTML={html} onClick={event => {
              const button = (event.target as Element).closest<HTMLButtonElement>('.code-copy');
              const code = button?.closest('.code-wrap')?.querySelector('code');
              if (button && code) void copy(button, code.textContent ?? '');
            }}/>
            <nav class="toc" aria-label="On this page" ref={toc}><h2>On this page</h2><For each={headings}>{heading => <a classList={{ indent: heading.depth === 3, current: heading.id === current() }} href={`#${heading.id}`}>{heading.title}</a>}</For></nav>
          </div>
          <nav class="page-nav" aria-label="Next and previous page">
            <Show when={previous}><a href={link(previous)}><ChevronLeft size={15}/><span><small>Previous</small><strong>{previous.title}</strong></span></a></Show>
            <Show when={next}><a class="next-page" href={link(next)}><span><small>Next</small><strong>{next.title}</strong></span><ChevronRight size={15}/></a></Show>
          </nav>
        </main>
      </div>
      <Footer base={props.base}/>
    </div>
  </ScreenshotViewer>;
}

/** Scroll a list so that its current link shows, without moving the page. */
function reveal(list: HTMLElement, link: Element | null) {
  if (!link) return;
  const box = list.getBoundingClientRect();
  const row = link.getBoundingClientRect();
  if (row.top < box.top + 30 || row.bottom > box.bottom - 10) list.scrollTop += row.top - box.top - box.height / 2;
}

/** The file a page comes from, relative to the repository root. */
function sourceFile(slug: string) {
  if (slug === 'changelog') return 'CHANGELOG.md';
  const doc = repoDocs.find(item => item.slug === slug);
  return doc ? `docs/${doc.file}` : `site/src/docs/pages/${slug}.md`;
}

function NotFound(props: { base: string }) {
  return <div class="site-shell"><Header base={props.base}/><main class="not-found"><h1>This page is not here.</h1><p>Choose a guide from the documentation.</p><a class="text-link" href={`${props.base}docs/`}>Open the docs <ChevronRight size={15}/></a></main><Footer base={props.base}/></div>;
}
