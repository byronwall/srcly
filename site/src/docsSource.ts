const pages = import.meta.glob('./docs/pages/*.md', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;

export const CHANGELOG_KEY = './docs/pages/changelog.md';

/** Every guide as Markdown, by path. The changelog is missing until `loadChangelog` runs (the server build adds it too). */
export const docs: Record<string, string> = { ...pages };

/** Load the changelog, built from CHANGELOG.md, into `docs`. It is a separate chunk, so the other pages do not carry it. */
export async function loadChangelog() {
  docs[CHANGELOG_KEY] = (await import('./changelogDoc')).changelogText;
}
