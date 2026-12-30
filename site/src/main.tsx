import { render } from 'solid-js/web';
import App from './App';
import { loadDoc } from './docsSource';
import './site.css';

const root = document.getElementById('root');
if (root) {
  // The changelog and the repository docs are separate chunks, so only their own pages load them.
  const slug = window.location.pathname.match(/\/docs\/([\w-]+)\/?$/)?.[1];
  if (slug) await loadDoc(slug);
  root.replaceChildren();
  render(() => <App path={window.location.pathname} />, root);
}
