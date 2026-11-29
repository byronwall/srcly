# Test Atlas manual pilot

**Question:** Can someone new to a repo rapidly find an appropriate verification step, state which boundary is real, and avoid claiming proof that the test does not provide?

**Verdict:** Use searchable claim cards and a small behavior matrix generated from the same source. Keep a boundary X-ray one click away for mixed cases. No evidence yet that a richer map beats a plain linked list. Draftably exposed two worthwhile additions to the model: conditional runner selection and a packaging step that prepares a browser fixture without running it.

## Visuals and experiment

| Treatment | What it showed | Where it fell short |
|---|---|---|
| [Suite map](suite-map.md) | The fastest orientation to PR, nightly/main, release, and local lanes. It explains why a runner name is not a gate. | Takes another click for exact assertions or whether a specific case crosses a seam. |
| [Behavior matrix](matrix.md) | Puts complementary claims together. The best example is Srcly's historical-source contract: service assertion next to mixed real/synthetic browser assertion. | More hierarchy than needed for an exact known test name. Wide tables can be hard to scan on phones. |
| [Boundary X-rays](x-rays.md) | Strongest control against the two misleading interpretations: browser 404 proves server error; browser entry import proves browser launch. | A diagram for every straightforward unit case would be busy and expensive to maintain. |
| [Change checklist](change-checklists.md) | Turns “I changed this” into one runnable test, a second more representative check, and explicit residual risk. | High-value but editorial. Does not adapt to uncurated changes or setup cost by itself. |
| [Plain linked list](linked-list.md) | Same facts, source links and limits as matrix. Competitive for exact names or P8-style single witnesses. | Need to regroup rows mentally for P1, P2 and P7; cannot assume this effort difference makes the matrix faster for others. |
| [Raw source search](source-search.md) | All 9 answerable prompts surfaced every target **file** with informed queries. File ranking was as low as seventh, and exact-name P8 was trivially easy. | File hits aren't assertion hits. P5 finds the correct browser file for the wrong case; P9 surfaces packaging but requires script/workflow reading to separate the proof. |

I read and tagged 16 Srcly cases/checks and 13 Draftably cases/checks. This is an author walkthrough and retrieval replay, **not a blinded usability test**. Source search used terms chosen with prior repo knowledge. I applied all 11 fixed prompts to the six treatments, checked the winning answer against pinned source, and recorded the decisive behavior in the [walkthrough ledger](walkthrough.md). For the two deliberately unmapped questions the correct response was “unknown from this map.” Zero hits in a particular query is not proof the repo lacks a test. Human answer time was not measured: repeat visits by the map author would be contaminated. [Run receipts](run-receipts.md) measure command wall time, not comprehension.

### What changed when Draftably was the repo

- **Lanes need selectors.** The edit-matrix file is found by ordinary Vitest, but its cases are gated by `EDIT_MATRIX=1`. A test catalog that assumes discovery means execution gives a wrong answer.
- **Artifacts are not runs.** `runtime:pack-check` installs an actual tarball, checks Node/TypeScript and prepares a static browser demo. `prove:runtime` separately starts Chromium. This is a useful model distinction even if both commands live in one nightly family.
- **Existing docs are a strong baseline.** Draftably's CHECKS.md is better than a generic generated tree for orientation. The atlas adds side-by-side claim boundaries and workflow links; it should complement that guide rather than replace it.
- **Not every proof is conventional.** Draftably has geometry parity to a reference version, assertion-based scripts, visual review, performance checks and real browser host proofs. Srcly has sampled analyzer outcome deltas. Do not force all into unit/integration/E2E or mix them into a global quality score.

## Replay

Check out the two [pinned revisions](../shape-brief.md#study-basis) in separate clean directories. From the Srcly repo with these docs:

```sh
python3 docs/intent/test-atlas/pilot/replay.py --check --srcly /path/to/pinned-srcly --draftably /path/to/pinned-draftably
```

This validates each path and line reference against Git, reruns search, and checks committed Markdown output. Remove `--check` to regenerate it. `render-overview.py` regenerates the two SVGs. Source links pin the original commits; the files in this PR are hand-labeled research material, not new production inputs.
