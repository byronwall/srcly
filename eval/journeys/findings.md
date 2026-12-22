# What the journey odds get wrong

**Problem:** srcly's path odds do not say which jobs fail. Over 30 jobs in six apps, the average path was given 52%, and agents finished 165 of 180 runs. The three jobs that did fail were given 22%, 37% and 55%. Three jobs that never failed were given 25%, 26% and 29%. A person who ranks work by these odds fixes the wrong screens.

**Solution:** Keep `p` as a guess about one step, and call the path's figure a clean try. Drive the jobs to learn which ones fail, and show the measured result beside the odds. Do not add more guessed fields: two were tested on ten new jobs, and neither passed.

**First step:** Done. [The ten-job test](fields-test.md) drove 60 runs. All 8 failures were in jobs marked "a wrong pick looks finished", but three of the five marked jobs never failed. The next step is to make a clickable mockup of one fix and drive the same job on it.

## How this was measured

- Six apps: explorEDA, srcly, Visual Notes, Planboard, Coach Companion and the Job Hunt kit. Five jobs each, 120 mapped steps.
- Each map's odds were committed before the app was opened.
- Each job ran six times. Three agents were new to the app (cold). Three were told what exists, but not where (told), which is the reader srcly's `p` assumes.
- The agent saw only screenshots, 1280 by 800. Code judged the result.
- `golden` walks prove that each job can be done and that each check fails when nothing is done.

Every run is in [results/](results/), and [results/report.md](results/report.md) has every step.

## Where the odds are wrong

### 1. They multiply steps, and people recover

Steps are close to right one at a time. Whole paths are not.

| srcly `p` for a step | Steps | Told agents right first |
| --- | --- | --- |
| 0.35–0.6 | 4 | 67% of 9 tries |
| 0.6–0.8 | 10 | 87% of 15 |
| 0.8–0.9 | 39 | 95% of 88 |
| 0.9–1 | 49 | 92% of 127 |

This table leaves out 18 steps where every run needed extra moves. Fifteen jobs were given less than 50%. Agents finished 78 of those 90 runs. The README says a path's product is a floor for one try. The view shows it as the job's score, so it is read as the chance of success.

### 2. A wrong answer that looks right scores like any other miss

Nine of the 15 failed runs ended with the agent reporting the job as done. The six best-paid runs were sure. The three srcly runs were not: they saw that the panel had not changed, and could not find the right control.

- **Job Hunt kit, best-paid job (22%, 0 of 6).** "All 24" leaves out four poor fits. All six named the wrong job.
- **srcly, keep a metric in the file summary (55%, 3 of 6).** The tree's column picker looks like the right control. The three failures set a column there, looked further for 8 to 17 actions, and reported the column as the result.

Compare Visual Notes, restore a version (31%, 6 of 6). Five of six picked the wrong version, saw it, and picked again. A step with a visible mistake and a step with a silent one get the same `p` today. The silent one is far worse.

### 3. They do not count effort

Three of these jobs were finished by all six runs.

| Job | Odds | Actions |
| --- | --- | --- |
| srcly, find the worst function | 35% | 1–3 |
| Coach Companion, plan the next game | 53% | 19–21 |
| Coach Companion, least time in goal | 33% | 17–34 |

"In or Out for each player" is one step at 0.9. It is 12 clicks. The control that does it in two, All in, is below the fold, and no run used it.

### 4. They score one route, and people take another

In 7 of 30 jobs, every run that finished used a route the scored path did not have. The map gave "find the worst function" 35% through Hot Spots. Five of six clicked the Top Complexity line on the first screen, which the map does not have.

### 5. `check` passes a step that cannot be done

Planboard's rename was given 0.7 for a double-click. In a 1280 px window the first click opens a dialog over the title, so the second cannot land. The `golden` walk found this. The label exists in the code, so `check` had nothing to report. A map does not say which window it is for.

