import { renderToString } from "solid-js/web";
import App from "./App";
import { docs } from "./docsSource";

/** The changelog page as Markdown, so the build can write its index.md and the llms files. */
export const changelog = docs["./docs/pages/changelog.md"];

export function renderPage(path: string) {
  return renderToString(() => <App path={path} />);
}
