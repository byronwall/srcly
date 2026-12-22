import { render } from 'solid-js/web';
import App from './App';
import { loadChangelog } from './docsSource';
import './site.css';

const root = document.getElementById('root');
if (root) {
  // Only the changelog page needs CHANGELOG.md, so only that page loads it.
  if (/\/docs\/changelog\/?$/.test(window.location.pathname)) await loadChangelog();
  root.replaceChildren();
  render(() => <App path={window.location.pathname} />, root);
}
