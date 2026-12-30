# Agents and CI

The commands print the same facts as the app. An agent can find the right file without reading the whole repository, and a build can fail when the code gets worse.

## Give srcly to an agent

Add this to your `AGENTS.md` or `CLAUDE.md`:

```markdown
## srcly

- Before you change a function, run `uvx srcly refs <name> .` and `uvx srcly impact <file> --symbol <name>`.
- To find what to refactor, run `uvx srcly report . --out .srcly` and read `.srcly/report.md`. Then run `uvx srcly explain . --at <place>`.
- After a change, run `uvx srcly changes` and `uvx srcly findings . --top 10`.
- To check that tests cover the change, run `uvx srcly mutate --changed --base main -- <test command>`.
- N/A means not measured. Do not report it as 0.
```

srcly also has three skills, which give an agent the full method: [code quality](https://github.com/byronwall/srcly/blob/main/skills/srcly-code-quality/SKILL.md), [capabilities](https://github.com/byronwall/srcly/blob/main/skills/srcly-capabilities/SKILL.md) and [journeys](https://github.com/byronwall/srcly/blob/main/skills/srcly-journeys/SKILL.md). `srcly commands --json` lists every command and flag in one call.

These docs are Markdown too. Point an agent at [llms.txt](/srcly/llms.txt), or use **Copy as Markdown** at the top of any page.

## The report loop

```bash
uvx srcly report . --out .srcly
```

```text
Top findings (5 of 50):

- medium 0.6844 `viz/capabilities/CapabilitiesView.tsx`: High complexity 64, 2817 LOC, nesting depth 3. Start at `viz/capabilities/CapabilitiesView.tsx:795 leadOf`
- medium 0.6343 `viz/deps/viewModel.ts`: High complexity 135, 694 LOC, nesting depth 5. Start at `viz/deps/viewModel.ts:135 buildViewModel`
```

Pass a `Start at` value to `explain` to go deeper. Each answer ends with a `Next:` command, and an `Analysis:` line that says which commit was read and which checks did not run.

```bash
uvx srcly explain . --at "viz/deps/viewModel.ts:135 buildViewModel"
```

The score mixes complexity, size, nesting and history. `--profile` changes the mix: `general`, `frontend`, `backend`, `typescript`, `python` or `docs`.

## Stop a build

Two commands exit 1 when the code gets worse:

```bash
uvx srcly check . --ratchet --budget size-budget.json     # a big file grew
uvx srcly report . --out .srcly --fail-on high            # a high finding
```

`check` is the easier one to start with, because it accepts the big files you have today and only stops them from growing. Make the budget once, and commit it:

```bash
uvx srcly report . --out .srcly
cp .srcly/size_budget.json size-budget.json
```

Then add a job, for example on GitHub Actions:

```yaml
name: srcly
on: pull_request
jobs:
  size:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: astral-sh/setup-uv@v10.2.0
      - run: uvx srcly check . --ratchet --budget size-budget.json
```

When a file grows, the job says which one:

```text
Files over the size budget that grew (they may only shrink):
  src/big.ts: 8078 → 8093 tokens (+60 bytes)
Split or shrink them, then run `srcly report` to record the new sizes.
```

If you keep maps, `srcly journeys check` and `srcly capabilities check` also exit 1 when a map and the code no longer agree.

## What each file is for

| File | Use it to |
| --- | --- |
| `report.md` | Read the result. Start here. |
| `findings.top.json` | Load the first findings into an agent. |
| `action-plan.md` | See the review tasks that srcly suggests. |
| `findings.json`, `hotspots.json` | Work with the full ranked lists. |
| `tree.summary.json` | Get the shape of the repository in little space. |
| `manifest.json` | Check the commit, the scan and the checks behind the report. |
| `size_budget.json` | Run `srcly check`. |
| `metrics.schema.json`, `agent-skill.md` | Tell an agent what each number means. |
| `dataflow.md` | Clean up render paths. Only with `--dataflow`. |
| `quadrants.json` | List each corner of a 2×2. Only with `--quadrant`. |

`report --stdout` prints one JSON document in place of the files.
