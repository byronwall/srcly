import { renderToString } from "solid-js/web";
import App from "./App";
import { CHANGELOG_KEY, docs } from "./docsSource";
import { changelogText } from "./changelogDoc";

// The server build renders every page, so it carries the changelog. The browser loads it only on its own page.
docs[CHANGELOG_KEY] = changelogText;

/** The changelog page as Markdown, so the build can write its index.md and the llms files. */
export const changelog = changelogText;

export function renderPage(path: string) {
  return renderToString(() => <App path={path} />);
}
