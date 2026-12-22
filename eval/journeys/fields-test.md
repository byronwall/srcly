# Do `if_wrong` and `actions` predict anything?

[findings.md](findings.md) proposes two new step fields. They were thought of after the first runs, so they have explained failures and predicted none. This test makes them predict.

## Result: no field goes into srcly

60 runs, 52 done, 8 failed. All 8 failures are in two jobs, and both are marked `looks-done`.

| Option | Test 1 | Test 2 | Test 3 | Verdict |
| --- | --- | --- | --- | --- |
| `if_wrong` | 27 points apart, needs 30 | 5 of 5 | 2 of 5 marked jobs failed, needs 3 | **Fails** |
| Wrong-turn risk | 33 points apart | 8 of 8 | 0.586, needs more than 0.588 for 1 − odds | **Fails**, by 0.003 |
| Blind walk | first pick matches in 6 or 7 of 10 (one job is a tie) | | no written turn in 50 walks, so every risk is 0 | **Fails** |
| `actions` | rank agreement −0.05, needs 0.6 | | step count alone gives 0.17 | **Fails** |

| Job | Marked | Risk | Odds | Failed |
| --- | --- | --- | --- | --- |
| job-hunt-kit/written-answers | yes | 0.80 | 44% | 5 of 6 |
| exploreda/flagged-outdoor-orders | yes | 0.60 | 48% | 0 of 6 |
| coach-companion/minutes-so-far | yes | 0.55 | 52% | 0 of 6 |
| visual-notes/shared-todo-in-note | yes | 0.55 | 14% | 3 of 6 |
| plan-viewer/my-idle | yes | 0.30 | 51% | 0 of 6 |
| visual-notes/link-to-note | no | 0.28 | 16% | 0 of 6 |
| the other four | no | 0.04 to 0.05 | 45% to 58% | 0 of 24 |

What the runs show:

- **The code says where a job can fail, not whether it will.** Every failed run ended at a turn written down before the app was opened. But three of the five predicted traps caught nobody: 18 of 18 runs got those answers right.
- **Two traps were real.** Job Hunt's Writing page opens on the newest date only, and its count reads "All 1". Five of six runs reported that one answer as the full list. In Visual Notes, a `[ ]` line makes a checkbox that never reaches Tasks. The three runs that typed one saw that it was missing there and could not find `/task`.
- **Odds do not separate the Visual Notes pair.** 14% and 16%, against 3 of 6 and 6 of 6 done.
- **Labels alone are not a prototype.** The blind walks named the right controls, because a map lists only the controls that matter. The traps are in what a screen shows.

Limits: two failing jobs decide every rank figure, and runs of a job are close to copies. A tie this near is not evidence that risk is worse than odds, or better. The `told` text was written for the first 30 jobs and helps none of these. Turns and failed ends were matched by hand.

## Setup, fixed before any app is opened

- Ten new jobs in five apps. None repeats a job, or the control that caused trouble, from the first 30.
- Each app gives a pair. One job has a step marked `looks-done`. The other has none. Their srcly odds are within 10 points, so the odds cannot explain a difference.
- For each step, `apps/<app>/fields/predictions.json` holds two values written from the code:
  - `if_wrong`: what happens after the most likely wrong pick. `recovers`: the person sees it and goes on. `dead-end`: nothing works and the person gives up. `looks-done`: the screen gives an answer or a state that looks right and is not.
  - `actions`: how many clicks, keys, typing and scrolls the step takes when done right.
- The goal in the person's words is in the same file. It is fixed too, so that a trap comes from the app and not from the wording.
- Maps, goals and predictions are committed before an app is opened. After that only `cases.ts` changes.
- Each job runs six times: three cold, three told.

## The rule

**`if_wrong` passes** when all three hold:

1. The `looks-done` jobs fail at least 30 points more often than their pairs.
2. At least two thirds of the runs that were wrong and sure are in `looks-done` jobs.
3. At least 3 of the 5 `looks-done` jobs fail at least once.

If fewer than four runs fail in all, the result is "not enough failures", which is not a pass.

**`actions` passes** when its rank agreement with the median actions of finished runs is at least 0.6, and beats the plain step count.

If `if_wrong` does not pass, it does not go into srcly.

## Second option: score the wrong turns

Byron asked a second model (Fable) for better options after the rule above was committed, and before any app was opened. It proposed this one. `if_wrong` is the baseline that it must beat.

A job fails when a person takes a wrong turn and then either sees no sign of it or cannot find the right control. Maps already list `wrong_turns`. Each turn gets three values, written by a model that did not write the maps and has not seen the authors' `predictions.json`:

- `take`: the chance, 0 to 1, that a run takes this turn.
- `tell`: true if the screen shows the miss where the person is looking.
- `find`: the chance, 0 to 1, that a person who knows they missed finds the right control, untold.

A turn's risk is `take` × (1 if there is no tell, else 1 − `find`). A job's risk is its largest.

**It passes** when all three hold:

1. Jobs with risk 0.5 or more fail at least 30 points more often than the others.
2. At least two thirds of failed runs end at a written turn.
3. Risk's rank agreement with the fail rate beats both 1 − odds and the `looks-done` mark.

**A blind walk** is scored too. Five times per job, a model gets the goal and the labels on each mapped screen, not the path, and says what it would click. The share of walks that take a written turn replaces `take`. It passes when its most common first pick matches the runs' in at least 7 of 10 jobs, and its risk passes the three tests above.

Fewer than four failed runs is "not enough failures" for these too.

One weakness is known now: each app's author chose the marked job and wrote its goal. A pass for `if_wrong` shows that a trap can be built from the code, not that the mark sorts any job.
