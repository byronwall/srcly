/**
 * Files from the repository's docs/ folder that the site publishes as they are.
 * The site reads them when it builds, so there is no copy to keep in step.
 */
export type RepoDoc = { slug: string; file: string; title: string; description: string; group: 'Reference' | 'How it works' | 'Project' };

export const repoDocs: RepoDoc[] = [
  { slug: 'rule-packs', file: 'rule-packs/README.md', title: 'Your own rules', description: 'Run your own ast-grep rules as a findings checker.', group: 'Reference' },
  { slug: 'mutation-reference', file: 'mutation.md', title: 'Mutation testing in full', description: 'Every mutant srcly writes, the ranking rules, the runners and the JSON fields.', group: 'Reference' },
  { slug: 'journeys-reference', file: 'journeys/README.md', title: 'Journey map files', description: 'Every field of a journey map, every check, the table of odds and the proposal format.', group: 'Reference' },
  { slug: 'capabilities-reference', file: 'capabilities.md', title: 'Capability map files', description: 'Every field of a capabilities file, every check, and the commands that edit it.', group: 'Reference' },
  { slug: 'dataflow-coverage', file: 'dataflow-coverage.md', title: 'Data-flow coverage', description: 'What the data-flow engine follows, and how that coverage is measured.', group: 'How it works' },
  { slug: 'dataflow-engine', file: 'dataflow-engine.md', title: 'Data-flow engine', description: 'The design rules of the data-flow engine and the decisions behind them.', group: 'How it works' },
  { slug: 'code-map', file: 'CODE_MAP.md', title: 'Code map', description: 'Find the files behind each srcly feature.', group: 'Project' },
  { slug: 'adding-a-metric', file: 'adding-a-metric.md', title: 'Add a metric', description: 'Take a new metric from the analyzer to the API and every view.', group: 'Project' },
  { slug: 'measured-jobs', file: 'journeys/measured-jobs.md', title: 'Measured jobs', description: 'Jobs that agents tried in the running srcly app, and how many they finished.', group: 'Project' },
  { slug: 'releases', file: 'releases.md', title: 'Releases', description: 'How a pull request becomes a published srcly version.', group: 'Project' },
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
