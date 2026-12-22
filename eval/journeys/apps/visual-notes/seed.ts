/** Fills the template database through the app's own note code. Run with vite-node from the clone's app/. All of it is fictional, with fixed dates. */
import { fromNoteMarkdown } from "~/lib/note-content/note-markdown";
import { prisma } from "~/server/db";
import { contentColumns } from "~/server/notes/note-store";
import { rebuildNoteIndex } from "~/server/notes/note-index";

if (!new URL(process.env.DATABASE_URL ?? "").pathname.startsWith("/visual_notes_audit_journeys_")) throw new Error("DATABASE_URL must name a visual_notes_audit_journeys_ database");

type Note = { id: string; title: string; path?: string; date: string; md: string };
const n = (id: string, date: string, path: string | undefined, title: string, md: string): Note => ({ id, date, path, title, md });

const camping = (rows: string[], intro: string) => `${intro}\n\n${rows.map((r) => `- ${r}`).join("\n")}\n`;
const CAMP = {
  first: camping(["Tent", "Two sleeping mats", "Stove", "Lantern", "Water bags"], "What to pack for the lake."),
  lenders: camping(["Tent, lent by Priya", "Two sleeping mats, lent by Anders", "Gas stove, ours", "Lantern, lent by Marguerite", "Water bags, ours"], "What to pack for the lake, and whose it is."),
  third: camping(["Shelter: tent and pegs", "Sleep: two mats and bags", "Cook: gas stove and lighter", "Light: lantern", "Water: two bags"], "What to pack for the lake, by kind."),
  now: camping(["Shelter: tent, pegs, mallet", "Sleep: two mats, two bags, pillow", "Cook: gas stove, lighter, one pan", "Light: lantern, head torch", "Water: two bags, filter"], "What to pack for the lake, by kind, with the extras."),
};

const notes: Note[] = [
  n("jn-house-log", "2026-02-03", "home.repairs", "House log", `Things that broke and who came.

## Roof

Two tiles slid off in the November storm. Oskar put them back in an hour and would take only coffee.

## Boiler

The heating went cold on January 9. Marek came the next day and changed a valve on it, 185 in cash. He said the pressure gauge is the first thing to look at when the rooms go cold, before anyone calls him. He wants it kept at 1.4 bar, and topped up from the grey tap under the sink.

## Back door

The lock sticks when it rains. Graphite powder helps, oil makes it worse.
`),
  n("jn-tiles", "2026-01-12", undefined, "Tile samples", "Took four home for the kitchen wall. The sea green one looks grey after dark. The off-white one hides the grout.\n"),
  n("jn-worktop", "2026-01-13", undefined, "Worktop quote", "Oak for the kitchen: 1,140 fitted, three weeks. Laminate: 390, one week.\n"),
  n("jn-fan", "2026-01-15", undefined, "Extractor fan sizes", "The kitchen hole is 125 mm. Most fans in the shop are 150 mm, so it needs a reducer.\n"),
  n("jn-paint", "2026-01-16", undefined, "Paint for the cupboards", "Kitchen cupboards want a primer first. Two coats, a day apart, doors off.\n"),
  n("jn-kitchen-plan", "2026-01-04", "home.kitchen", "Kitchen plan", "Sink stays under the window. The fridge moves to the kitchen's short wall.\n"),
  n("jn-kitchen-budget", "2026-01-05", "home.kitchen", "Kitchen budget", "4,000 for all of the kitchen. 600 of it is for things we forget.\n"),
  n("jn-kitchen-sockets", "2026-01-08", "home.kitchen", "Where the sockets go", "Three over the kitchen counter, one inside the tall cupboard.\n"),
  n("jn-starter", "2026-03-01", "food.bread", "Sourdough starter", `Born in January from rye flour and tap water. It lives in the tall jar.

## Feeding

One part starter, two parts flour, two parts water. Feed it at night and it is ready by breakfast. In the fridge it needs a feed once a week.

## Signs that it is well

It doubles in six hours. It smells of apples. A spoon of it floats in water.

## Signs that it is not

A grey liquid on top means it is hungry. Pour it off and feed it twice. Pink streaks mean it has gone bad, so throw it out and start from the dried flakes.

## Flour

Rye wakes it up. White flour keeps it mild. Whole wheat sits between them and goes sour sooner in summer.

## Drying some for later

Spread it thin on baking paper and leave it for two days. Break it into flakes and keep them in the blue tin. A spoon of flakes in warm water comes back in three days.

## What I tried

- Pineapple juice at the start: no better than water.
- A warm oven with the light on: too warm, it went sharp.
- The top of the fridge: just right in winter.
- Feeding it twice a day: strong, and too much flour.

## Leftovers

Crackers with seeds, pancakes on Sunday, or a spoon in the compost.
`),
  n("jn-weekend-bake", "2026-03-20", "food.bread", "Weekend bake", "Friday night: wake up the [[Sourdough starter|jn-starter]]. Saturday noon: shape. Saturday evening: bake.\n"),
  n("jn-fridge", "2026-04-04", "home.lists", "Fridge jobs", "Wipe the shelves on the first of the month.\n\nFeed what is in the jar, see [[Sourdough starter|jn-starter]].\n"),
  n("jn-housesitter", "2026-07-08", "home.lists", "For the house sitter", "Plants on Tuesday. Bins on Thursday.\n\nThe jar in the fridge is alive: [[Sourdough starter|jn-starter]].\n"),
  n("jn-pizza", "2026-04-18", "food.dinners", "Pizza night", "The dough with sourdough starter took too long. Yeast is fine for a weekday.\n"),
  n("jn-bakery", "2026-05-02", "food.bread", "Bakery visit", "They keep a sourdough starter from 1987 and feed it three times a day.\n"),
  n("jn-camping", "2026-02-20", "trips.lake", "Camping list", CAMP.now),
];

