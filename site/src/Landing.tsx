import { ArrowRight, ExternalLink } from 'lucide-solid';
import { For, Show, createSignal, onCleanup, type JSX } from 'solid-js';
import { marked } from 'marked';
import { Footer, Header } from './SiteChrome';
import { ScreenshotViewer } from './ScreenshotViewer';
import { Scope } from './Scope';
import { MAP_METRICS, SourceTreemap, signalFor, type Band, type MapMetric, type Tile } from './treemap';
import { Architecture } from './Architecture';
import { COMMANDS } from './commands';
import catalog from './data/catalog.json';
import meta from './data/meta.json';
import cli from './data/cli.json';

const num = (value: number) => value.toLocaleString('en-US');
const sections: [string, string][] = [
  ['start', 'Install'],
  ['read', 'Treemap'],
  ['views', 'Views'],
  ['workflows', 'Workflows'],
  ['cli', 'Command line'],
  ['agents', 'Agents'],
  ['reference', 'Reference'],
  ['built', 'How I built it'],
];
export function Landing(props: { base: string }) {
  const doc = (slug: string) => `${props.base}docs/${slug}/`;
  const shot = (name: string) => `${props.base}screenshots/${name}.jpg`;
  const [metric, setMetric] = createSignal<MapMetric>(MAP_METRICS[0]);
  const [hovered, setHovered] = createSignal<Tile>();
  return <ScreenshotViewer><div class="site-shell landing-shell">
    <a class="skip-link" href="#main">Skip to content</a>
    <Header base={props.base}/>
    <nav class="pathbar" aria-label="Sections">
      <For each={sections}>{([id, label]) => <a href={`#${id}`}>{label}</a>}</For>
    </nav>
    <main id="main">
      <section class="hero scope" id="top" aria-labelledby="hero-title">
        <div class="hero-map">
          <SourceTreemap width={1400} height={640} depth={8} class="map-wide" metric={metric} onHover={setHovered}/>
          <SourceTreemap width={390} height={460} depth={8} class="map-narrow" metric={metric} onHover={setHovered}/>
          <div class="hero-label">
            <h1 id="hero-title">See where the code gets hard.</h1>
            <p class="hero-deck">srcly draws a repository as a map of its folders, files and functions, and marks the few worth a look.</p>
            <div class="hero-actions">
              <CopyCommand text="uvx srcly"/>
              <a class="button" href="#start">Get started <ArrowRight size={15}/></a>
            </div>
            <p class="hero-note">Runs on your machine. No account and no upload.</p>
          </div>
        </div>
        <footer class="hero-legend">
          <p class="readout">
            <Show when={hovered()} fallback={<>srcly's own code. Area is lines of code.</>}>
              {tile => <><code class="readout-path">{tile().path}{tile().folder ? '/' : ''}</code><span class="readout-num">{num(tile().node.l)} LOC</span><For each={MAP_METRICS}>{m => <span class="readout-num">{tile().node[m.key] === undefined ? `${m.unit} N/A` : `${num(tile().node[m.key]!)} ${m.unit}`}</span>}</For></>}
            </Show>
          </p>
          <div class="metric-switch" role="radiogroup" aria-label="Color the map by">
            <For each={MAP_METRICS}>{m => <button type="button" role="radio" aria-checked={metric().key === m.key} classList={{ on: metric().key === m.key }} onClick={() => setMetric(m)}>{m.label}</button>}</For>
          </div>
          <Legend metric={metric()}/>
        </footer>
      </section>

      <Scope id="start" title="Install and first run"
        lead={<>Run srcly with <a href="https://docs.astral.sh/uv/" target="_blank" rel="noreferrer">uv</a>, which also gets Python 3.13 if you need it.</>}>
        <ol class="steps">
          <li>
            <h3>Run it in a repository</h3>
            <pre><code>{'uvx srcly\nuvx srcly .\nuvx srcly ~/code/app'}</code></pre>
            <p>With no path, srcly scans the whole Git repository. <code>.</code> scans only the current folder.</p>
          </li>
          <li>
            <h3>Use the browser tab it opens</h3>
            <p>Keep the terminal open. <code>Ctrl+C</code> stops srcly. <code>--port</code> and <code>--host</code> change the address.</p>
          </li>
          <li>
            <h3>Wait for one scan</h3>
            <p>srcly saves the result in your user cache folder, never in the repository. It scans again only when a file changes.</p>
            <p>A repository of {num(meta.files)} files takes about ten seconds on a laptop.</p>
          </li>
        </ol>
        <p class="aside">Data flow needs Node.js 18 or newer on <code>PATH</code>. Lint and type checks use the project's own <code>tsc</code> and <code>eslint</code> when <code>node_modules</code> has them, and the bundled <code>ruff</code> for Python. <a href={doc('get-started')}>Full setup guide</a></p>
      </Scope>

      <Scope id="read" title="How to read the treemap"
        lead="A folder holds files, a file holds functions, and a function holds its nested scopes.">
        <div class="read-grid">
          <figure class="read-map">
            <SourceTreemap width={640} height={420} depth={8} root="client/src" class="map-detail"/>
            <figcaption>The files in <code>client/src</code>, colored by their most complex function.</figcaption>
          </figure>
          <dl class="defs">
            <dt>Area</dt>
            <dd>Lines of code, without blank lines and comments. A function's own lines, outside its nested scopes, show as a <code>(body)</code> tile.</dd>
            <dt>Color</dt>
            <dd>The metric you pick in the <b>Color</b> menu. Red marks the hottest 3% of the code and yellow the next 5%. A value must also pass a floor (for complexity, 10 for red), so a clean folder shows no color.</dd>
            <dt>Gray</dt>
            <dd>N/A: the metric does not apply to that file, or its tool did not run. The tooltip gives the reason.</dd>
            <dt>Folders</dt>
            <dd>A folder shows the worst color of the files it holds. Its LOC is a sum, and its complexity is the maximum.</dd>
            <dt>Moving</dt>
            <dd>Double-click a folder to zoom in, and use the browser's Back button to go up. ⌘-click a file to open its source.</dd>
          </dl>
        </div>
      </Scope>

      <Scope id="views" title="The views">
        <div class="views">
          <View shot={shot('treemap')} title="Treemap and explorer" guide={doc('explore')}
            alt="srcly's treemap of its own repository, colored by maximum complexity, beside the explorer tree.">
            <p>The explorer lists the same tree as the map, with sortable columns for each metric.</p>
          </View>
          <View shot={shot('hotspots')} title="Hot Spots" guide={doc('explore')}
            alt="The Hot Spots list ranking srcly's files by complexity beside the treemap.">
            <p>Ranks files and functions worst first by the metrics you pick.</p>
          </View>
          <View shot={shot('quadrant')} title="2×2" guide={doc('explore')}
            alt="The Activity 2×2 of srcly's files, complexity against commits, with the Hot mess quadrant selected.">
            <p>Plots two metrics against each other and names the four quadrants. Drag a cut-off line to move items between quadrants.</p>
          </View>
          <View shot={shot('code-inspector')} title="Code viewer" guide={doc('findings')}
            alt="The code viewer showing buildViewModel, the most complex function in srcly, with its metrics and marked lines.">
            <p>Shows the source with its metrics and findings. Click a metric to mark its lines in the code, such as each branch that adds to complexity.</p>
          </View>
          <View shot={shot('graph')} title="Graph: imports" guide={doc('explore')}
            alt="The import graph centered on srcly's treemap folder, with importers on the left and imports on the right.">
            <p>Shows what imports a folder or file on the left, and what it imports on the right. Reads TypeScript and Python.</p>
          </View>
          <View shot={shot('symbols')} title="Graph: symbols" guide={doc('explore')}
            alt="Symbols mode centered on NotePage in the symbol-graph example, with its references and the inspector.">
            <p>Shows what refers to one function, class or component, and what it refers to. It can draw the path between two symbols and mark dead code.</p>
          </View>
          <View shot={shot('data-flow')} title="Graph: data flow" guide={doc('data-flow')}
            alt="A data-flow trace from the NotePage route in the symbol-graph example, with where the trace stops in the inspector.">
            <p>Traces how a value moves through calls, forward or backward, from a route, a function or one expression.</p>
          </View>
          <View shot={shot('compare')} title="Compare" guide={doc('reports')}
            alt="Compare mode for srcly pull request 354: 6 risk metrics worse, 1 better, with the changed files and SymbolInspector.tsx selected.">
            <p>Shows which metrics a PR, branch or worktree made worse or better, file by file. Step through a PR one commit at a time.</p>
          </View>
        </div>
        <p class="aside">The app also has <a href={doc('findings')}>Findings</a>, <a href={doc('changes')}>Changes</a>, <a href={doc('explore')}>Flows</a>, <a href={doc('explore')}>Capabilities</a> and <a href={doc('journeys')}>Journeys</a> views.</p>
      </Scope>

      <Scope id="workflows" title="Common workflows">
        <div class="workflows">
          <Workflow title="Find the refactor that pays off first">
            <li>Set <b>Color</b> to <i>Complexity (max)</i> and look for red inside big tiles.</li>
            <li>Open <b>Hot Spots</b> and ⌘-click the top row. The code viewer opens on the function that sets the value.</li>
            <li>Switch to <b>2×2</b> with the <i>Activity</i> preset. Files in <i>Hot mess</i> are complex and change often.</li>
          </Workflow>
          <Workflow title="Review what a pull request did">
            <li>Click <b>Compare</b> and pick the PR, or run <code>uvx srcly compare main pr:42</code>.</li>
            <li>Read the risk metrics that got worse, then the changed files. The <b>Dependencies</b> tab shows the import graph before and after.</li>
          </Workflow>
          <Workflow title="Check that tests cover a change">
            <li>Run <code>uvx srcly mutate --changed --base main -- pnpm vitest run</code> with your own test runner.</li>
            <li>srcly breaks each statement you changed, one at a time, and lists the breaks that no test noticed.</li>
            <li>Add a test, then run the printed ID with <code>--replay</code>. The <a href={doc('mutation')}>mutation testing guide</a> explains the result.</li>
          </Workflow>
          <Workflow title="See what a change can reach">
            <li>Run <code>uvx srcly impact src/format.ts --symbol formatPrice</code> before you change a function, field or prop.</li>
            <li>Read the status first. <i>partial</i> means that some paths stop before the proof is complete.</li>
            <li>Read the places it reaches, then run the tests it lists. The <a href={doc('data-flow')}>data flow guide</a> explains the result.</li>
          </Workflow>
          <Workflow title="Stop big files from getting bigger">
            <li><code>report</code> writes <code>size_budget.json</code>: each code file over 5,000 tokens (bytes ÷ 4).</li>
            <li>Add <code>uvx srcly check . --ratchet</code> to a pre-commit hook or CI.</li>
            <li>It exits 1 when a tracked file grows or a new file crosses the line. The baseline only goes down.</li>
          </Workflow>
          <Workflow title="Clean up exports nobody uses">
            <li>Run <code>uvx srcly fix .</code> to print a diff of the safe fixes.</li>
            <li>Add <code>--write</code> to apply them.</li>
            <li>srcly lists unreachable files and never deletes them. A framework can load a file with no import. Reachability follows imports from the entries srcly finds, plus any you add in <code>srcly.toml</code>.</li>
          </Workflow>
        </div>
      </Scope>

      <Scope id="cli" title="Command line"
        lead="These run without the browser. Results go to stdout and progress goes to stderr.">
        <table class="table commands">
          <thead><tr><th>Command</th><th>What it does</th></tr></thead>
          <tbody>
            <For each={COMMANDS}>{([cmd, text]) => <tr><td><code>{cmd}</code></td><td>{text}</td></tr>}</For>
          </tbody>
        </table>
        <div class="outputs">
          <figure class="output">
            <figcaption><code>uvx srcly hotspots . --metric complexity --cohort function --limit 6</code></figcaption>
            <pre><code>{cli.hotspots}</code></pre>
          </figure>
          <figure class="output">
            <figcaption><code>uvx srcly explain . --at client/src/viz/treemap</code></figcaption>
            <div class="rendered" innerHTML={(marked.parse(cli.explain.replace(/^# .+\n+/, '')) as string).replace(/<(\/?)h2>/g, '<$1h4>')}/>
          </figure>
        </div>
        <p class="aside links"><a href={doc('cli')}>Every command and flag</a> <a href={doc('reports')}>What each report file holds</a></p>
      </Scope>

      <Scope id="agents" title="For coding agents"
        lead="An agent can read a ranked report, then open one part of the code at a time.">
        <div class="agent-grid">
          <ol class="agent-steps">
            <li>
              <h3>Write the report</h3>
              <pre><code>uvx srcly report . --out .srcly</code></pre>
              <p>Writes <code>report.md</code>, <code>findings.json</code>, <code>hotspots.json</code>, <code>tree.summary.json</code>, <code>metrics.schema.json</code> and <code>agent-skill.md</code>. The terminal prints the top findings and the next command to run.</p>
            </li>
            <li>
              <h3>Drill in, one scope at a time</h3>
              <pre><code>{'uvx srcly explain . --at server/app\nuvx srcly explain . --at "server/app/run.py::_main"'}</code></pre>
              <p>Each answer reuses the cached scan, takes about a second, and ends with a <code>Next:</code> command. Any printed "start at" value works as <code>--at</code>.</p>
            </li>
            <li>
              <h3>Check a change</h3>
              <pre><code>{'uvx srcly compare --json\nuvx srcly check . --ratchet'}</code></pre>
              <p><code>compare</code> diffs the merge base against the working tree. A metric that is unavailable stays <code>null</code>, never 0.</p>
            </li>
          </ol>
          <dl class="agent-links">
            <dt>Agent skill</dt>
            <dd><a href="https://github.com/byronwall/srcly/blob/main/skills/srcly-code-quality/SKILL.md" target="_blank" rel="noreferrer"><code>skills/srcly-code-quality/SKILL.md</code></a>: the workflow above as a skill file. Copy it into your agent's skills folder.</dd>
            <dt>These docs, for a model</dt>
            <dd><a href={`${props.base}llms.txt`}><code>llms.txt</code></a> indexes every guide as Markdown. <a href={`${props.base}llms-full.txt`}><code>llms-full.txt</code></a> is all of it in one file, with the metric catalog.</dd>
            <dd>Every guide has a Markdown copy beside it: <a href={`${props.base}docs/cli/index.md`}><code>docs/cli/index.md</code></a>.</dd>
          </dl>
        </div>
      </Scope>

      <Scope id="reference" title="Reference">
        <table class="table ref-links">
          <tbody>
            <tr><td><a href={doc('cli')}>Commands</a></td><td>Every command and every flag, with examples.</td></tr>
            <tr><td><a href={doc('rules')}>Rules</a></td><td>Every srcly rule, with code that breaks it and code that does not.</td></tr>
            <tr><td><a href={doc('metrics')}>Metrics</a></td><td>All {catalog.metrics.length} metrics, how a folder combines each one, and what N/A means.</td></tr>
            <tr><td><a href={doc('configuration')}>Configuration</a></td><td>Every table in <code>srcly.toml</code> and every environment variable.</td></tr>
            <tr><td><a href={`${doc('scan')}#what-each-language-gets`}>Languages</a></td><td>What srcly measures in TypeScript, Python, Go, Java, C# and other files.</td></tr>
          </tbody>
        </table>
      </Scope>

      <Scope id="built" title="How I built it" class="built">
        <div class="built-grid">
          <div class="prose">
            <p>I started srcly in 2025 because I wanted to look at a codebase as a whole: where the code is, how complex it is, how often it changes, and how the pieces connect. A file list can't show that. A map can.</p>
            <p>It is a FastAPI server and a SolidJS client. The scan runs Lizard for broad language coverage, and tree-sitter analyzers where I want more than a function count. Everything lands in one tree of folders, files, functions and scopes, and the metrics roll up that tree so any level can be sorted, colored and ranked. The data-flow engine is TypeScript, so it runs as a Node process that starts only when you open that view.</p>
            <p>A few things I learned on the way:</p>
            <ul>
              <li>A measured 0 and "not measured" are different answers. If a missing value shows as 0, code where nothing ran looks clean. So N/A is its own state everywhere: hatched on the map, named in reports, and counted as lost coverage in compare.</li>
              <li>Show the lines behind a number. The overlay that marks them exposed a nesting bug that had inflated hotspot scores for long <code>else if</code> chains.</li>
              <li>The dependency graph took six rounds of before-and-after screenshots to read well. I tried ELK for layout and dropped it, because I couldn't steer its packing and edge bundling. srcly now uses its own grid and router, and boxes never move after layout.</li>
            </ul>
            <p>The longer story is on <a href="https://byroni.us/projects/srcly" target="_blank" rel="noreferrer">the srcly project page <ExternalLink size={12}/></a>, with posts on <a href="https://byroni.us/blog/making-srclys-dependency-graph-readable" target="_blank" rel="noreferrer">the dependency graph</a>, <a href="https://byroni.us/blog/showing-the-lines-behind-srclys-metrics" target="_blank" rel="noreferrer">the metric overlay</a> and <a href="https://byroni.us/blog/srcly-compare-what-a-pr-did-to-the-codebase" target="_blank" rel="noreferrer">compare</a>.</p>
          </div>
          <figure class="arch">
            <Architecture/>
            <figcaption>One scan, cached per repository, feeds the browser app and the headless commands. The Node engine starts only for data flow.</figcaption>
          </figure>
        </div>
      </Scope>
    </main>
    <Footer base={props.base}/>
  </div></ScreenshotViewer>;
}


function View(props: { shot: string; title: string; alt: string; guide: string; children: JSX.Element }) {
  return <article class="view">
    <a class="shot-link" href={props.shot} aria-label={`Open full size: ${props.title}`}>
      <img src={props.shot} alt={props.alt} width="1440" height="900" loading="lazy"/>
    </a>
    <div class="view-text">
      <h3>{props.title}</h3>
      {props.children}
      <a class="view-guide" href={props.guide}>Read the guide <ArrowRight size={13}/></a>
    </div>
  </article>;
}

function Workflow(props: { title: string; children: JSX.Element }) {
  return <article class="workflow"><h3>{props.title}</h3><ol>{props.children}</ol></article>;
}

function Legend(props: { metric: MapMetric }) {
  const label = (band: Band) => band.level === 'na' ? 'N/A' : band.min === band.max ? `${props.metric.unit} ${num(band.min!)}` : `${props.metric.unit} ${num(band.min!)}–${num(band.max!)}`;
  return <div class="legend" aria-label="Color key">
    <For each={signalFor(props.metric).bands}>{band => <span class="legend-key"><i class="swatch" data-level={band.level} aria-hidden="true"/> {label(band)} <span>{num(band.count)}</span></span>}</For>
  </div>;
}

function CopyCommand(props: { text: string }) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const [copied, setCopied] = createSignal(false);
  const run = async () => {
    try {
      await navigator.clipboard.writeText(props.text);
      setCopied(true);
      clearTimeout(timer);
      timer = setTimeout(() => setCopied(false), 1300);
    } catch { /* Keep the command visible and selectable. */ }
  };
  onCleanup(() => clearTimeout(timer));
  return <button class="command-button" classList={{ copied: copied() }} type="button" onClick={run} aria-label={`Copy command ${props.text}`}>
    <code><span aria-hidden="true">$</span> {props.text}</code>
    <span class="command-copy" aria-hidden="true">Copy</span>
    <span class="sr-only" aria-live="polite">{copied() ? 'Command copied' : ''}</span>
  </button>;
}
