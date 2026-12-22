# Do `if_wrong` and `actions` predict anything?

[findings.md](findings.md) proposes two new step fields. They were thought of after the first runs, so they have explained failures and predicted none. This test makes them predict.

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
