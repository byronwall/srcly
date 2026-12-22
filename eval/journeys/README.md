# Journey evals

A journey map gives each step a chance that a person gets it right (`p`). Those figures are priors. This eval measures them: agents drive the real app, and the score compares each step's `p` with what happened.

What the first 180 runs showed is in [findings.md](findings.md).

## How it works

1. `apps/<app>/map.yaml` is a srcly journeys map written from the code. Its odds are committed before the app is opened, so they are predictions.
2. `apps/<app>/cases.ts` holds one case per job: the job in the person's words, a hit test per mapped step, an oracle and a golden walk.
3. `golden` walks the mapped path with real selectors. It proves that the job can be done, that each step's test fires, and that the oracle passes only after the work.
4. `drive` gives the job to an agent that sees only screenshots. It has no DOM, source code or file access. The harness, not the agent, decides whether the job got done.
5. `score` compares the odds with the runs.

Each job runs with two briefs. **cold**: the person has never used the app. **told**: the person has been told once what the app can do, but not where. srcly's `p` is for a read-in person, so `told` is the comparison. The gap between the two is what the screen fails to say.

## Commands

Run from this folder. Install `client/` first: the harness uses its Playwright.

```bash
node run.ts setup plan-viewer        # clone at the pinned commit into tmp/, install, build
node run.ts golden plan-viewer       # check the cases
node run.ts drive plan-viewer --n 3  # 3 runs per job per brief
node score.ts                        # results/report.md
```

The ten jobs of [`fields-test.md`](fields-test.md) are a second set. Put `EVAL_SET=fields` before `golden` or `drive`, and score them with `EVAL_SET=fields node fields.ts`.

[`mockup-test.md`](mockup-test.md) drives one job on a clickable mockup of a fix (`EVAL_SET=mockup`) and on the built page (`EVAL_SET=built`). [`mockup-fail-test.md`](mockup-fail-test.md) drives it on a mockup of the page without the fix (`EVAL_SET=mockup-today`). `node mockup.ts` scores them all. A set can export its own `app`, to serve something else for the same job.

`drive` uses the `claude` CLI. A run that has a result file is skipped; `--redo` runs it again. Screenshots and logs stay in `tmp/journeys-eval/`.

## Write an app's cases

1. Read the app's docs and code in its clone. Use `docs/journeys/README.md` for the map schema and take each `p` from its Odds table.
2. Write `map.yaml` from the code. **Do not run the app, look at screenshots or read e2e tests yet.** If the repo has a map already, copy its surfaces and any scenario you use, with the odds unchanged.
3. Pick five jobs that people really do with the app. Include one that you expect to be easy, one that you expect to be hard, one that uses a control the screen does not show, one that changes saved data, and one that ends in a judgment about what is on screen.
4. Run `srcly journeys check` on the clone's copy of the map until it is clean. Commit `map.yaml` alone. **After this commit the odds do not change.** When a golden walk shows that a step is wrong, add `# post-golden: <what and why>` beside it and keep its `p`.
5. Write `cases.ts` and make every golden walk pass.

Rules for a case:

- `goal` never uses a label or a control name from the screen, unless the person would say that word anyway. It says what done looks like.
- `told` says what exists, never where it is or what it is called. It must not hand over a step.
- `hits` tests state (`js`, `url`) where it can, and `target` only when no state changes. A hit must not already hold before its step.
- `oracle` reads the app's data or page for a job that changes something. For a question, it matches an answer that cannot be guessed, and it accepts each right wording.
- Data is fixed and fictional. Nothing in a case may depend on today's date, the network or a secret.
