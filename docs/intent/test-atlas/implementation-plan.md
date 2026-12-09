# Proof-first plan

## Plan at a glance

First prove the cards against fresh tasks. Build an adapter only if they help. Keep the UI optional.

## Implementation strategy

Prefer static, auditable evidence before automatic extraction. Start with the exact boundaries that changed the manual answers.

## Milestone 1: Fresh-reader comparison

### Desired end state

Freeze these cards. Give fresh readers or fresh agent sessions ordinary changes they have not seen. Compare a raw-source/guide arm, the linked list, and the matrix with on-demand X-ray, rotating order and providing the same task/time budget. Reserve a few differently worded questions and at least two questions outside the map. Record first correct cited answer time, whether the selector ran, whether scope was overstated, and number of irrelevant open files. When an arm can't answer, record that plainly.
## Milestone 2: Local read-only pilot

### Desired end state

Support claim IDs, execution phases, Git anchors, conditions, and optional run receipts for the small pilot. Auto-enumeration can seed paths, runners and workflow references; maintainers or cited analysis author behavior links and proof limits. Render human/agent views with no separate hand-maintained taxonomy. No network calls or automatic repo writes.
Test freshness before broadening. A renamed case should propose a rebind; a changed assertion, fake response, selected job, or fixture should invalidate the related claim receipt. An unrelated edit should be a no-op. A failed rebind or unsupported runner stays unknown, and raw repo search remains visible.
## Milestone 3: Optional Srcly entry

### Desired end state

Compare the static matrix with a read-only view that opens assertion and CI anchors, supports keyboard and narrow screens, and keeps raw search one click away. Then try the overlay only when inspecting a concrete source change.

## Below the cut line

No new test execution service, universal mock classifier, or required CI changes.

**Go/no-go:** Matrix earns its surface if it reduces wrong proof claims or time on cross-boundary tasks versus equally detailed cards without regressing single-witness lookup. If tied, keep searchable cards and possibly a generated overview page. Default labels, rendering surface, drift mechanism and time budget are decisions for implementation, not assumptions in this PR.

**Fast local loop:** `python3 docs/intent/test-atlas/pilot/replay.py --check --srcly /path/to/pinned-srcly --draftably /path/to/pinned-draftably`. This checks cited source and replay, not product code or success of the proposed UI.
