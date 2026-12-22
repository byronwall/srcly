import changelogRaw from '../../CHANGELOG.md?raw';
import { changelogMarkdown } from './changelog';

/** The Changelog page as Markdown, built from the repository's CHANGELOG.md. Only the changelog route loads this module. */
export const changelogText = changelogMarkdown(changelogRaw);
