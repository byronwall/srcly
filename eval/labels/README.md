# Hand labels for `srcly eval`

Each dogfood run labels findings by hand. Store the labels here, so that `srcly eval` can replay them on every later srcly and show when a rule fit to one repo gets worse on another.

## Format

One file per labelled repo and commit: `<repo>-<short commit>.jsonl`. Each line is one label:

```json
{"repo": "explorEDA", "commit": "b7bad2a1f05833c4f097eb4aed0774f34451c8ef", "rule": "unused-export", "path": "packages/explorEDA/src/lib/fieldProfiles.ts", "line": 13, "symbol": "CategoryStatistics", "message": "`CategoryStatistics` is exported but never used", "verdict": "right-act", "source": "TASK-0123 run/checks/reach-results.md", "note": "optional"}
```

- `repo`: the checkout name. `srcly eval` looks for it at `~/Projects/<repo>`, or at the path that `--repo <repo>=PATH` gives.
- `commit`: the full commit the labels were made at.
- `rule`, `path` (relative to the repo root), `line`, `message`: copy them from `srcly findings --format json`.
- `symbol`: the name the message leads with (`` `name` ... `` or `name: ...`), or `null`. A label matches a finding with the same rule and path, on line and message first, then on symbol, then on line.
- `verdict`:
  - `right-act`: the finding is right, and the code should change.
  - `right-noise`: the finding is right, but no change is worth it (a test seam, a style hit in a one-off script).
  - `wrong`: the finding's claim is false.
- `source`: where the label came from (task, file, row).

## Add labels

1. Run `srcly findings <repo> --format json` and note the commit (`git rev-parse HEAD`).
2. Label a sample per rule, or every hit when you check a rule at product scope.
3. Write the lines into `<repo>-<short commit>.jsonl`. When a sample label and a product-scope fact disagree for the same hit, keep the product-scope one.
4. Run `srcly eval --repo <repo>=<checkout>`. When the new numbers are right, add `--write-baseline` and commit the labels with `baseline.json`.

## What `srcly eval` does

For each (repo, commit), it adds a temporary `git worktree --detach` at that commit, links the checkout's `node_modules` folders into it, runs `srcly findings --format json` with this srcly, and removes the worktree. Your checkout does not change.

Per repo and rule it prints the labelled hits still reported (right-act / right-noise / wrong), the right-act hits lost, the hits with no label, and precision: right-act over the labelled hits still reported. It exits 1 when a rule loses a right-act hit, or when a rule's precision on a repo falls below `baseline.json`.

## Sets

| File | Made at | Source |
| --- | --- | --- |
| `explorEDA-b7bad2a.jsonl` | explorEDA `b7bad2a`, srcly 1.19.0 | TASK-0123: samples in `run/checks/*-results.md`; product scope: 104 published `unused-export` names, 4 published `export-used-in-file-only` names and `BarDomain`, 12 published `test-only-export` names, all 61 `unreachable-file` hits (10 dead), all 85 `TS2307`/`TS7026` hits |
| `srcly-d73ae9a.jsonl` | srcly `d73ae9a5` | TASK-0115 W3 `untested-property-target` labels |
| `visual-notes-d6657ca.jsonl` | Visual Notes `d6657caf` | TASK-0115 W3 |
| `plan-viewer-9d35dec.jsonl` | plan-viewer `9d35dec` | TASK-0115 W3 |

TASK-0115 W3 labels map `real` to `right-act`; `not-real` because the function is trivial or has no useful property to `right-noise`; `not-real` for any other reason (tested, wrong shape, dead code) to `wrong`. The script that made these files is `~/Projects/planning/tasks/TASK-0127/w1.1/import_labels.py`.
