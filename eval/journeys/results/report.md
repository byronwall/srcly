# Journey eval results

180 runs, 30 jobs, 120 mapped steps. Written by `node score.ts`; do not edit.

## Jobs

srcly's odds are a floor for one clean try. `done` is what code checked, not what the driver said. `false done` counts runs that claimed success and were wrong.

| App | Job | srcly odds | Clean try | Done cold | Done told | Mapped steps | Actions cold / told | Ease cold / told | False done | Took another route | Slips |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| coach-companion | plan-next-game | 53% | 2/6 | 3/3 | 3/3 | 5 | 21 / 19 | 5.3 / 5.0 | 0 | 0/6 | 0 |
| coach-companion | mark-player-out | 81% | 6/6 | 3/3 | 3/3 | 2 | 2 / 2 | 7.0 / 7.0 | 0 | 0/6 | 0 |
| coach-companion | swap-two-players | 46% | 6/6 | 3/3 | 3/3 | 4 | 9 / 7 | 5.3 / 6.0 | 0 | 0/6 | 0 |
| coach-companion | least-goalkeeper | 33% | 6/6 | 3/3 | 3/3 | 3 | 17 / 34 | 4.7 / 4.0 | 0 | 6/6 | 0 |
| coach-companion | game-day-sub | 53% | 6/6 | 3/3 | 3/3 | 5 | 7 / 6 | 6.0 / 6.0 | 0 | 0/6 | 0 |
| exploreda | average-web-home | 70% | 6/6 | 3/3 | 3/3 | 3 | 2 / 2 | 6.0 / 6.7 | 0 | 0/6 | 0 |
| exploreda | biggest-order-two-channels | 29% | 4/6 | 3/3 | 3/3 | 6 | 13 / 13 | 5.3 / 5.0 | 0 | 6/6 | 4 |
| exploreda | what-made-the-best-month | 52% | 6/6 | 3/3 | 3/3 | 4 | 2 / 2 | 6.0 / 6.0 | 0 | 6/6 | 0 |
| exploreda | compare-regions-in-the-box-plot | 26% | 1/6 | 3/3 | 3/3 | 5 | 8 / 7 | 6.0 / 6.0 | 0 | 0/6 | 0 |
| exploreda | add-average-delivery-by-region | 36% | 6/6 | 3/3 | 3/3 | 6 | 10 / 10 | 6.0 / 6.0 | 0 | 0/6 | 0 |
| job-hunt-kit | interview-opening | 82% | 6/6 | 3/3 | 3/3 | 2 | 2 / 2 | 6.0 / 6.0 | 0 | 0/6 | 0 |
| job-hunt-kit | record-sent | 62% | 6/6 | 3/3 | 3/3 | 6 | 8 / 8 | 6.0 / 6.0 | 0 | 6/6 | 0 |
| job-hunt-kit | resume-proof | 59% | 2/6 | 3/3 | 3/3 | 5 | 6 / 7 | 5.0 / 5.0 | 0 | 0/6 | 0 |
| job-hunt-kit | best-paid | 22% | 0/6 | 0/3 | 0/3 | 6 | – / – | 5.3 / 5.3 | 6 | 0/0 | 0 |
| job-hunt-kit | strongest-pick | 62% | 5/6 | 3/3 | 3/3 | 5 | 3 / 3 | 6.0 / 6.0 | 0 | 0/6 | 0 |
| plan-viewer | lost-events | 78% | 5/6 | 3/3 | 3/3 | 3 | 15 / 2 | 4.3 / 7.0 | 0 | 2/6 | 0 |
| plan-viewer | ready-work | 47% | 3/6 | 3/3 | 3/3 | 3 | 6 / 9 | 4.3 / 4.3 | 0 | 0/6 | 0 |
| plan-viewer | fix-wording | 37% | 0/6 | 0/3 | 0/3 | 4 | – / – | 3.0 / 3.0 | 0 | 0/0 | 0 |
| plan-viewer | check-back | 47% | 6/6 | 3/3 | 3/3 | 3 | 4 / 4 | 6.0 / 6.0 | 0 | 0/6 | 0 |
| plan-viewer | feedback | 66% | 6/6 | 3/3 | 3/3 | 5 | 6 / 6 | 6.0 / 6.0 | 0 | 6/6 | 0 |
| srcly | find_worst_function | 35% | 5/6 | 3/3 | 3/3 | 4 | 1 / 1 | 6.7 / 7.0 | 0 | 6/6 | 0 |
| srcly | find_callers | 45% | 6/6 | 3/3 | 3/3 | 4 | 7 / 4 | 5.3 / 6.0 | 0 | 6/6 | 0 |
| srcly | hardest_job | 70% | 5/6 | 3/3 | 3/3 | 3 | 2 / 2 | 6.0 / 6.0 | 0 | 0/6 | 0 |
| srcly | hide_file | 34% | 6/6 | 3/3 | 3/3 | 2 | 2 / 2 | 6.0 / 6.0 | 0 | 0/6 | 6 |
| srcly | keep_metric | 55% | 1/6 | 2/3 | 1/3 | 2 | 5 / 13 | 4.3 / 3.7 | 3 | 0/3 | 0 |
| visual-notes | find-by-content | 88% | 6/6 | 3/3 | 3/3 | 3 | 3 / 3 | 7.0 / 7.0 | 0 | 0/6 | 0 |
| visual-notes | file-four-notes | 25% | 0/6 | 3/3 | 3/3 | 6 | 32 / 16 | 5.0 / 6.0 | 0 | 5/6 | 1 |
| visual-notes | add-dated-task | 50% | 4/6 | 3/3 | 3/3 | 3 | 6 / 7 | 6.0 / 6.3 | 0 | 0/6 | 0 |
| visual-notes | what-links-here | 74% | 6/6 | 3/3 | 3/3 | 4 | 4 / 4 | 6.0 / 6.0 | 0 | 0/6 | 0 |
| visual-notes | restore-version | 31% | 1/6 | 3/3 | 3/3 | 4 | 8 / 7 | 5.0 / 5.0 | 0 | 1/6 | 0 |

