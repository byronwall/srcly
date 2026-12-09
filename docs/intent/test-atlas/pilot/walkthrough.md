# Manual walkthrough ledger

Read with [prompts](prompts.tsv), [source-search replay](source-search.md), [linked-list control](linked-list.md), [matrix](matrix.md), [suite map](suite-map.md), [X-rays](x-rays.md), and [checklist](change-checklists.md). Findings below are qualitative; all views were reviewed by the author, not independent participants. In each row the final answer was checked against source rather than inferred from a test name. A view that doesn't contain enough evidence directs you to the exact other view or source rather than guessing.

| Prompt | What answered it | Comparison and caveat confirmed in source |
|---|---|---|
| P1 Wrong historical revision | Historical-source matrix then S1 + S3; checklist supplies exact command. | Linked-list rows split across browser and server paths. Grep returned the browser first and service fifth. The API verifies the source payload, browser verifies requested base SHA and visible historical contents. |
| P2 Missing Git data | S3 X-ray, then S2 in the matrix. | Either list or search gets correct files; following the phase change is essential. The real server is bypassed for the synthetic 404, while the service test injects failure of one Git operation. No natural full round trip proved. |
| P3 Obsolete generation | S7 selector and X-ray; nearby S8 and S16 are follow-ons, not aliases. | Grep hits seven files; the stale router case sits in the last. The fixture invokes a fake process over real stdio, not the actual analyzer. |
| P4 Bundle absent | Installed-app lane in the suite map, then S14. | Search reaches the test readily. Suite view adds the practical guarantee that this check runs from a wheel, not checkout dev mode; exact script shows bundled TypeScript assertion. |
| P5 Two-minute budget | Checklist picks S5 and expands to the Changes browser path. | Grep hits S3's file via the sibling Touched/Net case; file hit alone would be over-credit. Browser cases verify workflows but aren't a substitute for asserting exact sort order. Startup/readiness costs matter. |
| P6 GitHub quota control | No curated card; return to source. | No inference of absence from zero grep matches. Suite and X-ray views do not have enough info. |
| P7 Shade moves boxes | D1 model test plus D4 live host proof. | Matrix gives the two layers and the checklist gives runnable paths. Search finds both files but doesn't say which witnesses CSS vs the geometry invariant. |
| P8 Mount really starts? | D5 single list row and the mock at the top of the file. | Plain linked list and grep are sufficient; a full X-ray diagram here would mostly duplicate five words: “module replaced; no actual mount.” |
| P9 Node without DOM | D9 source and the workflow, then D13 if testing a live browser. | Packaging script calls Node and copies browser assets; only the separate browser script launches. Changed the initial hand label after inspecting and running both. |
| P10 Translation matrix lane | Suite map traces ordinary PR vs conditional/nightly/release; D6 pins the conditional case. | Default Vitest run confirmed 41 skips in this file. Focused package scripts are more useful than counting discovered cases. |
| P11 Production CDN control | No curated card; return to deployment evidence. | Do not substitute the real local browser or archive proof for observed production caching. Zero text hits are not proof of absence. |

**Disconfirming results:** A good source query was enough for P8. The matrix does not answer P5's budget question without the checklist. The X-ray and the checklist caught subtleties the first Draftably diagram got wrong. No measured time advantage is claimed; a future comparison should capture first-correct answer and false proof claims on fresh work.
