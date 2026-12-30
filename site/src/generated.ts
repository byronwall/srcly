import catalog from './data/catalog.json';
import commands from './data/commands.json';
import rules from './data/rules.json';

/**
 * Tables that come from srcly itself. A page asks for one with an HTML comment on its own line:
 *   <!-- flags: report -->   the flags of one command
 *   <!-- rules: bug -->      srcly's rules at one level (bug, dead or style)
 *   <!-- metrics -->         every metric, by group
 *   <!-- presets -->         the 2×2 presets
 * `scripts/reference-data.mjs` writes the commands and the rules. server/tests/test_site_reference.py fails when they are out of date.
 */
type Flag = { name: string; help: string; positional: boolean; required?: boolean; takes_value?: boolean; choices?: string[]; default?: unknown };
export const commandList = commands as { command: string; help: string; flags: Flag[] }[];
export const ruleList = rules as { rule: string; stakes: string; finds: string }[];

/** Text for a table cell: `|` and `<` are safe outside code, and a flag reads as code. */
const cell = (text: string) => text.split(/(`[^`]*`)/).map((part, i) => i % 2 ? part
  : part.replace(/</g, '&lt;').replace(/(^|[\s(+])(--[a-z][a-z-]*)/g, '$1`$2`')).join('').replace(/\|/g, '\\|').replace(/\n/g, ' ');

function flagRow(flag: Flag) {
  const name = flag.name === '--' ? '-- <test command>' : flag.name;
  const label = `\`${name}\`${flag.required ? ' (required)' : ''}`;
  const plain = flag.help.replace(/\s*\((?:the )?default[^()]*\)/i, '');
  const choices = !flag.choices ? '' : flag.choices.length > 8 ? ' Takes a [metric](../metrics/#every-metric) ID.' : ` One of ${flag.choices.map(choice => `\`${choice}\``).join(', ')}.`;
  const value = Array.isArray(flag.default) ? flag.default.join(', ') : flag.default;
  return `| ${label.replace(/\|/g, '\\|')} | ${value === undefined || value === '' ? '' : `\`${value}\``} | ${cell(plain)}${choices} |`;
}

export function flagTable(name: string) {
  const command = commandList.find(item => item.command === `srcly ${name}`);
  if (!command) throw new Error(`No srcly command named ${name}`);
  return ['| Argument | Default | What it does |', '| --- | --- | --- |', ...command.flags.map(flagRow)].join('\n');
}

const ruleTable = (stakes: string) => ['| Rule | What it finds |', '| --- | --- |',
  ...ruleList.filter(item => item.stakes === stakes).map(item => `| [\`${item.rule}\`](#${item.rule}) | ${cell(item.finds)[0].toUpperCase()}${cell(item.finds).slice(1)}. |`)].join('\n');

const rollup = (metric: (typeof catalog.metrics)[number]) =>
  metric.aggregation === 'max' ? (metric.witness ? 'max, named' : 'max') : metric.aggregation === 'mean' ? 'average' : 'sum';
const NAMES: Record<string, string> = { ts: 'TS', tsx: 'TSX', js: 'JS', jsx: 'JSX', python: 'Python', code: 'other code', markdown: 'Markdown', astro: 'Astro', svelte: 'Svelte', vue: 'Vue' };

export const metricTables = () => catalog.groups.map(group => [
  `### ${group.id}`, '', group.description, '',
  '| Metric | ID | Rollup | Files | What it measures |', '| --- | --- | --- | --- | --- |',
  ...catalog.metrics.filter(metric => metric.group === group.id).map(metric =>
    `| ${metric.label} | \`${metric.id}\` | ${rollup(metric)} | ${metric.languages?.map(id => NAMES[id] ?? id).join(', ') || 'any file'} | ${cell(metric.description)} |`),
].join('\n')).join('\n\n');

const presetTable = () => ['| Preset | Axes | Points | Quadrants |', '| --- | --- | --- | --- |',
  ...catalog.presets.map(preset => `| **${preset.label}** (\`${preset.id}\`) | ${preset.x} × ${preset.y} | ${preset.cohorts.join(', ')} | ${preset.quadrants.map(quadrant => quadrant.name).join(' · ')} |`)].join('\n');

export function fill(markdown: string) {
  return markdown.replace(/^<!-- (flags|rules|metrics|presets)(?:: ([\w -]+))? -->$/gm, (_match, kind: string, name = '') =>
    kind === 'flags' ? flagTable(name.trim()) : kind === 'rules' ? ruleTable(name.trim()) : kind === 'metrics' ? metricTables() : presetTable());
}