Rank agreement of srcly's odds with what happened, over 30 jobs (1 is perfect, 0 is none): jobs done 0.22, clean tries 0.45, ease 0.43.

## srcly says easy, is hard (8 steps)

| App / job | Step | p | Right first cold | Right first told | Never found | Extra moves always | Do |
| --- | --- | --- | --- | --- | --- | --- | --- |
| job-hunt-kit / best-paid | 5 posting | 0.95 | 0/0 | 0/3 | 3 | – | the top row |
| plan-viewer / fix-wording | 1 steps | 0.85 | 0/3 | 0/3 | 6 | – | Steps |
| job-hunt-kit / best-paid | 3 postings | 0.65 | 0/3 | 0/0 | 3 | – | the Poor toggle |
| job-hunt-kit / resume-proof | 1 resumes | 0.95 | 2/3 | 0/3 | 0 | 0 | Resumes |
| coach-companion / plan-next-game | 1 dashboard | 0.9 | 0/3 | 2/3 | 0 | 0 | the next match card |
| visual-notes / file-four-notes | 1 notes_list | 0.95 | 0/0 | 1/2 | 0 | 0 | kitchen into Search notes |
| visual-notes / file-four-notes | 6 notes_list | 0.95 | 0/0 | 1/2 | 0 | 0 | the Apply button |
| visual-notes / file-four-notes | 4 bulk_path | 0.85 | 0/3 | 3/3 | 0 | 0 | Set path |

## srcly says hard, is easy (5 steps)

| App / job | Step | p | Right first cold | Right first told | Never found | Extra moves always | Do |
| --- | --- | --- | --- | --- | --- | --- | --- |
| job-hunt-kit / best-paid | 4 postings | 0.4 | 0/0 | 3/3 | 0 | 0 | the Base column header |
| srcly / hide_file | 1 explorer | 0.4 | 3/3 | 3/3 | 0 | 0 | the file's row in the tree |
| plan-viewer / check-back | 3 tasks | 0.65 | 3/3 | 3/3 | 0 | 0 | 4w |
| visual-notes / add-dated-task | 2 tasks | 0.65 | 3/3 | 3/3 | 0 | 0 | Renew my passport @2031-03-14 in the add box |
| coach-companion / swap-two-players | 3 schedule | 0.7 | 3/3 | 3/3 | 0 | 0 | one player onto the other inside the segment's column |

## Every run needed extra moves (18 steps)

Either the step is several clicks and the map says one, or the screen sends everyone the wrong way first. Read the runs to tell which.

