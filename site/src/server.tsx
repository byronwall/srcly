import { renderToString } from "solid-js/web";
import App from "./App";
import { docKey, docs, loadDoc, loadRepoDocs } from "./docsSource";
import { metricTables } from "./generated";
import { groups, docPath, moved } from "./pages";
import { repoDocs } from "./repoDocs";

// The server build renders every page, so it loads all text. The browser loads these pages only when it needs them.
await Promise.all([loadDoc("changelog"), loadRepoDocs()]);

/** Every docs page in reading order, with its Markdown. `repo` marks a file from docs/. */
export const pages = groups.flatMap((group) => group.pages.map((page) => ({ ...page, group: group.title, repo: repoDocs.some((doc) => doc.slug === page.slug), route: docPath(page.slug), markdown: docs[docKey(page.slug)] })));
export { metricTables, moved };

export function renderPage(path: string) {
  return renderToString(() => <App path={path} />);
}
