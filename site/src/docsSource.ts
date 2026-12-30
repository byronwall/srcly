import { createSignal } from 'solid-js';
import { fill } from './generated';
import { repoDocs, repoMarkdown } from './repoDocs';

const pages = import.meta.glob('./docs/pages/*.md', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
// Each file is its own chunk. Keep these patterns in step with the files that repoDocs.ts names.
const repoFiles = import.meta.glob([
  '../../docs/{mutation,capabilities,dataflow-coverage,dataflow-engine,CODE_MAP,adding-a-metric,releases}.md',
  '../../docs/journeys/*.md',
  '../../docs/rule-packs/README.md',
], { query: '?raw', import: 'default' }) as Record<string, () => Promise<string>>;

export const docKey = (slug: string) => `./docs/pages/${slug}.md`;
export const CHANGELOG_KEY = docKey('changelog');

/** Every loaded page as Markdown, by path. The changelog and the repository docs are missing until something loads them. */
export const docs: Record<string, string> = Object.fromEntries(Object.entries(pages).map(([path, text]) => [path, fill(text)]));

const [docsVersion, setDocsVersion] = createSignal(0);
/** Changes when more pages load. Read it before `docs` in a memo. */
export { docsVersion };

/** Load the text of one page that the main bundle does not carry. Does nothing for a guide. */
export async function loadDoc(slug: string) {
  if (docs[docKey(slug)]) return;
  if (slug === 'changelog') docs[CHANGELOG_KEY] = (await import('./changelogDoc')).changelogText;
  const doc = repoDocs.find(item => item.slug === slug);
  if (doc) docs[docKey(slug)] = repoMarkdown(doc, await repoFiles[`../../docs/${doc.file}`]());
}

/** Load every repository doc, so that search covers them. The search boxes call it on first focus. */
export async function loadRepoDocs() {
  if (repoDocs.every(doc => docs[docKey(doc.slug)])) return;
  await Promise.all(repoDocs.map(doc => loadDoc(doc.slug)));
  setDocsVersion(version => version + 1);
}