| App / job | Step | p | Fewest extra moves | Do |
| --- | --- | --- | --- | --- |
| coach-companion / plan-next-game | 2 game | 0.9 | 11 | In or Out for each player |
| coach-companion / plan-next-game | 3 schedule | 0.85 | 1 | Build schedule then Generate |
| coach-companion / swap-two-players | 1 schedule | 0.85 | 1 | Open schedule on the next match card |
| coach-companion / swap-two-players | 4 schedule | 0.85 | 2 | Publish schedule |
| coach-companion / game-day-sub | 1 schedule | 0.85 | 1 | Open schedule on the next match card |
| exploreda / biggest-order-two-channels | 5 order_book | 0.65 | 3 | Store again to release it, and Wholesale |
| exploreda / add-average-delivery-by-region | 3 add_chart | 0.65 | 2 | New average of a field… under Measure |
| exploreda / add-average-delivery-by-region | 4 add_chart | 0.85 | 1 | Delivery Days as the field to average |
| job-hunt-kit / record-sent | 3 posting | 0.95 | 1 | the Copperleaf Labs row |
| job-hunt-kit / resume-proof | 3 claims | 0.75 | 2 | Claims |
| plan-viewer / check-back | 2 status_menu | 0.85 | 1 | the status mark on the billing row |
| plan-viewer / feedback | 2 decision | 0.95 | 2 | the slow invitations recommendation |
| srcly / find_callers | 2 treemap | 0.85 | 1 | the function's row, to select it |
| srcly / find_callers | 3 symbols | 0.65 | 3 | the References button in the inspector |
| srcly / keep_metric | 1 treemap | 0.65 | 2 | the Color menu above the map |
| visual-notes / file-four-notes | 2 notes_list | 0.4 | 1 | the checkbox that shows left of a row on hover |
| visual-notes / file-four-notes | 3 notes_list | 0.95 | 1 | the checkboxes of the other three |
| visual-notes / restore-version | 4 note | 0.4 | 1 | Restore on the middle of the three |

## Calibration

| srcly p | Steps | Mean p | Right first cold | Right first told |
| --- | --- | --- | --- | --- |
| 0–0.35 | 0 | – | – | – |
| 0.35–0.6 | 4 | 0.44 | 67% of 6 | 67% of 9 |
| 0.6–0.8 | 10 | 0.67 | 72% of 18 | 87% of 15 |
| 0.8–0.9 | 39 | 0.85 | 89% of 87 | 95% of 88 |
| 0.9–1 | 49 | 0.94 | 97% of 115 | 92% of 127 |

## Every step

