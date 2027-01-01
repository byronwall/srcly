# Rules

srcly has its own rules for TypeScript, JavaScript and CSS. All of them are on by default. Each one below has code that breaks it, and says when srcly leaves the code alone. `srcly findings` and the **Findings** view rank **Bug** first, then **Dead**, then **Style**.

```bash
uvx srcly findings . --rule await-in-loop    # one rule's findings
uvx srcly rules off await-in-loop            # turn it off for this project
uvx srcly rules                              # every rule, and which are on
```

srcly also reports what `tsc`, ESLint, Ruff and [your own ast-grep rules](../rule-packs/) find. Turn those rules off in the tool's own config. See [Work through findings](../findings/) for which checks run and when.

## Bug

The code throws or does the wrong thing on some input.

<!-- rules: bug -->

### boundary

You write a promise about imports in `srcly.toml`, and this rule reports each import that breaks it. It checks nothing until you do. See [Import boundaries](../configuration/#import-boundaries).

```ts
// srcly.toml
[boundaries]
"core never imports UI" = { from = ["src/core/**"], import = ["src/ui/**"] }
// src/core/price.ts
import { formatPrice } from "../ui/format"; // finding
export const label = (cents: number) => formatPrice(cents);
// src/ui/format.ts
export const formatPrice = (cents: number) => `$${cents / 100}`;
```

### untested-property-target

A pure function with a shape that a property test can check, with 3 or more decision points, and no test that names it. The shapes are a string parser, a pair such as encode and decode, a sort comparator, a Python sort key, and a cleanup that gives the same answer twice. Only `srcly findings` runs this rule, not the app or `report`.

It reads JavaScript, TypeScript and Python:

- JavaScript and TypeScript use inferred and declared types, and need Node.js 18 or newer.
- Python needs no Node.js and never imports your code. It reads shapes from annotations, so it does not look for one in a function with no annotation on its result or first parameter, and says how many those are. It counts a function as pure only when it can follow every call in it; anything it cannot follow leaves the function out.
- Python methods are read too, including static and class methods. A method may read its object, not change it. One that only looks up an entry in its own tables is not a parser.
- Python parsers also take `bytes` or a list of lines. A scanner from a position, `(text: str, at: int) -> int`, counts, and so does text-to-text code that walks its input character by character.
- A Python function is named only by a Python test file, and a method by a test file that names its class and the method.

With no such file to read, the count is `N/A` and the line names these languages; that does not mean there is nothing to test. When it reads only some files, the line counts the others by reason.

```ts
// src/duration.ts
export function parseDuration(text: string): number { // finding
  const match = /^(\d+)(ms|s|m)$/.exec(text.trim());
  if (!match) return 0;
  const amount = Number(match[1]);
  if (match[2] === "s") return amount * 1000;
  if (match[2] === "m") return amount * 60000;
  return amount;
}
// src/main.ts
import { parseDuration } from "./duration";
console.log(parseDuration("5s"));
```

The same shape in Python:

```python
# shop/duration.py
def parse_duration(text: str) -> int:
    text = text.strip()
    if text.endswith("ms"):
        return int(text[:-2])
    parts = text.split(":")
    if len(parts) == 2 and parts[0] and parts[1]:
        return int(parts[0]) * 60000 + int(parts[1]) * 1000
    return 0
```

To start on a finding, give its place to `--starter`. srcly prints a property test, Hypothesis for Python or fast-check for TypeScript and JavaScript, with the inputs drawn from the annotations. It writes nothing. The property comes from the function's shape, so read the checks at the top of the test before you keep it.

A test that calls your function with made-up inputs can do harm if the function does more than it seems to, so srcly prints one that runs only when it can account for everything:

- Every call in the function, and in the functions it calls, is on a short list: harmless builtins, methods of text, numbers, lists, dicts and sets, and listed parts of `re`, `math`, `itertools`, `collections`, `json` and a few more.
- The drawn inputs are plain data, and no object of your project has to be built.
- Importing the module, and the project modules it imports, runs nothing outside that list and the usual module set-up. Installed packages are imported as they are.
- Every import can be placed. Tests can be set to import from folders srcly does not know of, so a name that some other code in the repository could answer to means no.

Otherwise, and for TypeScript and JavaScript, every line is printed as a comment with the reason at the top, and the calls are left for you to write. Expect this often: a module that imports something srcly cannot account for gets no runnable test. This is a reading of the code and not a sandbox, so read the function before you run the test. It can still hang or use much memory on a large input.

```bash
uvx srcly findings . --starter shop/duration.py:1
```

### settled-result-ignored

`Promise.allSettled` never rejects. When nothing reads its result, a failed write is lost and the caller sees success.

```ts
// src/archive.ts
export async function archiveAll(ids: string[]) {
  await Promise.allSettled(ids.map((id) => prisma.note.update({ where: { id }, data: { archived: true } }))); // finding
  return { ok: true };
}
```

Read the result and report the failures, or use `Promise.all`. srcly leaves it alone when each item handles its own failure, or when a comment above it says that the work is best effort.

### parent-then-children

A row is created, then rows that point at it, with no transaction. When a child fails, the parent stays half built.

```ts
// src/create-order.ts
export async function createOrder(items: { sku: string }[]) {
  const order = await prisma.order.create({ data: {} }); // finding
  for (const item of items) {
    await prisma.orderItem.create({ data: { ...item, orderId: order.id } });
  }
  return order;
}
```

Put both in `prisma.$transaction`, or in your database's own transaction or batch call.

### solid-returned-cleanup

Solid ignores a function that `onMount` or `createEffect` returns, so the cleanup never runs. This is a React habit. `srcly fix` rewrites it to `onCleanup`.

```tsx
// src/Clock.tsx
import { createSignal, onMount } from "solid-js";
export function Clock() {
  const [now, setNow] = createSignal(Date.now());
  onMount(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer); // finding
  });
  return <time>{now()}</time>;
}
```

### silent-catch-effect

An empty `catch` around a database write or an outside call. The failure is not logged, shown or returned.

```ts
// src/rename.ts
export async function rename(id: string, title: string) {
  try {
    await prisma.note.update({ where: { id }, data: { title } });
  } catch {}
}
```

Log it, return it or let it throw. A comment in the `catch` that says why it is safe also clears the finding.

### dropped-promise

Nothing awaits, returns, stores or catches the promise, so its failure is lost. This is a [data-flow rule](#where-data-flow-rules-show).

```ts
// src/save.ts
async function save(title: string): Promise<void> {
  await fetch("/api/notes", { method: "POST", body: title });
}
export function onSave(title: string) {
  save(title); // finding
}
```

Await it, return it or add a `.catch`.

## Dead

Code that never runs, or that nothing uses.

<!-- rules: dead -->

### unreachable-file

No entry point imports the file, directly or through other files. srcly finds entries from routes, `package.json`, scripts and tool configs. If it misses one, add it under [`[reachability]`](../configuration/#entry-points).

```ts
// src/main.ts
export const app = "notes";
// src/old-editor.ts
export const editor = "nothing imports this file";
```

srcly never deletes a file, because a framework can load one with no import. A finding is `low` confidence when another file names this one, for example in a script.

### unused-export

Nothing uses the export, in its own file or in another.

```ts
// src/main.ts
import { used } from "./text";
console.log(used("a"));
// src/text.ts
export const used = (text: string) => text.trim();
export const unused = (text: string) => text.toUpperCase(); // finding
```

### test-only-export

Only tests use the export. Either the code is dead, or the test checks something that the product does not need.

```ts
// src/main.ts
import { used } from "./slug";
console.log(used("a"));
// src/slug.ts
export const used = (text: string) => text.trim();
export const slug = (text: string) => text.replace(/ /g, "-"); // finding
// src/slug.test.ts
import { slug } from "./slug";
test("slug", () => expect(slug("a b")).toBe("a-b"));
```

When the file itself also uses the name, the finding has `low` confidence: the export is there for the test.

### dead-nullish-fallback

A `??` or `?.` on a value whose type is never null or undefined, so the fallback never runs. It uses the project's own TypeScript, and needs `strictNullChecks`.

```ts
// src/title.ts
type Note = { title: string };
export function heading(note: Note) {
  return note.title ?? "Untitled"; // finding
}
```

Delete the fallback, or correct the type if the value can really be missing. srcly leaves alone index lookups such as `rows[0]`, casts, browser feature checks, the inputs of `"use server"` functions and files in a `ui/` folder.

### impossible-defense

The types say that the guard can never fire. It reads the whole flow of the value, so it also finds guards that `dead-nullish-fallback` cannot. This is a [data-flow rule](#where-data-flow-rules-show).

```ts
// src/count.ts
export function countWords(text: string) {
  const words = text.split(" ");
  return words?.length; // finding
}
```

## Style

The code works. The finding is about how it reads, or what makes it hard to change.

<!-- rules: style -->

### duplicate-type

A file declares its own copy of an object type that another file exports. A change to the exported type does not reach the copy. The rule needs 3 or more fields that match, and half of the copy's fields.

```ts
// src/notes.ts
export type NoteDetail = { id: string; title: string; body: string };
// src/panel.ts
type NoteDetail = { id: string; title: string; body: string }; // finding
export const show = (note: NoteDetail) => note.title;
```

### duplicate-helper

The same helper function is declared in 2 or more files of a package. When the bodies differ, the finding says so and ranks as a bug with low confidence: callers in different files can get different answers.

```ts
// src/list.ts
function formatBytes(size: number) { // finding
  return size < 1024 ? `${size} B` : `${Math.round(size / 1024)} KB`;
}
export const row = (size: number) => formatBytes(size);
// src/detail.ts
function formatBytes(size: number) {
  return size < 1024 ? `${size} B` : `${Math.round(size / 1024)} KB`;
}
export const total = (size: number) => formatBytes(size);
```

A name with one word, such as `plural`, needs the same body in 3 or more files.

### import-cycle

Files import each other in a loop while they load. Load order then decides whether an import is defined yet. srcly gives one finding for each loop, on the import whose removal breaks most of it.

```ts
// src/user.ts
import { teamName } from "./team";
export const userLabel = (id: string) => `${id} of ${teamName(id)}`;
// src/team.ts
import { userLabel } from "./user"; // finding
export const teamName = (id: string) => `team ${id}`;
export const teamLabel = (id: string) => userLabel(id);
```

An import used only as a type does not count, and neither does an import inside a function. The finding ranks as a bug when a file reads an imported value while it loads.

### comment-restates-code

Every word of the comment is already in the next line of code. It has `low` confidence.

```ts
// src/load.ts
export function load(id: string) {
  // get the user
  const user = getUser(id);
  return user;
}
```

srcly leaves a comment alone when it gives a reason, holds a marker such as `TODO`, or divides sections.

### copied-type-cast

A cast onto another declaration of the same type name. The cast is what stops `tsc` from comparing the two copies.

```ts
// src/api.ts
export type Doc = { id: string; title: string };
export const fetchDoc = async (id: string): Promise<Doc> => ({ id, title: "" });
// src/view.ts
import { fetchDoc } from "./api";
type Doc = { id: string };
export const open = (id: string) => fetchDoc(id) as Promise<Doc>; // finding
```

### await-in-loop

Each pass of the loop awaits a call, so 100 items cost 100 round trips. A loop over a database result has `[db]` in its message and ranks higher.

```ts
// src/sync.ts
export async function sync(ids: string[]) {
  for (const id of ids) { // finding
    await fetch(`/api/notes/${id}`, { method: "POST" });
  }
}
```

Use `Promise.all` or one batch query. srcly leaves alone loops that must be serial: retries, pagination, a transaction client, or a loop that can stop early. For any other, put `// srcly: serial` and the reason on the line above.

### ts-nocheck

`@ts-nocheck` turns type checking off for the whole file.

```ts
// src/legacy.ts
// @ts-nocheck
export const legacy = 1;
```

### ts-ignore-without-reason

`@ts-ignore` or `@ts-expect-error` with no words after it. Write the reason on the same line to clear it.

```ts
// src/shim.ts
// @ts-ignore
export const version = window.appVersion;
```

### non-null-chain

Two or more `!` assertions in one chain.

```ts
// src/city.ts
export const city = (user: User) => user.address!.city!.name; // finding
```

### explicit-any

A written `any`. An `any` that the compiler infers is not reported.

```ts
// src/parse.ts
export const parse = (text: string): any => JSON.parse(text); // finding
```

### export-used-in-file-only

Only its own file uses the export. `srcly fix` drops the word `export`.

```ts
// src/main.ts
import { area } from "./shape";
console.log(area(2));
// src/shape.ts
export const square = (side: number) => side * side; // finding
export const area = (side: number) => square(side);
```

### weight-on-select

The font weight changes only in the selected, active or current state. Bolder text is wider, so a selection moves its neighbors. Show the selection with a color or a background.

```css
/* src/tabs.css */
.tab { font-weight: 400; }
.tab.selected { font-weight: 600; } /* finding */
```

### left-accent

A colored left border of 2px or more, on an element with no full border. srcly skips gray ones, such as tree guides.

```css
/* src/note.css */
.note { border-left: 3px solid #2563eb; } /* finding */
```

### all-caps-label

Text drawn in capitals with CSS or with Tailwind's `uppercase`.

```css
/* src/label.css */
.label { text-transform: uppercase; } /* finding */
```

The three UI rules read Tailwind classes, CSS, SCSS, style objects and style props. They do not read tagged templates, or Vue, Svelte and Astro files. To keep one place as it is, put a comment with `srcly: ui-ok` and the reason on that line or the line above.

### repeated-fork

A component tests the same value, such as `props.kind`, at several places in its markup. Split it into one component for each case. This is a [data-flow rule](#where-data-flow-rules-show).

```tsx
// src/Card.tsx
export function Card(props: { kind: "note" | "task"; title: string; body: string; due: string }) {
  return (
    <article>
      {props.kind === "task" ? <input type="checkbox" /> : null}
      <h2>{props.title}</h2>
      {props.kind === "task" ? <time>{props.due}</time> : <p>{props.body}</p>}
    </article>
  );
}
```

### context-relay

A parent reads a context hook and passes the values as props to a child in the same feature. The child can read the context itself. This is a [data-flow rule](#where-data-flow-rules-show).

### broad-prop-bundle

The same as `context-relay`, with three or more plain props. This is a [data-flow rule](#where-data-flow-rules-show).

## Where data-flow rules show

`dropped-promise`, `impossible-defense`, `repeated-fork`, `context-relay` and `broad-prop-bundle` come from the data-flow engine. They need a TypeScript project and Node.js 18 or newer. Read them in the app's **Findings** view or in `report.md`. `srcly findings` does not print them.
