# Source-search baseline

Exact recorded `git grep -Ei` queries on pinned revisions and scoped paths. The queries are informed by the prompts and by prior knowledge of the repo. File hits are a retrieval proxy, not a correct answer. Rank is Git path order.

| Task | Query | Lines | Files | Expected witness file ranks |
|---|---|---:|---:|---|
| P1 | `deleted.*base&#124;exact.diff.side` | 9 | 5 | S1: 5, S3: 1 |
| P2 | `missing Git object&#124;historical_blob_unavailable` | 2 | 2 | S2: 2, S3: 1 |
| P3 | `stale_generation&#124;expectedGeneration` | 27 | 7 | S7: 7 |
| P4 | `bundled.engine&#124;installed wheel` | 3 | 2 | S14: 2 |
| P5 | `bucketed chunks&#124;reverted work` | 3 | 3 | S5: 3, S3: 1 |
| P6 | `quota exhaustion&#124;rate limit` | 0 | 0 | unmapped control |
| P7 | `shade as a repaint&#124;light page draws` | 4 | 3 | D1: 3, D4: 2 |
| P8 | `editor cannot start&#124;mock.*editor/mount` | 2 | 1 | D5: 1 |
| P9 | `packed runtime&#124;typeof document` | 7 | 5 | D9: 4 |
| P10 | `EDIT_MATRIX&#124;save.*drawn` | 6 | 4 | D6: 3 |
| P11 | `CDN.*cache miss&#124;previous release` | 0 | 0 | unmapped control |
