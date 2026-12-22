import changelogRaw from '../../CHANGELOG.md?raw';
import { changelogMarkdown } from './changelog';

const pages = import.meta.glob('./docs/pages/*.md', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;

/** Every guide as Markdown, by path. The changelog comes from the repository's CHANGELOG.md. */
export const docs: Record<string, string> = { ...pages, './docs/pages/changelog.md': changelogMarkdown(changelogRaw) };