| App / job | Step | p | Cold | Told | Another route | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| coach-companion / plan-next-game | 1 the next match card | 0.9 | 0/3 | 2/3 | 0 | says easy, is hard |
| coach-companion / plan-next-game | 2 In or Out for each player | 0.9 | 3/3 | 3/3 | 0 | everyone needed more |
| coach-companion / plan-next-game | 3 Build schedule then Generate | 0.85 | 3/3 | 3/3 | 0 | everyone needed more |
| coach-companion / plan-next-game | 4 Publish | 0.85 | 3/3 | 3/3 | 0 | fits |
| coach-companion / plan-next-game | 5 Print | 0.9 | 3/3 | 3/3 | 0 | fits |
| coach-companion / mark-player-out | 1 Review game plan on the next match card | 0.9 | 3/3 | 3/3 | 0 | fits |
| coach-companion / mark-player-out | 2 Out on the player's row | 0.9 | 3/3 | 3/3 | 0 | fits |
| coach-companion / swap-two-players | 1 Open schedule on the next match card | 0.85 | 3/3 | 3/3 | 0 | everyone needed more |
| coach-companion / swap-two-players | 2 Edit again | 0.9 | 3/3 | 3/3 | 0 | fits |
| coach-companion / swap-two-players | 3 one player onto the other inside the segment's column | 0.7 | 3/3 | 3/3 | 0 | says hard, is easy |
| coach-companion / swap-two-players | 4 Publish schedule | 0.85 | 3/3 | 3/3 | 0 | everyone needed more |
| coach-companion / least-goalkeeper | 1 Open schedule on the next match card | 0.55 | 0/0 | 0/0 | 6 | unmeasured |
| coach-companion / least-goalkeeper | 2 down the page to Season impact | 0.8 | 0/0 | 0/0 | 6 | unmeasured |
| coach-companion / least-goalkeeper | 3 the smallest second number in the Goalkeeper column | 0.75 | 0/0 | 0/0 | 6 | unmeasured |
| coach-companion / game-day-sub | 1 Open schedule on the next match card | 0.85 | 3/3 | 3/3 | 0 | everyone needed more |
| coach-companion / game-day-sub | 2 Game day | 0.9 | 3/3 | 3/3 | 0 | fits |
| coach-companion / game-day-sub | 3 Start | 0.85 | 3/3 | 3/3 | 0 | fits |
| coach-companion / game-day-sub | 4 the player coming off, in Current lineup | 0.85 | 3/3 | 3/3 | 0 | fits |
| coach-companion / game-day-sub | 5 the player going on, under Replace from bench | 0.95 | 3/3 | 3/3 | 0 | fits |
| exploreda / average-web-home | 1 the Web bar in Sales channels | 0.85 | 3/3 | 3/3 | 0 | fits |
| exploreda / average-web-home | 2 the Home bar in Orders by category | 0.85 | 3/3 | 3/3 | 0 | fits |
| exploreda / average-web-home | 3 Average order value at the top | 0.97 | 3/3 | 3/3 | 0 | fits |
| exploreda / biggest-order-two-channels | 1 the Store bar in Sales channels | 0.85 | 3/3 | 3/3 | 0 | fits |
| exploreda / biggest-order-two-channels | 2 the Revenue column name | 0.65 | 0/0 | 0/0 | 6 | unmeasured |
| exploreda / biggest-order-two-channels | 3 Revenue again, for largest first | 0.85 | 0/0 | 0/0 | 6 | unmeasured |
| exploreda / biggest-order-two-channels | 4 the first row | 0.97 | 0/0 | 0/0 | 6 | unmeasured |
| exploreda / biggest-order-two-channels | 5 Store again to release it, and Wholesale | 0.65 | 2/2 | 1/3 | 1 | everyone needed more |
| exploreda / biggest-order-two-channels | 6 the first row again | 0.97 | 0/0 | 0/0 | 6 | unmeasured |
| exploreda / what-made-the-best-month | 1 the Calendar tab | 0.85 | 3/3 | 3/3 | 0 | fits |
| exploreda / what-made-the-best-month | 2 the highest point of Monthly revenue by channel | 0.85 | 3/3 | 3/3 | 0 | fits |
| exploreda / what-made-the-best-month | 3 the one dark day in November in Daily revenue through 2024 | 0.85 | 0/0 | 0/0 | 6 | unmeasured |
| exploreda / what-made-the-best-month | 4 that day's order in Orders on the selected dates | 0.85 | 0/0 | 0/0 | 6 | unmeasured |
| exploreda / compare-regions-in-the-box-plot | 1 the settings icon in the chart's header | 0.4 | 1/3 | 0/3 | 0 | fits |
| exploreda / compare-regions-in-the-box-plot | 2 Group by | 0.85 | 3/3 | 3/3 | 0 | fits |
| exploreda / compare-regions-in-the-box-plot | 3 Region from the list | 0.95 | 3/3 | 3/3 | 0 | fits |
| exploreda / compare-regions-in-the-box-plot | 4 the Labels tab | 0.85 | 2/3 | 3/3 | 0 | fits |
| exploreda / compare-regions-in-the-box-plot | 5 a new title in Chart title | 0.95 | 3/3 | 3/3 | 0 | fits |
| exploreda / add-average-delivery-by-region | 1 Add chart | 0.95 | 3/3 | 3/3 | 0 | fits |
| exploreda / add-average-delivery-by-region | 2 Row Chart or Bar Chart | 0.85 | 3/3 | 3/3 | 0 | fits |
| exploreda / add-average-delivery-by-region | 3 New average of a field… under Measure | 0.65 | 3/3 | 3/3 | 0 | everyone needed more |
| exploreda / add-average-delivery-by-region | 4 Delivery Days as the field to average | 0.85 | 3/3 | 3/3 | 0 | everyone needed more |
| exploreda / add-average-delivery-by-region | 5 Add to grid | 0.95 | 3/3 | 3/3 | 0 | fits |
| exploreda / add-average-delivery-by-region | 6 Place chart | 0.85 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / interview-opening | 1 the prep link in the Harborline Health interview row | 0.85 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / interview-opening | 2 the first finding | 0.97 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / record-sent | 1 Postings | 0.95 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / record-sent | 2 the Shortlist tab | 0.95 | 0/0 | 0/0 | 6 | unmeasured |
| job-hunt-kit / record-sent | 3 the Copperleaf Labs row | 0.95 | 3/3 | 3/3 | 0 | everyone needed more |
| job-hunt-kit / record-sent | 4 Mark applied… | 0.85 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / record-sent | 5 the day it was sent into Date | 0.9 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / record-sent | 6 Save | 0.95 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / resume-proof | 1 Resumes | 0.95 | 2/3 | 0/3 | 0 | says easy, is hard |
| job-hunt-kit / resume-proof | 2 the Lumen Ledger row | 0.95 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / resume-proof | 3 Claims | 0.75 | 3/3 | 3/3 | 0 | everyone needed more |
| job-hunt-kit / resume-proof | 4 the ACME-03 row, Shared chart component library | 0.9 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / resume-proof | 5 Basis and Limits | 0.97 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / best-paid | 1 Postings | 0.95 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / best-paid | 2 the All tab | 0.95 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / best-paid | 3 the Poor toggle | 0.65 | 0/3 | 0/0 | 3 | says easy, is hard |
| job-hunt-kit / best-paid | 4 the Base column header | 0.4 | 0/0 | 3/3 | 0 | says hard, is easy |
| job-hunt-kit / best-paid | 5 the top row | 0.95 | 0/0 | 0/3 | 0 | says easy, is hard |
| job-hunt-kit / best-paid | 6 why it is a poor fit | 0.97 | 0/0 | 0/0 | 0 | unmeasured |
| job-hunt-kit / strongest-pick | 1 Postings | 0.95 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / strongest-pick | 2 the Shortlist tab | 0.95 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / strongest-pick | 3 the scores and the order | 0.85 | 3/3 | 3/3 | 0 | fits |
| job-hunt-kit / strongest-pick | 4 the second row, Northwind Analytics | 0.95 | 3/3 | 2/3 | 0 | fits |
| job-hunt-kit / strongest-pick | 5 the requirement marked gap | 0.85 | 3/3 | 3/3 | 0 | fits |
| plan-viewer / lost-events | 1 Tasks | 0.85 | 0/1 | 3/3 | 2 | fits |
| plan-viewer / lost-events | 2 the billing webhooks row | 0.95 | 1/1 | 3/3 | 2 | fits |
| plan-viewer / lost-events | 3 the first paragraph | 0.97 | 1/1 | 3/3 | 2 | fits |
| plan-viewer / ready-work | 1 Steps | 0.85 | 3/3 | 3/3 | 0 | fits |
| plan-viewer / ready-work | 2 Agent | 0.65 | 2/3 | 1/3 | 0 | fits |
| plan-viewer / ready-work | 3 the rows whose status is Open | 0.85 | 3/3 | 3/3 | 0 | fits |
| plan-viewer / fix-wording | 1 Steps | 0.85 | 0/3 | 0/3 | 0 | says easy, is hard |
| plan-viewer / fix-wording | 2 Agent | 0.65 | 0/0 | 0/0 | 0 | unmeasured |
| plan-viewer / fix-wording | 3 the step title | 0.7 | 0/0 | 0/0 | 0 | unmeasured |
| plan-viewer / fix-wording | 4 the new wording and Enter | 0.95 | 0/0 | 0/0 | 0 | unmeasured |
| plan-viewer / check-back | 1 Tasks | 0.85 | 3/3 | 3/3 | 0 | fits |
| plan-viewer / check-back | 2 the status mark on the billing row | 0.85 | 3/3 | 3/3 | 0 | everyone needed more |
| plan-viewer / check-back | 3 4w | 0.65 | 3/3 | 3/3 | 0 | says hard, is easy |
| plan-viewer / feedback | 1 Needs you | 0.85 | 0/0 | 0/0 | 6 | unmeasured |
| plan-viewer / feedback | 2 the slow invitations recommendation | 0.95 | 3/3 | 3/3 | 0 | everyone needed more |
| plan-viewer / feedback | 3 Give feedback | 0.95 | 3/3 | 3/3 | 0 | fits |
| plan-viewer / feedback | 4 Include the existing owner next time | 0.9 | 3/3 | 3/3 | 0 | fits |
| plan-viewer / feedback | 5 Save note | 0.95 | 3/3 | 3/3 | 0 | fits |
| srcly / find_worst_function | 1 the Hot Spots tab above the explorer list (it opens on Tree) | 0.8 | 0/0 | 0/0 | 6 | unmeasured |
| srcly / find_worst_function | 2 the first row and its value | 0.85 | 0/0 | 0/0 | 6 | unmeasured |
| srcly / find_worst_function | 3 the small 'in <function>' link under the top row, not the row | 0.6 | 2/3 | 3/3 | 0 | fits |
| srcly / find_worst_function | 4 the function, with the metrics rail beside it | 0.85 | 0/0 | 0/0 | 6 | unmeasured |
| srcly / find_callers | 1 the function's name into the filter box | 0.95 | 0/0 | 0/0 | 6 | unmeasured |
| srcly / find_callers | 2 the function's row, to select it | 0.85 | 1/1 | 3/3 | 2 | everyone needed more |
| srcly / find_callers | 3 the References button in the inspector | 0.65 | 2/2 | 0/0 | 4 | everyone needed more |
| srcly / find_callers | 4 the names under Referenced by | 0.85 | 0/0 | 0/0 | 6 | unmeasured |
| srcly / hardest_job | 1 Journeys in the view switch | 0.85 | 2/3 | 3/3 | 0 | fits |
| srcly / hardest_job | 2 the row with the lowest percentage | 0.85 | 3/3 | 3/3 | 0 | fits |
| srcly / hardest_job | 3 that row's cell under Where clicking loses most | 0.97 | 3/3 | 3/3 | 0 | fits |
| srcly / hide_file | 1 the file's row in the tree | 0.4 | 3/3 | 3/3 | 0 | says hard, is easy |
| srcly / hide_file | 2 the eye button in the row | 0.85 | 3/3 | 3/3 | 0 | fits |
| srcly / keep_metric | 1 the Color menu above the map | 0.65 | 1/3 | 0/3 | 0 | everyone needed more |
| srcly / keep_metric | 2 the pin beside Nesting | 0.85 | 2/2 | 1/1 | 0 | fits |
| visual-notes / find-by-content | 1 a remembered word into Search notes | 0.95 | 3/3 | 3/3 | 0 | fits |
| visual-notes / find-by-content | 2 the row whose snippet is about the boiler | 0.95 | 3/3 | 3/3 | 0 | fits |
| visual-notes / find-by-content | 3 the pressure in the boiler section | 0.97 | 3/3 | 3/3 | 0 | fits |
| visual-notes / file-four-notes | 1 kitchen into Search notes | 0.95 | 0/0 | 1/2 | 4 | says easy, is hard |
| visual-notes / file-four-notes | 2 the checkbox that shows left of a row on hover | 0.4 | 0/0 | 1/3 | 3 | everyone needed more |
| visual-notes / file-four-notes | 3 the checkboxes of the other three | 0.95 | 0/0 | 1/3 | 3 | everyone needed more |
| visual-notes / file-four-notes | 4 Set path | 0.85 | 0/3 | 3/3 | 0 | says easy, is hard |
| visual-notes / file-four-notes | 5 home.kitchen, or the home and kitchen chips | 0.85 | 3/3 | 3/3 | 0 | fits |
| visual-notes / file-four-notes | 6 the Apply button | 0.95 | 0/0 | 1/2 | 4 | says easy, is hard |
| visual-notes / add-dated-task | 1 Tasks | 0.85 | 2/3 | 2/3 | 0 | fits |
| visual-notes / add-dated-task | 2 Renew my passport @2031-03-14 in the add box | 0.65 | 3/3 | 3/3 | 0 | says hard, is easy |
| visual-notes / add-dated-task | 3 Enter | 0.9 | 3/3 | 3/3 | 0 | fits |
| visual-notes / what-links-here | 1 sourdough starter into Search notes | 0.95 | 3/3 | 3/3 | 0 | fits |
| visual-notes / what-links-here | 2 the row titled Sourdough starter | 0.95 | 3/3 | 3/3 | 0 | fits |
| visual-notes / what-links-here | 3 to the foot of the note | 0.85 | 3/3 | 3/3 | 0 | fits |
| visual-notes / what-links-here | 4 the titles in the list | 0.97 | 3/3 | 3/3 | 0 | fits |
| visual-notes / restore-version | 1 camping into Search notes | 0.95 | 2/2 | 3/3 | 1 | fits |
| visual-notes / restore-version | 2 the camping list's row | 0.95 | 3/3 | 3/3 | 0 | fits |
| visual-notes / restore-version | 3 4 versions in the header | 0.85 | 3/3 | 3/3 | 0 | fits |
| visual-notes / restore-version | 4 Restore on the middle of the three | 0.4 | 1/3 | 0/3 | 0 | everyone needed more |
