import { renderToString } from "solid-js/web";
import App from "./App";
import { docKey, docs, loadDoc, loadRepoDocs } from "./docsSource";
import { repoDocs as entries } from "./repoDocs";

// The server build renders every page, so it loads all text. The browser loads these pages only when it needs them.
await Promise.all([loadDoc("changelog"), loadRepoDocs()]);

/** The pages that are not files in src/docs/pages, as Markdown, so the build can write their index.md and the llms files. */
export const changelog = docs[docKey("changelog")];
export const repoDocs = entries.map((doc) => ({ ...doc, markdown: docs[docKey(doc.slug)] }));

export function renderPage(path: string) {
  return renderToString(() => <App path={path} />);
}
