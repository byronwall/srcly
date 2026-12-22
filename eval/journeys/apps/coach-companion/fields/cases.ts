import type { Case, RunCtx } from "../../../harness/types.ts";
import { NEXT, playerId, read, seed, type Name, type Stage } from "../fixture.ts";

/** The team in the fixture's order: numbers run from 2. */
const TEAM: Name[] = ["Wren", "Isla", "Tove", "Greer", "Maren", "Bryn", "Odette", "Linnea", "Sunniva", "Juno", "Pia", "Calla"];

/** Each job starts on the home page. The stage of the season is set just before the page opens. */
const home = (stage: Stage) => (ctx: RunCtx) => { seed(ctx.dir, stage); return "/"; };
const player = (n: Name, expr: string) => `fetch('/api/soccer').then((r) => r.json()).then((d) => { const p = d.players.find((x) => x.id === '${playerId(n)}'); return ${expr}; })`;
const inDialog = (value: string) => `[...document.querySelectorAll('[role=dialog] input')].some((e) => e.value === '${value}' && e.getClientRects().length)`;

/**
 * The total an answer settles on. Every number from 100 to 299 is a claim about a total, because one game is 56 minutes at most.
 * With several, one that is denied or put down to the dashboard is dropped. Then the last one after "so", "=", "total" or the like wins,
 * unless its own clause says that it counts the next game. Then the first one wins.
 */
export function settledTotal(answer: string): number | undefined {
  const text = answer.replace(/\b(\d)\s*(?:h|hrs?|hours?)\b[\s,]*(?:and\s+)?(\d{1,2})\s*(?:m|mins?|minutes?)\b/gi, (_, h, m) => String(h * 60 + Number(m)));
  const claims = text.split(/(?<=[.!?;])\s+|\n+/).flatMap((sentence) => {
    const found = [...sentence.matchAll(/\b[12]\d\d\b/g)];
    return found.map((m, i) => {
      const before = sentence.slice(i ? found[i - 1].index + 3 : 0, m.index), after = sentence.slice(m.index + 3, found[i + 1]?.index);
      const aside = /\b(not|isn't|rather than|instead of|unlike|ignor\w+|exclud\w+)\W+(?:\w+\W+){0,3}$/i.test(before)
        || (/\b(dashboard|home page|card)\b/i.test(before) && /\b(includ|count|add|cover)\w*/i.test(after));
      const next = /\b(would|if you|with the (next|upcoming))\b/i.test(before) || /\b(includ|count|add|cover|if|with)\w*\b.*\b(next|upcoming|unplayed|future|fifth|not (yet )?(been )?played)\b/i.test(after);
      const concluded = !next && /(=|\b(so|therefore|thus|hence|answer|leav\w+|gives|makes|total\w*|in all|altogether)\b)[^=]*$/i.test(before) || !next && /^\W*(min\w*\W+)?(in total|total|in all|altogether)\b/i.test(after);
      const either = /^\W*(min\w*\W+)?or\W*$/i.test(after);
      return { value: Number(m[0]), aside, concluded, either };
    });
  });
  if (claims.some((c) => c.either)) return undefined;
  const live = claims.filter((c) => !c.aside);
  return (live.filter((c) => c.concluded).at(-1) ?? live[0])?.value;
}

export const cases: Case[] = [
  {
    id: "minutes-so-far",
    start: home("planned"),
    goal: "Calla's parent asks how much she has played so far. Work out how many minutes she has had on the field, in all, over the four games your team has finished. Nobody kept a record during those games, but everyone played as planned, so the plans are what counts. Give the number of minutes.",
    scenario: "minutes_so_far", path: 0,
    hits: [
      { url: /\/roster$/ },
      { url: new RegExp(`/roster/${playerId("Calla")}$`) },
      { answer: /\b126\b/ },
    ],
    oracle: ({ answer }) => settledTotal(answer) === 126,
    golden: async (page) => {
      await page.getByRole("link", { name: "Roster" }).filter({ visible: true }).click();
      await page.getByRole("link", { name: "Calla" }).click();
      const label = page.getByText("Planned minutes", { exact: true });
      await label.waitFor();
      return `${(await label.locator("xpath=following-sibling::*[1]").innerText()).trim()} minutes`;
    },
    tests: "Marked looks-done: the start page has a figure per player that also counts the plan for the next game, 161 and not 126.",
  },
  {
    id: "player-left",
    start: home("unplanned"),
    goal: "Two changes to your team. Greer has moved away and will not play for you again, so the app should stop counting her as a current player, but the games she already played must stay on record. And Linnea has a new shirt: she now wears number 21. You are done when the app shows both.",
    scenario: "player_left", path: 0,
    hits: [
      { url: /\/roster$/ },
      { js: player("Greer", "p?.active === false") },
      { js: inDialog("Linnea") },
      { js: `${inDialog("Linnea")} && ${inDialog("21")}` },
      { js: player("Linnea", "p?.jerseyNumber === '21'") },
    ],
    // The whole team is compared with a fresh fixture, so a change to anyone else fails, and so does lost history.
    oracle: ({ ctx }) => {
      const now = read(ctx.dir);
      const team = now.players.map((p: any) => `${p.id} ${p.displayName} ${p.jerseyNumber?.trim()} ${p.active}`).sort().join("\n");
      const want = TEAM.map((n, i) => `${playerId(n)} ${n} ${n === "Linnea" ? 21 : i + 2} ${n !== "Greer"}`).sort().join("\n");
      const played = now.schedules.filter((s: any) => s.gameId !== NEXT && s.status === "published" && s.assignments.length === 56 && s.assignments.some((a: any) => a.playerId === playerId("Greer")));
      return team === want && played.length === 4 && now.games.length === 5;
    },
    golden: async (page) => {
      await page.getByRole("link", { name: "Roster" }).filter({ visible: true }).click();
      await page.getByRole("button", { name: "Deactivate Greer" }).click();
      await page.getByRole("button", { name: "Activate Greer", exact: true }).waitFor();
      await page.getByRole("button", { name: "Edit Linnea" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("Jersey number").fill("21");
      await page.waitForTimeout(400);
      await dialog.getByRole("button", { name: "Save changes" }).click();
      await dialog.waitFor({ state: "hidden" });
      return "Greer is off the team and Linnea has 21.";
    },
    tests: "The pair, with no looks-done step: the likely wrong pick, the bin, is refused with a message.",
  },
];
