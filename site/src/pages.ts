import { repoDocs } from './repoDocs';

export type Page = { slug: string; title: string; description: string };
export type Group = { title: string; pages: Page[] };

const repo = (group: 'Reference' | 'How it works' | 'Project'): Page[] =>
  repoDocs.filter(doc => doc.group === group).map(({ slug, title, description }) => ({ slug, title, description }));

/** Every docs page, in reading order. The navigation, the previous and next links, the search and the prerender all read this list. */
export const groups: Group[] = [
  { title: 'Start', pages: [
    { slug: 'overview', title: 'What do you want to do?', description: 'Find the view or the command that answers your question.' },
    { slug: 'get-started', title: 'Get started', description: 'Scan a repository, read the map and open the code that matters.' },
  ] },
  { title: 'Guides', pages: [
    { slug: 'explore', title: 'Explore a codebase', description: 'Pick a view for your question, and read what it shows.' },
    { slug: 'changes', title: 'Review changes', description: 'See the code a branch or a week of work edited, and what to review first.' },
    { slug: 'findings', title: 'Work through findings', description: 'Read the list, trust it as far as its checks ran, and fix what is safe to fix.' },
    { slug: 'data-flow', title: 'Trace a value', description: 'Follow a value to where it comes from and what a change to it can reach.' },
    { slug: 'mutation', title: 'Test your tests', description: 'Find changed code that no test checks, and edits that no test needs.' },
    { slug: 'journeys', title: 'Map user journeys', description: 'Map how people get a job done in an app, and keep the map in step with the code.' },
    { slug: 'capabilities', title: 'Map capabilities', description: 'Tie each promise your product makes to its code and tests.' },
    { slug: 'reports', title: 'Agents and CI', description: 'Give srcly to a coding agent, and stop a build when the code gets worse.' },
  ] },
  { title: 'Reference', pages: [
    { slug: 'cli', title: 'Commands', description: 'Every command and every flag.' },
    { slug: 'rules', title: 'Rules', description: 'Every srcly rule, with code that breaks it.' },
    { slug: 'metrics', title: 'Metrics', description: 'Every metric, how a folder combines it, and what N/A means.' },
    { slug: 'configuration', title: 'Configuration', description: 'Every table in srcly.toml, and every environment variable.' },
    ...repo('Reference'),
  ] },
  { title: 'How it works', pages: [
    { slug: 'scan', title: 'How a scan works', description: 'The files srcly reads, what each language gets, the cache and the local API.' },
    { slug: 'design', title: 'Design decisions', description: 'The choices behind srcly, and what each one costs.' },
    ...repo('How it works'),
  ] },
  { title: 'Project', pages: [
    ...repo('Project'),
    { slug: 'changelog', title: 'Changelog', description: 'What shipped in each release, newest first.' },
  ] },
];
export const pages = groups.flatMap(group => group.pages);

/** Old page → the page that replaced it. The build writes a redirect for each. */
export const moved: Record<string, string> = { tour: 'get-started', reference: 'cli' };

export const docPath = (slug: string) => (slug === 'overview' ? 'docs/' : `docs/${slug}/`);
