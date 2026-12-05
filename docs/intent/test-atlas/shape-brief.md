# Shape: evidence cards first, matrix second

**Outcome:** Find a runnable check and state its actual scope without guessing.

**Primary flow:** Pick a behavior or change → find a witness → see executed seams and selector → open source and inspect run evidence.

## Feature scope

```text
Test Atlas (planned addition; Files and search stay available)
├── Suite overview
│   ├── Local, PR, nightly, main and release lanes
│   └── Selector, prerequisite and actual run shown separately
├── Searchable evidence cards and behavior matrix
│   ├── Asserted claim and known exclusions
│   └── Git-pinned source and command
└── On-demand boundary X-ray
    ├── Named phases and substituted edges
    └── Executed check, fixture prepared, and unknown states
```

One revision-pinned witness record answers **what was asserted, what actually executed, how to run it, and what the result doesn't establish**. Group a small set of witnesses by behavior; open a boundary itinerary only for nontrivial cases. Let the view link directly to implementation, test body, and workflow without treating links of different strengths as equivalent.

## One behavior, several relationships

A claim can have assertion witnesses, observed runtime traces, expected-output fixtures, and receipts. Store these as distinct links. Give each witness a selector and phase-scoped boundaries, with substitutions annotated on the edge (not on the entire test). Model runner entry, lane filter, and separately observed run. For example, a built runtime proof can produce a browser fixture artifact consumed by a second job without proving that job executed.

Suggested data: stable claim ID; source revision/path/line/test name; execution phases and typed edges; check/purpose; fixture provenance and shared anchors; lane selection/conditions; command and prerequisites; proof and exclusions; optional receipt with input/fixture revision, outcome, elapsed time, attempts and environment. A weak or unresolved inference is visibly weaker. Before persisting a fresh receipt, tie it to the code and selected test, not simply to the branch name.

## Study basis

- [Srcly pinned source](https://github.com/byronwall/srcly/tree/dd1885ce6a93974f149d4aef33d6fef867b5e99f): Changes/revision evidence and Data Flow/availability, plus support lanes.
- [Draftably pinned source](https://github.com/byronwall/draftably/tree/04650908b0f17fa4b9bc09a46e268b96577507b4): theme/host, translation, and packaged consumption as transfer slices.
- [Manual trial](pilot/README.md): 29 witnessed checks, four views, two controls, 11 author walkthrough prompts. No measured user comprehension speed.

## Decisions and boundaries

Use the [capability atlas](../capability-atlas/shape-brief.md) for claim group names/IDs where it exists; test evidence remains usable without it. Keep the primary feature as “help me verify a change,” not a coverage dashboard.


**First proof:** Fresh readers select an appropriate command and accurately describe its proof.

**Try:** Give readers the same unseen changes with a rotated assignment to raw source, cards, or matrix and X-ray.

**Observe:** Record first correct source-backed answer, command success, irrelevant opens, and any overstated evidence.

**Decide:** Keep the matrix only if it helps cross-boundary answers without making direct lookups worse.
