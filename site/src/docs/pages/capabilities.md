# Map capabilities

A capabilities map lists what your product promises, and ties each promise to the code that keeps it and the tests that prove it. It answers two questions that a file tree cannot: which code is behind this feature, and which features have weak tests?

The map is YAML in your repository, so it changes in the same pull request as the code. srcly fails the check when the two drift apart.

## Write the first entry

Put one file for each product area in `docs/capabilities/`. This one is `docs/capabilities/notes.yaml`:

```yaml
notes:
  title: Notes
  promise: Write notes and find them again.

save-note:
  parent: notes
  title: Save a note
  promise: A note with no title is saved as Untitled.
  implementation:
    - src/save.ts
  tests:
    - src/save.test.ts
```

A promise is something a person can see happen. Keep it to one or two sentences, and put how it works in `how`.

For a whole repository, let an agent write the first draft. Give it the [srcly-capabilities skill](https://github.com/byronwall/srcly/blob/main/skills/srcly-capabilities/SKILL.md).

## Give the rest of the code an owner

```bash
uvx srcly capabilities suggest            # an owner for each unclaimed file, with the reason
uvx srcly capabilities suggest --write    # accept them all
uvx srcly capabilities claim save-note src/editor --tests src/editor
```

`suggest` uses imports and Git history. In the example, it gives `src/list.ts` to `save-note`, because that file imports `src/save.ts`:

```text
save-note:  # +1 files, 2 LOC
  implementation:
    - src/list.ts  # 2 LOC; imports 1 of its files (src/save.ts); changed with its files in 1 commit
```

You can map one area at a time. Code that was unclaimed before your branch does not fail the check.

## Keep it true

```bash
uvx srcly capabilities check --base main
```

Run it in CI. It exits 1 when:

- a path in the map is gone, or a name in it no longer exists
- the branch adds a code file that no capability claims
- a built capability has no test

```text
Errors (1):
  [unclaimed-new-code] src/tag.ts (1 LOC) is new since base and no capability claims it
      → add it to the entry or implementation of the capability it serves
```

Use `state: planned` for something you have not built. Use `state: untested`, with a `reason`, for code that has no test on purpose.

## Use the map

| To do this | Use |
| --- | --- |
| See every promise, sized by its code | The **Capabilities** view in the app |
| Read one promise: files, tests, worst functions | `srcly explain . --capability save-note` |
| See which promises a branch touched | `srcly changes` or `srcly compare` |
| Size a change before you make it | `srcly capabilities footprint --capabilities save-note` |
| Learn whether a change stays in one area | `srcly capabilities shape`, which needs [`[layers]`](../configuration/#layers-and-flows) |

The [full reference](../capabilities-reference/) has every field and every rule of the check.