const filler: [string, string, string][] = [
  ["trips.lake", "Lake route", "Leave by seven. The coast road is slower and has better coffee."],
  ["trips.lisbon", "Lisbon in spring", "Tram 28 early, before the queues. The tiled church is free on Mondays."],
  ["trips.lisbon", "Lisbon food", "Custard tarts by the river. Grilled sardines only in June."],
  ["trips.ideas", "Night trains", "Vienna to Rome, or Stockholm to Narvik. Book the lower bunk."],
  ["work.harbor", "Harbor kickoff", "Three teams, one shared calendar. Lena owns the schedule."],
  ["work.harbor", "Harbor risks", "The crane permit is late. The tide table is from the wrong year."],
  ["work.harbor", "Harbor questions for Lena", "Who signs off the noise limits? Is the east gate open at night?"],
  ["work.meetings", "Monday stand-up", "Keep it to ten minutes. Blockers first."],
  ["work.meetings", "Retro in May", "Fewer handoffs. Write the decision down on the day."],
  ["work.writing", "How to write a short update", "Say what changed, then why, then what is next."],
  ["reading.books", "The Living Mountain", "Slow and exact. She walks into the hills, not up them."],
  ["reading.books", "Books to give away", "The two thrillers, the old atlas and the spare dictionary."],
  ["reading.articles", "Why bridges hum", "Wind over the rails. The fix was a strip of rubber."],
  ["garden.beds", "Tomatoes", "Pinch the side shoots. Water at the root in the evening."],
  ["garden.beds", "Beans", "Two sowings, four weeks apart. The poles went in too late."],
  ["garden.tools", "Sharpening the shears", "Flat stone, one direction, a drop of oil."],
  ["music.piano", "Practice plan", "Scales for five minutes, then the slow piece, hands apart."],
  ["music.piano", "Pieces I can play", "The short waltz, the lullaby and half of the march."],
  ["home.lists", "Gifts for the winter", "Tomas wants wool socks. Ines wants a good lamp."],
  ["home.repairs", "Bike", "New chain at 3,000 km. The back brake pads are thin."],
  ["home.repairs", "Washing machine", "Clean the filter twice a year. Put a towel down first."],
  ["health.running", "Running log", "Five easy, one fast. The left shoe rubs."],
  ["health.running", "Race day", "Eat two hours before. Start slower than feels right."],
  ["food.dinners", "Lentil soup", "Onion, carrot, cumin. Lemon at the end."],
  ["food.dinners", "Dinner for eight", "One big tray, one salad, bread from the corner shop."],
  ["ideas", "A map of quiet places", "Benches with shade and no road noise. Ask people for one each."],
  ["ideas", "Clock with one hand", "Shows the part of the day, not the minute."],
];
filler.forEach(([path, title, md], i) => notes.push(n(`jn-f${i}`, `2026-${String(3 + (i % 6)).padStart(2, "0")}-${String(2 + ((i * 7) % 26)).padStart(2, "0")}`, path, title, `${md}\n`)));

const columns = (md: string) => contentColumns(fromNoteMarkdown(md));
const docs = new Map(notes.map((x) => [x.id, fromNoteMarkdown(x.md)]));
// No case may start with its note in view, so the notes that the jobs need are the oldest.
// Rows first, then the index: a link is kept only when its target exists.
for (const x of notes) await prisma.doc.create({ data: { id: x.id, title: x.title, path: x.path ?? null, contentVersion: 1, ...contentColumns(docs.get(x.id)!) } });
for (const x of notes) await prisma.$transaction((tx) => rebuildNoteIndex(tx, x.id, docs.get(x.id)!));

for (const [id, md, date] of [["jn-rev-1", CAMP.first, "2025-10-05"], ["jn-rev-2", CAMP.lenders, "2025-12-02"], ["jn-rev-3", CAMP.third, "2026-02-01"]] as const) {
  const { content, markdown, html } = columns(md);
  await prisma.docRevision.create({ data: { id, docId: "jn-camping", title: "Camping list", path: "trips.lake", markdown, html, content, actorType: "chatgpt", reason: "chatgpt.update", createdAt: new Date(`${date}T10:00:00Z`) } });
}

const list = await prisma.taskList.create({ data: { name: "Inbox" } });
const tasks = ["Book the dentist", "Return the ladder to Oskar", "Send Lena the tide table", "Order a new chain for the bike", "Pick the tiles", "Ask about the crane permit", "Wash the curtains", "Back up the photos", "Find a home for the old atlas", "Sharpen the shears", "Call the insurance about the roof", "Buy wool socks for Tomas"];
for (const [i, title] of tasks.entries()) await prisma.taskItem.create({ data: { listId: list.id, title, sortOrder: i, createdVia: "ui", createdAt: new Date(Date.UTC(2026, 6, 1 + i)) } });

// Prisma sets updatedAt itself, so the fixed dates go in last.
for (const x of notes) await prisma.$executeRaw`UPDATE "Doc" SET "createdAt" = ${x.date}::timestamp, "updatedAt" = ${x.date}::timestamp WHERE id = ${x.id}`;
console.log(`seeded ${notes.length} notes, ${tasks.length} tasks`);
await prisma.$disconnect();
process.exit(0);
