# User flow maps in srcly: how surfaces relate to capabilities

**Recommendation:** keep surfaces as their own nodes (option a). A surface names the capability IDs and files it touches and claims no LOC. Srcly reads maps from `docs/journeys/*.yaml`, finds map-shaped YAML anywhere else under `docs/`, opens any other `.yaml` in the repo by path, and shows them in a **Journeys** view. Borrow one thing from guides (option c): a surface's `capability:` resolves against the capability map like a guide reference does, so a typo or a removed capability is named, and a repo without a capability map still loads the map.

## The decision

How a surface in a schema v0 map (`docs/intent/user-flow-maps/shape-brief.md`) relates to srcly's capabilities (`docs/capabilities.md`).

| Option | Northwind map loads as schema v0 | Capability LOC and `shared-file` stay true | Map works in a repo with no capability map | Transitions and scenarios have a home | From a surface to its capability |
| --- | ---: | ---: | ---: | ---: | ---: |
| (a) Surfaces are their own nodes; `capability:` and `files:` point out | 10 | 10 | 10 | 10 | 7 |
| (b) A `surface` facet on capabilities | 2 | 4 | 1 | 3 | 10 |
| (c) A map is a kind of capability guide | 4 | 10 | 3 | 4 | 8 |

- **(a)** Schema v0 already has `capability:` and `files:` on a surface, so the Northwind map loads as written. Claiming no LOC leaves allocation and the `shared-file` rule alone: a page file can be both a capability's `entry` and a surface's file. The tie to capabilities is a lookup, not identity: the rail resolves the ID and links to the capability view; the reverse (capability → journeys that use it) is a later, cheap index.
- **(b)** Every surface would have to be a capability. The Rel app map lives in a repo with no capability map, so it could not load; surfaces would claim page files and collide with `shared-file`; and capability edges come from imports, while a click from the home page to Map view is not an import.
- **(c)** Guides own no coverage and already resolve capability IDs and code anchors, which is the right check. But a guide is a linear walkthrough with no graph: transitions, groups, several paths per scenario and odds would all be new guide fields, and the guide check fails on an unknown capability ID, which a throwaway map in another repo always has.

**Decisive tradeoff:** (b) is the tightest tie, but it fails the shape brief's own gate (render the converted map with no schema change beyond v0) and the throwaway use. (a) passes both, and the one thing it lacks, a checked link to capabilities, comes from (c)'s resolver.

**Watch:** if most durable maps end up with one surface per capability, revisit (b) as a generated view, not a schema merge.

## Naming

"Flows" is srcly's static call-graph view, "Guides" are capability walkthroughs, and "path" is already the repo parameter on every API (`?path=`) and a file path everywhere else. **Journeys** names what a person does in the app, and no srcly code uses the word. The view is `?view=journeys`, the folder `docs/journeys/`, and a map's stamps sit beside it as `<map>.lock.json`.

## Freshness

A durable map links surfaces to files. `<map>.lock.json` records each linked file's SHA-256 (the hash `srcly describe` uses for summaries) when someone stamps the map as reviewed. The view, `GET /api/journeys/map` and `srcly journeys check` compare: a linked file whose hash changed since the stamp is **changed** and the map needs review; a file that is gone is **missing**; a map never stamped is **unstamped**. The check never edits the map. A file a throwaway map names that is not in this repo (the Rel app map read from srcly) is **not in this repo**, named, never counted as fresh.

## Reading and writing a map in srcly

A map with scenarios opens on a **scorecard**: one sentence on how many jobs work today and how many the proposals improve, one row per scenario with the best path of each kind and the lift, and the proposed screens ranked by how many scenarios need them. A scenario opens with a **verdict** over its **step lanes**: best today against the proposal, the step that stops most people, and what the proposal needs built. Each lane is one path of equal-width step cards; a card's bar and number are that step's estimate, and the hardest step is marked. The focused step (`jstep`) shows below at full size with its screenshot; arrow keys walk the steps and switch lanes. The graph stays one switch away (`jmode=graph`) and fits the lit path.

For an agent, the same facts come as text: `srcly journeys show` prints the scorecard, a scenario or a surface in one call. Keeping a map current is a loop of `diff` (what changed in the linked code since the stamp commit, including map labels that are gone and new files no surface links), editing the map, `check` (every problem with its rule code and the YAML that fixes it), and `stamp`, which refuses to hide a code change the map did not follow unless given a reason. The loop and rules are in `docs/journeys/README.md`. The open view reloads within about two seconds when the map, its lock or a linked file changes, and the code viewer's **In journeys** names the surfaces that link the open file.

Schema v0 gained three optional additions here: `global: true` on a surface that is on every screen (a sidebar, an ask box), which a path may move to and through from anywhere; `effort` on a proposed surface (`S`, `M`, `L` or `XL`, or `{size, reason}`), so the build list can rank screens by points per unit of work; and `commit` and `reason` in the lock.

Proposals, added later and all optional, leave a map that has none unchanged:

- **Proposal files.** `<map folder>/<map name>/<proposal>.yaml` beside the map, each with `proposal` (its title), `summary`, `closes` (gap titles), `uses` (other proposal ids), `surfaces` (proposed, keyed by id, with `effort`), `transitions`, `paths` (keyed by scenario id) and `note`. The file name is the proposal's id. The format and rules are in `docs/journeys/README.md` › Proposals.
- **Inline proposed items** in a map still load, as one proposal with the id `in-map`.
- **API.** `GET /api/journeys/map` takes `proposal` (`today`, a proposal id, or `all`; the default is `all` when the map has proposals). The reply adds `proposal` (the selection), `proposal_folder`, `proposals` (one row per proposal and one for All: lift per scenario, new screens, points, units, points a unit, problem counts), and `proposal` on each surface, transition, path and problem that a proposal brings. `GET /api/journeys` adds a `proposals` count per map.
- **CLI.** `srcly journeys show --proposal <id|today|all>`; `show` lists the proposals; `check` prefixes a proposal's own problems with `[<id>]`.
- **Rules.** `inline-proposal`, `unknown-scenario`, `unknown-proposal`, `duplicate-surface` and `bad-proposal`.
- **View URL.** `jprop` (the proposal), `jmode=build` and `jmode=proposals`, and `jedge` and `jgroup` for a selected move or group on the graph.
