---
id: task-duplicate-helper-finds-2-file-copies-and-ranks-drift-above-copy
label: Duplicate-helper finds 2-file copies and ranks drift above copy
type: task
status: implemented
parent: area-findings-structure-rules-eval-2026-12
---
`MIN_FILES = 3` gates entry, so an identical copy in exactly 2 files is never reported: 21 pairs on srcly, 6 copies and 2 drifts on explorEDA, 6 on VN. Role-word and one-word names are skipped even when bodies are identical (`lexical` x8, `plural` x7, `isTypingTarget` x4). `NAME` rejects a digit in the first word (`sha256Hex`). "Keep one and import it" is wrong when an identical body reads a file-local name that differs (`readCollapsed`: 3 storage keys). Drift with behavior risk ranks with plain copies.

Done: 2-file groups at identical or 85%+ alike bodies; role/one-word names when 3+ bodies are identical; digits allowed; the differing-local case says "pass it in"; drift sets higher per-finding stakes than copy. Precision stays at or above the eval's labels on the three snapshots.
