# srcly jobs, measured

These are jobs that people do in srcly, tried in the running app by agents. The agents saw only screenshots: no code, no page structure. Code checked the result, not the agent. The steps, the odds and the files behind each screen are in [measured-jobs.yaml](measured-jobs.yaml).

Runs: December 2026, at commit `197bb4c4`, on a small invented shop repository, in a 1280 by 800 window.

| Job | Odds given first | Done, new to the app | Done, told what exists | Actions (new / told) |
| --- | --- | --- | --- | --- |
| Always show one measure in a file's summary | 55% | 2 of 3 | 1 of 3 | 5–11 / 13–19 |
| Find every function that calls one function | 45% | 3 of 3 | 3 of 3 | 4–8 / 4–6 |
| Find the most complex file and read its worst function | 35% | 3 of 3 | 3 of 3 | 1–3 / 1 |
| Take one big file out of the picture | 34% | 3 of 3 | 3 of 3 | 2 / 2 |

- **Odds given first** is srcly's estimate of one clean try, written from the code before the app was opened.
- **New to the app** means that the agent got only the job. **Told what exists** means that it also knew the feature exists, but not where.
- Each column is three runs of one model. Read a count as a sign, not a rate. An agent is also more patient than a person: a job done in 30 actions is a job many people would drop.

## What happened

### Always show one measure in a file's summary

> How do I make every file's summary say how deeply its code is nested, on each visit?

Three of six runs failed. They reported a tree column as the result, though they saw that the file summary had not changed and could not find another control. Five of six opened the tree's column picker, which looks like the right control and changes only the table. The pins that do the job are inside the Color menu.

**Next change:** Put a "Choose facts" control on the file summary.

### Find every function that calls one function

> Which functions call formatMoney?

Every run got the four callers through Graph › Symbols. None used the References button, an icon with no text. "Referenced by · 6" over a list of four made several runs doubt the answer.

**Next change:** Name the References button, and explain 6 against 4.

### Find the most complex file and read its worst function

> Which file is the most complex, and which function in it is the worst?

Five of six runs clicked the Top Complexity line on the first screen and were done in one action. None opened Hot Spots, the way the older map gives.

**Next change:** Nothing. Protect the Top Complexity line.

### Take one big file out of the picture

> How do I see the other files at a useful size?

Every run right-clicked the file first. That did nothing, but the pointer was then on the row, so the hover button showed. The odds called this hard; it was easy.

**Next change:** Give the row a right-click menu with Hide.

## Keep this current

Run `srcly journeys check . --map docs/journeys/measured-jobs.yaml` after a change to one of these screens. When a fix lands, run the job again and replace its row. The harness and the full set of jobs are in srcly's [`eval/journeys`](https://github.com/byronwall/srcly/tree/main/eval/journeys), under `apps/srcly`.
