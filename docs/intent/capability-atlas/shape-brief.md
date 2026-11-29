# Shape: a capability atlas with source receipts

**Outcome:** Give people and agents a faster way to find the correct code and proof for an unfamiliar change.

**Primary flow:** Pick a capability or recurring task → read the short orientation → open the actual implementation and verification.

## Feature scope

```text
Capabilities (planned addition; Files stays available)
├── Three maintained cards: Analyze a repo, Trace a value, Review a change
│   ├── Stable identity, entry points, proof, constraints and linked docs
│   └── Overlapping roles and a visible unmapped state
├── Human guide and agent recipe from the same map
│   ├── Git-pinned references and an exact verification command
│   └── Compact outputs, with no rewrite of hand-authored instructions
└── Drift check at a selected revision
    ├── Checked, needs review, or not verified
    └── Proposed changes to anchors and claims, never silent reclassification
```

## Behavior

| Situation | Expected behavior |
| --- | --- |
| A path helps two different jobs | Link it from both groups with explicit roles. Do not sum LOC across overlapping groups as if they were disjoint. |
| A group has import support but no proof of runtime ownership | Show the import as supporting evidence, not an authoritative boundary. |
| A linked test is removed | Mark that verification missing. Do not let another test of a similar name inherit its claim. |
| A path moves | Suggest a rebind when evidence is clear; keep the old anchor and revision for audit. Ambiguous matches stay unmapped until reviewed. |
| Actual source change is unrelated to an approved claim | Update any relevant raw facts. Avoid editing prose or adding a doc PR simply because the file changed. |
| The map does not know the answer | Show unknown/unmapped, explain coverage, and keep raw navigation one click away. |

## Decisions and boundaries

**Source of truth:** Store a small maintainer-owned map in the repo; store generated facts separately and tie them to revision and extractor version. A claim can record observed behavior, approved intent, or unconfirmed inference. A source anchor and an approval are different things. When a receipt cannot be located at the selected revision, show the last checked revision and do not claim freshness.

**Appetite:** One useful route and test link per capability, paired human/agent cards, and a repeatable drift check. Reuse the native Srcly report, tree, and resolved import graph. Reuse useful material from CODE_MAP rather than migrating it or making it generated in this slice. Do not build clustering into product navigation or add an LLM requirement to read the map. Roll back by removing the entry link or not passing the optional map: normal Srcly is unchanged.

**First proof:** Can an unfamiliar person or agent find the right entry and verify a real cross-package change with fewer wrong turns?

**Try:** Give participants counterbalanced unseen tasks on pinned fixtures. Compare ordinary Files, CODE_MAP, and permitted search with the same setup plus the atlas. Separately exercise a rename, deleted check, changed contract, new or unmapped file, and an unrelated or whitespace-only change.

**Observe:** Score correct entry point and verification, unnecessary opens, time to evidence, and false confidence separately. Check that only affected claims need review and generated docs stay byte-identical on the no-op control.

**Decide:** Promote the capability view only if it helps on unseen work without hiding failed verification or stale pointers. If docs and recipes do as well, ship those first and keep a new browser surface optional.
