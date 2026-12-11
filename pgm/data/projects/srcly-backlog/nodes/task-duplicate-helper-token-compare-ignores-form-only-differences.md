---
id: task-duplicate-helper-token-compare-ignores-form-only-differences
label: Duplicate-helper token compare ignores form-only differences
type: task
status: implemented
parent: area-findings-structure-rules-eval-2026-12
---
7 of 14 "this copy differs" claims on srcly are wrong: trailing commas, `=> x` vs `{ return x }`, type annotations and `as T` in the body. Locals are not renamed by position (explorEDA `toLinear`, VN `addDays`).

Repro (all print False): see `evals/srcly/report.md` section B in TASK-0139.

Done: those cases compare equal; rerun srcly: still 44 groups, the 7 listed claims read "same body".
