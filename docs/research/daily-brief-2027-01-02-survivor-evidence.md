# When should a judged survivor get another look?

origin: repo-reading-brief  
edition: [2027-01-02](https://chatgpt.com/space/page_98140f549f748191988e5796c372e541)  
topic: srcly.survivor-judgment-evidence-drift.v1

Research only. The decision to investigate is whether to highlight a **change in evidence** without changing any test verdict, score, or saved human decision.

## What exists

At main after #1365, see [the contract](../mutation.md) and the [mutation service](../../server/app/services/mutate/):

- `judgments.py` keys a decision by file, normalized symbol, operator kind, old/new text, function text hash and edit position. This is deliberate: adding blank lines above the function should not lose a review. The key does not describe the behavior of helpers. The projected judgment contains verdict, reason and time.
- `against.py` uses this identity to pair changed-test runs, declining ambiguous comparisons. A match answers “same edit?” not “same evidence?”. Do not weaken its comparability rules or assume the previous run is the one a human reviewed.
- `probe.py` distinguishes stable different output from same output, instability, timeouts and other outcomes. A clean replay can retract evidence. Use final results only. An unconfirmed survivor with different output is still unconfirmed.
- `command.py` groups harmless/noise survivors at the end. Both the reason and evidence survive. The guide explicitly acknowledges this conflict. This is a study of attention, not a claim of missing results. The failure mode below is inferred from inspection, not a CLI reproduction.

## Why this distinction

[Schuler and Zeller, May 2013](https://www.st.cs.uni-saarland.de/publications/files/schuler-stvr-2013.pdf) follow executed dependencies back from a test's checks. An unchecked return can be fine if the intended observation was that the call did not throw. [Just, Ernst and Fraser, July 2014](https://homes.cs.washington.edu/~mernst/pubs/state-infection-issta2014-abstract.html) separate local state differences from those that escape enclosing expressions. Their goal was fewer executions in Major. Neither paper establishes that a difference is important to a user, or that a reviewer should be interrupted. Borrow the distinctions, not the performance claims.

## Smallest falsifiable experiment

Use an isolated disposable project and cache. Do not share judgments. Use only a reviewed, deterministic local probe with no external effects. Do not run project-supplied commands automatically.

1. Put a pure helper returning zero in a separate module. The target price function subtracts the helper result only for totals strictly above 100. Test 99 and 101 for a positive result. Select the greater-than to greater-or-equal edit. Confirm it survives a full run. Probe the returned price at 100. Both outputs should be 100. Save a harmless decision with reason “discount is zero”. Retain the final receipt and identify the reviewed run explicitly.
2. Change only the helper to return 10. Rerun fresh with the same target, tests and probe. Expect the same judgment identity and unchanged test outcome but a new stable output difference: 100 vs 90. Confirm actual CLI placement, receipt fields, and any warnings before designing a change. If the edit is missing or unmatched, diagnose that first. Do not manufacture a paired CLI result.
3. Compare the current report with a paper mockup containing one pointer near the top: “Review again: price at 100 now differs. Previous reason: discount is zero.” Refer to the original row. Avoid claiming which dependency caused it. Do not duplicate the row in totals.
4. Re-judge the difference as acceptable and repeat unchanged. A policy that promotes every proven row forever fails this control. Add an assertion that price at 100 is 100. The resulting kill must remain a kill, never a pending review.

## Controls and decision

| Variation | Expected treatment |
| --- | --- |
| Move unchanged function down five lines | Same identity; no prompt just for movement |
| Edit inside target function | Existing dropped-judgment handling |
| Change an unrelated helper, output unchanged | No new divergence |
| Different probe input or missing reviewed receipt | Comparison unavailable, do not claim novelty |
| Flaky output, timed out, retracted, skipped, or not reached | Keep existing uncertainty, no claim of change |
| Noise decision, or intentionally accepted difference | Preserve rationale; measure separately from harmless |
| Same probe command but edited script or fixture | Command text alone does not establish comparable inputs |

Start with manually paired, synthetic receipts, then check what can be inferred from existing stored data. Compare three choices: status quo, flag every disagreement, or flag only a comparable transition from same to proven. For each, record first choice of row, whether reviewers identify the boundary test, repeated alerts after re-review and false claims of novelty. Require identical raw verdicts and counts, zero repeated alerts in the acceptance control and no new probe invocations. Stop if the cue does not improve discovery over the existing footer.

If there is no trustworthy link to reviewed evidence, prefer “current probe differs; prior evidence unknown” beside the existing reason over automatic promotion. Consider a local opt-in review reference only after demonstrating benefit. Do not put command lines, stdout, private paths or hashes of low-entropy outputs in shared judgment files. Dependency-wide invalidation would discard useful decisions on unrelated edits; a snapshot of probe evidence can also be misleading if inputs drift. Neither is a substitute for review.
