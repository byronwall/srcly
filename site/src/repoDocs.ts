/**
 * Files from the repository's docs/ folder that the site publishes as they are.
 * The site reads them when it builds, so there is no copy to keep in step.
 */
export type RepoDoc = { slug: string; file: string; title: string; description: string; group: 'Reference' | 'Contribute' };

export const repoDocs: RepoDoc[] = [
  { slug: 'reference', file: 'reference.md', title: 'Commands in depth', description: 'How the headless commands, report files, caching and the app\'s API behave.', group: 'Reference' },
  { slug: 'mutation-reference', file: 'mutation.md', title: 'Mutation testing reference', description: 'Every mutant srcly writes, the ranking rules, the runners and the JSON fields.', group: 'Reference' },
  { slug: 'journeys-reference', file: 'journeys/README.md', title: 'Journeys reference', description: 'Every field of a journey map, every check, the table of odds and the proposal format.', group: 'Reference' },
  { slug: 'capabilities', file: 'capabilities.md', title: 'Capabilities files', description: 'State what a product does, and tie each promise to its code and tests.', group: 'Reference' },
  { slug: 'rule-packs', file: 'rule-packs/README.md', title: 'Rule packs', description: 'Run your own ast-grep rules as a findings checker.', group: 'Reference' },
  { slug: 'dataflow-coverage', file: 'dataflow-coverage.md', title: 'Data-flow coverage', description: 'What the data-flow engine follows, and how that coverage is measured.', group: 'Reference' },
  { slug: 'dataflow-engine', file: 'dataflow-engine.md', title: 'Data-flow engine', description: 'The design rules of the data-flow engine and the decisions behind them.', group: 'Contribute' },
  { slug: 'code-map', file: 'CODE_MAP.md', title: 'Code map', description: 'Find the files behind each srcly feature.', group: 'Contribute' },
  { slug: 'adding-a-metric', file: 'adding-a-metric.md', title: 'Add a metric', description: 'Take a new metric from the analyzer to the API and every view.', group: 'Contribute' },
  { slug: 'measured-jobs', file: 'journeys/measured-jobs.md', title: 'Measured jobs', description: 'Jobs that agents tried in the running srcly app, and how many they finished.', group: 'Contribute' },
  { slug: 'releases', file: 'releases.md', title: 'Releases', description: 'How a pull request becomes a published srcly version.', group: 'Contribute' },
];

const blob = 'https://github.com/byronwall/srcly/blob/main/';

/** Point relative links at the site's page for that file, or at the file on GitHub when the site has no page for it. */
export function repoMarkdown(doc: RepoDoc, raw: string): string {
  return raw.replace(/\]\((?![a-z]+:|#|\/)([^)#\s]+)(#[^)\s]+)?\)/gi, (_match, target: string, hash = '') => {
    const path = new URL(target, `file:///docs/${doc.file}`).pathname.slice(1);
    const page = repoDocs.find(item => `docs/${item.file}` === path);
    return page ? `](../${page.slug}/${hash})` : `](${blob}${path}${hash})`;
  });
}