This is not why the six runs failed. None of them reached the Steps page. They looked for an edit in the task and in the step's dialog, found none, and said so.

### 6. Some rows in the odds table are off

| Kind of step | Today | What happened |
| --- | --- | --- |
| A hover button on the row the person is already pointing at | 0.4 | srcly's hide button: 6 of 6 |
| A look-alike control or text that does nothing | no row | Resume claim codes: 6 of 6 clicked one first |
| A click that adds where the person expects it to replace | no row | explorEDA bars: every run needed extra moves |
| A filter that hides rows without saying so | 0.65 | The Poor toggle: 0 of 6 |
| An icon button with no text, when a labelled route exists | 0.65 | srcly's References button: 0 of 6 used it |

Each row rests on one control. Treat them as leads, not as new figures.

## Changes to make in srcly, in order

1. **Show "clean try" and not "completion".** Rename the path figure in `show` and in the view. This costs almost nothing and stops the main misreading.
2. **Add `measured` to a scenario:** runs, done, false done, actions. Show it next to the odds, so a prior is never mistaken for a result.
3. **Add `window` to a map**, and add the rows above to the odds table.
4. **Ask for the first-screen route.** `check` could warn when a scenario has one path only.

Dropped: `if_wrong` and `actions` on a step. Neither passed [its test](fields-test.md). Use a map's `wrong_turns` to choose which jobs to drive: all 8 new failures ended at one.

## Is driving agents a good way to judge usability?

For a screen that exists, yes. It found every problem in this report, at about $16 for 180 runs. The map alone had given most of them good odds. The most useful output was not the pass rate. It was the first wrong click, and what the agent said was hardest.

For a screen that does not exist yet, this does not show it. Every run used a working app. The test is cheap: make a clickable mockup of one fix, such as an All tab that says "4 poor fits hidden", and drive the same job on it.

## Limits

- All drivers are one model, so their mistakes are alike. Three runs of a brief are not three people.
- An agent reads the whole screen and does not get bored. It finishes a 34-action job that a person would drop. So the finish rate here is too high for people, and effort matters more than these runs show.
- An agent that says a job was easy is weak evidence. An agent that fails is stronger.
- Three jobs fail, so any claim about what predicts failure rests on three cases.
- `if_wrong` was named after the runs. The maps already listed the wrong turn of each failing job, in `wrong_turns`, but nothing scored it. [Ten new jobs](fields-test.md) then tested it, and it did not pass.
- The runs of a job are close to copies. In 18 of 30 jobs all six runs start with the same action, and in 8 jobs all six are the same from start to end. Read a job as one or two results, not six.
- Most measured steps have a `p` of 0.8 or more. The low rows of the first table are thin.
- A first round of 176 runs was thrown out, because agents sent about a third of their actions without looking at the last screen. The harness now refuses that. In the first round the same three jobs were the main failures.
- One check was too loose and passed four wrong answers to the best-paid job. It was fixed after the runs, and the saved answers were judged again.

## Which jobs were kept

Nineteen of the 30 jobs are now docs in their own repositories, as `docs/journeys/measured-jobs.md` and `.yaml`. A job was kept if people really do it, its check is sound, and its runs taught something or protect a main flow. The other 11 stay here as cases: they passed and taught little that a kept job does not.

| App | Kept | Left here |
| --- | --- | --- |
| explorEDA | average-web-home, biggest-order-two-channels, compare-regions-in-the-box-plot | what-made-the-best-month, add-average-delivery-by-region |
| Job Hunt kit | best-paid, resume-proof, record-sent | interview-opening, strongest-pick |
| Visual Notes | file-four-notes, add-dated-task, restore-version | find-by-content, what-links-here |
| Planboard | fix-wording, ready-work, lost-events | check-back, feedback |
| srcly | keep_metric, find_callers, find_worst_function, hide_file | hardest_job |
| Coach Companion | plan-next-game, swap-two-players, least-goalkeeper | mark-player-out, game-day-sub |
