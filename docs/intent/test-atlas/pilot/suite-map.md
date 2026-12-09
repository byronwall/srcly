# Suite terrain: orient in one minute

## Srcly

![Srcly test overview](srcly-overview.svg)

**Default change loop:** client and engine `pnpm test` within their directories; server `uv run --locked pytest`. Use a focused selector before a whole suite. Client model tests do not start a server. Server tests range from direct service functions to ASGI requests that start a real local Node subprocess. Look at the case, not just the directory.

**PR gates:** build runs typecheck/lint and the three suites, then builds and tests the installed wheel. Browser launches built client + loopback API + real local engine where exercised, but individual requests can be intercepted. Survey separately analyzes a sampled corpus at two revisions. Main has a post-merge survey; it isn't ordinary test coverage.

[Browser setup](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/client/playwright.config.ts) · [Build and browser lanes](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/.github/workflows/release.yml) · [Survey](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/.github/workflows/survey.yml)

## Draftably

![Draftably test overview](draftably-overview.svg)

**Default change loop:** `pnpm check:fast` (typecheck, lint, format and Vitest) or run a focused Vitest file after the runtime build. The PR check runs source checks and `test:unit`; the actual workflow is more precise than reading the CI prose in CHECKS.md as applying to every lane.

**Nightly:** engine layout/sculpt/parity, edit matrix, browsers, packed/host consumers, service-boundary proofs, benchmarks and diagram quality. These are different kinds of evidence. `pnpm test:edits` sets `EDIT_MATRIX=1`; the test file sitting inside Vitest does not make those cases part of the default validation. The npm release command adds release checks for the candidate; consult the workflow for deployment checks, not the PR lane.

[Existing guide](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/docs/CHECKS.md) · [PR workflow](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/.github/workflows/ci.yml) · [Nightly workflow](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/.github/workflows/nightly.yml) · [Release workflow](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/.github/workflows/release.yml)

**Reading the drawings:** these are curated entry points, not exhaustive inventories or status indicators. A label in the right column is separate evidence, not necessarily a later stage of the same case. Follow S/D citations in the [matrix](matrix.md).
