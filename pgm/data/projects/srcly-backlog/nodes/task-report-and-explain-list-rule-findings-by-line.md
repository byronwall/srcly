---
id: task-report-and-explain-list-rule-findings-by-line
label: Report and explain list rule findings by line
type: task
status: implemented
parent: area-findings-structure-rules-eval-2026-12
---
`srcly report` writes only a count line ("srcly boundaries: 15 findings, 15 errors"), and `srcly explain --at <file>` counts findings (`finding_count=40` on Visual Notes `research.edits.ts`) but names none. PR #775 says the report shows boundary findings.

Repro: `srcly report <VN snapshot> --out /tmp/r` then `grep -c import-cycle /tmp/r/*` gives 0 in every file. `srcly explain <VN> --at app/src/services/research/research.edits.ts` names no finding (the cycle is at line 5).

Done: report.md / action-plan.md / findings.json list rule findings (rule, path:line, message) ranked as `srcly findings` ranks them; explain --at lists the file's findings. "N errors" for boundary reads as error-severity findings, not tool errors. Checked on the three snapshots.
