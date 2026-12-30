# Public site

The site serves developers who want to try srcly on their own code, and readers who want to know how it works.
Its look comes from srcly itself: a real scan of srcly's own source is the one strong visual on the page.

## Layout

- The hero is a real treemap of srcly's own source at the captured revision, with the headline in a label block cut into it. It is the only framed section.
- Every other section is a heading, an optional one-sentence lead, and its content. Do not frame a section or name the source files behind it: a visitor can't act on that.
- Blocks inside a section share 1px rules like treemap tiles (`.steps`, `.views`, `.workflows`). Do not use floating cards with gaps or shadows, and do not nest frames.
- Say each fact once. A view gets one or two sentences and a link to its guide.

## Tokens

- Light follows the app's DESIGN.md (Precision Light Console): canvas `#f4f6f9`, paper `#fff`, ink `#0f172a`, rules `#e2e8f0` and `#cbd5e1`, links `#2563eb`.
- Dark is ink: canvas `#0b1220`, paper `#0f172a`, links `#8ab4ff`. The calm field and frames darken; red and yellow stay the same, so tiles read the same in both themes.
- Metric color is the app's calm plan (root `DESIGN.md`, "Metric color: calm by default"): calm field `#f7f5ef`, N/A `#ece9e1`, and two signal colors, red `#d63a2a` and yellow `#f4cb2c`. `signalFor` in `src/treemap.tsx` ranks the files in scope by the metric, with LOC as the weight: red is the hottest 3% of the weight, yellow the next 5%, each behind a floor from the catalog's color stops. A folder shows the worst color it holds. Use these colors only for data marks: tiles, swatches, the key, the logo.
- The treemap art is the app's Mondrian look: calm tiles, 1px ink lines, 2px ink frames on top-level folders, and bold folder labels in the folder's own case. Do not use the Transit art style; it is not on main.
- N/A is flat gray, never a signal color.
- Type: Inter for prose, labels and numbers; IBM Plex Mono only for paths, code and commands.

## Content rules

- Every claim matches the code. Metric definitions come from the catalog; command output comes from a real run.
- Screenshots come from `scripts/capture.mjs`. Captions name the subject and revision.
- The site must not imply that it scans visitor files, or that a missing measurement is 0.
- "How I built it" is Byron's voice. Keep its first-person claims to what the project page and its posts support.

## Docs pages

- Navigation groups: Start, Guides, Reference, How it works, and Project. A guide answers a question. A reference page lists every item. A fact lives on one page, and other pages link to it.
- Name a guide for what the reader wants to do, such as "Review changes".
- Start with the answer: a command, a table or a picture before the explanation. Do not end a page with a summary or a list of links.
- State a limit once, where it matters. Do not repeat that a signal is not proof.
- Keep the page title, the summary, "Copy as Markdown" and the source link in one heading area.
- Search results show matching text and link to the matching section.
- Screenshot figures open at full size; the image link still works without JavaScript.
