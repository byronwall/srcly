# Does a mockup predict the built fix?

[fields-test.md](fields-test.md) ends with an open question: can a flow be tested before it is built? This test drives one job on a clickable mockup of a fix, then builds the fix and drives the same job again.

## Result: the mockup predicted the built page

| Page | Right answer | Case's own check | Showed all dates | Median actions | Cost |
| --- | --- | --- | --- | --- | --- |
| Today | 1 of 6 | 1 of 6 | 1 of 6 | 8.5 | $0.72 |
| Mockup | 6 of 6 | 3 of 6 | 6 of 6 | 5 | $0.45 |
| Built | 6 of 6 | 6 of 6 | 6 of 6 | 3 | $0.29 |

Both pairs in the rule are equal, so the prediction holds, and the fix worked. **By the case's own check it would not hold** (3 against 6). That check turned down three right mockup answers. The fault was found and the second verdict fixed after the mockup runs and before the app changed ([below](#a-fault-in-the-check-found-after-the-mockup-runs-and-before-the-app-changed)).

What the runs show:

- **The first three clicks were the same in all 12 runs:** Writing, Show all dates, the Lumen Ledger row. The mockup predicted the path, not only the count.
- **The mockup made the job look longer.** Its median was 5 actions, against 3. Two of its runs left Writing to check other pages; no run on the built page did. One of them met a link that the mockup does not follow.
- **The mockup also predicted the complaint.** All 12 runs say that Writing opening on the newest date was a hard moment. Three agents asked for every date by default. The fix is enough to finish the job, but it leaves that choice open.

What this cannot show:

- **Six runs a side is few.** 6 of 6 fits any true rate above about 54% (95% interval). A mockup that finishes 60% of the time and a page that finishes 100% could look the same here. The gain over today, 1 of 6 to 6 of 6, is larger than chance (p = 0.015, Fisher's exact test).
- **It does not show that a mockup can catch a bad fix.** Both sides passed, as expected, and "it will work" was my guess before any run. A stronger test drives a mockup of a fix that fails when built, or a mockup of today's page, which should fail 5 of 6. The second was run later, and its result is unclear: [mockup-fail-test.md](mockup-fail-test.md).
- **This mockup is close to the page.** It is the app's own HTML and styles with one line added, and the built page matches it. A rough sketch, or a new screen, may not predict as well.
- One job, one model, one app. The same agent drew the mockup, built the page and wrote the prediction.

The built page differs from the mockup in small ways: a hover tint stays on the button after a click, a source popover sits 2 px lower, and every control on the other pages works. The runs used commit `11e178b` of [job-hunt-kit 5](https://github.com/byronwall/job-hunt-kit/pull/5). It merged as `85596cf`, which also changes the line for a search with no dated answer. This case has dated answers.

## Setup, fixed before the first run

**The job** is `written-answers` in Job Hunt kit. It fails 5 of 6 runs today. Writing opens on the newest date, its count says "All 1", and agents report one answer as the full list.

**The fix** is one line above the list: "Only Dec 6 is shown. **1 more** on other dates", with a **Show all dates** button. The page still opens on the newest date. The scope menu gets **All dates** too.

![The mockup as Writing opens](apps/job-hunt-kit/mockup/shots/newest.png)

**The mockup** is in [`apps/job-hunt-kit/mockup/`](apps/job-hunt-kit/mockup). `capture.ts` saves the real screens as plain HTML, with the app's own styles and synthetic data. `mock.js` adds the fix by hand. No app code changed. What it leaves out:

- The other sidebar pages open, but nothing on them works. A link to one posting opens the plain list of postings.
- Pin, Handoff, the filter menu, Date range, Path list and the review form do nothing.

**The runs** are the same on both sides: six runs, three cold and three told, `claude-sonnet-5-5` (the model of the first six), the same words, driver rules and oracle. The built page must match the mockup. Any difference is listed with the results.

## Prediction

| | Today, measured | Mockup | Built |
| --- | --- | --- | --- |
| Runs that finish the job | 1 of 6 | **6 of 6** | **6 of 6** |
| Runs that press Show all dates (or All dates) | – | **6 of 6** | **6 of 6** |

I expect a finish rate of about 95% per run. The count and the button are in plain words, next to the row that misled the agents. The most likely failure is an answer that names both employers but gives one of them the wrong piece of work.

srcly's odds for the new path are 83%, against 44% for today's.

**What counts:**

- **The mockup predicted it:** the two finish counts are at most 1 apart, and so are the two counts of runs that show all dates.
- **It did not:** either pair is 3 or more apart.
- **Unclear:** anything between.

**The fix worked** if at least 5 of 6 runs finish on the built page. That is a separate question. A mockup that fails can still predict well.

**What a pass cannot show**, known before the runs: I expect both sides to pass, so a pass shows only that a fix that works on a mockup also works when built. It does not show that a mockup catches a bad fix.

## A fault in the check, found after the mockup runs and before the app changed

The case's check turned down three of the six mockup answers. I read all six: each names both employers with the right work. The check misread two kinds of side remark:

- Two answers mention a Tidewater link that the agent did not open. The check took that as a third employer with an answer.
- One answer explains the source codes at the end ("ACME-01 is the Acme dashboard"). The check gave that work to Quillmark, the last employer named.

The recorded verdicts stay as they are, and the built runs use the same check. [`mockup.ts`](mockup.ts) gives a second verdict on all three sets with those remarks taken out. Known wrong answers must still fail it. **The prediction is judged on the second verdict**, and the first is shown beside it. This was fixed before any app code changed.
