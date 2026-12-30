# What do you want to do?

srcly maps a codebase on your own machine. It shows where the code is hard, what changed, what the checks found, and what each piece touches. Run it in any repository:

```bash
uvx srcly
```

New here? [Get started](../get-started/) takes about five minutes.

## Find your way around

| You want to know | In the app | In the terminal |
| --- | --- | --- |
| Where is the code, and where is it hard? | [Treemap](../explore/#read-the-treemap) | [`report`](../cli/#report) |
| Which functions are the worst? | [Hot Spots](../explore/#rank-with-hot-spots) | [`hotspots`](../cli/#hotspots) |
| What is hard and also changes often? | [2×2](../explore/#compare-two-metrics) | [`report --quadrant`](../cli/#report) |
| What does this entry point run? | [Flows](../explore/#follow-an-entry-point) | [`path`](../cli/#path) |
| Which code is behind this feature? | [Capabilities](../capabilities/) | [`explain --capability`](../cli/#explain) |

## Change code safely

| You want to know | In the app | In the terminal |
| --- | --- | --- |
| What did this branch, or this week, edit? | [Changes](../changes/) | [`changes`](../cli/#changes) |
| Did my change make the code worse? | **Compare**, at the top right | [`compare`](../cli/#compare) |
| Who uses this function or type? | [Graph: Symbols](../explore/#see-who-uses-what) | [`refs`](../cli/#refs) |
| What can this change break? Which tests do I run? | [Data flow](../data-flow/) | [`impact`](../data-flow/#before-you-change-something) |
| Do my tests check what I changed? | | [`mutate --changed`](../mutation/) |

## Clean up

| You want to | In the app | In the terminal |
| --- | --- | --- |
| Fix likely bugs first | [Findings](../findings/) | [`findings`](../cli/#findings) |
| Delete dead code | [Findings: Dead](../findings/#delete-dead-code) | [`fix`](../cli/#fix) |
| Find state that can get stuck | | [`state`](../cli/#state) |
| Stop files from growing | | [`check --ratchet`](../reports/#stop-a-build) |

## Work with agents, and plan

| You want to | Read |
| --- | --- |
| Give srcly to a coding agent, or run it in CI | [Agents and CI](../reports/) |
| See how people get a job done in your app, and test a design | [Map user journeys](../journeys/) |
| Look up a command, a rule or a metric | [Commands](../cli/), [Rules](../rules/), [Metrics](../metrics/) |

## What to expect

- **It stays on your machine.** srcly reads your files locally. It changes one only when you run a command for that, such as `srcly fix --write`.
- **TypeScript, JavaScript and Python get the most.** Other languages get size and complexity. [How a scan works](../scan/#what-each-language-gets) has the table.
- **A signal is a place to look, not a verdict.** A missing measurement says N/A, never 0.
