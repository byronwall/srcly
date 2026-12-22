import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

/** An invented team. No name, venue or opponent comes from the app's own data. */
const NAMES = ["Wren", "Isla", "Tove", "Greer", "Maren", "Bryn", "Odette", "Linnea", "Sunniva", "Juno", "Pia", "Calla"] as const;
export type Name = (typeof NAMES)[number];
const COLORS = ["#2563EB", "#DC2626", "#16A34A", "#9333EA", "#EA580C", "#0891B2", "#DB2777", "#4F46E5", "#65A30D", "#C026D3", "#0D9488", "#D97706"];
const SEGMENTS = ["q1a", "q1b", "q2a", "q2b", "q3a", "q3b", "q4a", "q4b"];
const FIELD = ["leftDefense", "rightDefense", "leftMidfield", "rightMidfield", "leftForward", "rightForward"];

const uuid = (kind: number, n: number) => `00000000-0000-4000-8${String(kind).padStart(3, "0")}-${String(n).padStart(12, "0")}`;
export const playerId = (n: Name) => uuid(1, NAMES.indexOf(n) + 1);
export const NEXT = uuid(2, 5);
/** A made-up token for a session that exists only in this fixture. */
export const SESSION = "journey-eval-session";

/** Goalkeepers by segment for the finished games. Juno has one segment; everyone else has two or more. */
const both = (...q: Name[]) => q.flatMap((n) => [n, n]);
const FINISHED: { vs: string; keepers: Name[] }[] = [
  { vs: "Copper Hill", keepers: both("Wren", "Isla", "Tove", "Greer") },
  { vs: "Lakeshore Larks", keepers: both("Maren", "Bryn", "Odette", "Linnea") },
  { vs: "Mill Creek", keepers: [...both("Sunniva"), "Pia", "Juno", ...both("Calla", "Wren")] },
  { vs: "Quarry Town", keepers: both("Pia", "Isla", "Maren", "Calla") },
];

export type Assignment = { segmentKey: string; positionKey: string; playerId: string; source: string; locked: boolean };

/** Fill each segment with whoever has played least, so every plan is legal and close to even. */
function rotation(keepers: Name[], shift: number): Assignment[] {
  const order = NAMES.map((_, i) => NAMES[(i + shift) % NAMES.length]);
  const played = new Map(NAMES.map((n) => [n, keepers.filter((k) => k === n).length]));
  return SEGMENTS.flatMap((segmentKey, s) => {
    const field = order.filter((n) => n !== keepers[s]).sort((a, b) => played.get(a)! - played.get(b)!).slice(0, 6);
    field.forEach((n) => played.set(n, played.get(n)! + 1));
    return [keepers[s], ...field].map((n, i) => ({ segmentKey, positionKey: i ? FIELD[i - 1] : "goalkeeper", playerId: playerId(n), source: "generated", locked: false }));
  });
}
export const PLAN = rotation(both("Bryn", "Odette", "Tove", "Linnea"), 3);

/**
 * `unplanned`: the next game is in two days, nobody has answered and there is no plan.
 * `planned`: the same game with everyone in and a published plan.
 * `today`: as planned, and it starts within minutes.
 */
export type Stage = "unplanned" | "planned" | "today";

export function seed(dir: string, stage: Stage) {
  const now = Date.now(), day = 86_400_000;
  const iso = (t: number) => new Date(t).toISOString();
  const at = (days: number) => { const d = new Date(now + days * day); d.setHours(10, 30, 0, 0); return d.getTime(); };
  const stamp = iso(at(-40));
  const games = [...FINISHED.map((g, i) => ({ vs: g.vs, t: at(-7 * (FINISHED.length - i)), status: "completed" })),
    { vs: "Harbor Foxes", t: stage === "today" ? Math.ceil(now / 300_000) * 300_000 : at(2), status: "scheduled" }];
  const next = stage !== "unplanned";
  const schedule = (n: number, assignments: Assignment[], t: string) => ({ id: uuid(3, n), gameId: uuid(2, n), revision: 1, status: "published", assignments, history: [], future: [], generatedAt: t, updatedAt: t, publishedAt: t });
  const store = {
    schemaVersion: 7, teamDisplayName: "Thistle Rovers", seasonName: "Outdoor season",
    players: NAMES.map((displayName, i) => ({ id: playerId(displayName), displayName, jerseyNumber: String(i + 2), color: COLORS[i], active: true, createdAt: stamp, updatedAt: stamp })),
    games: games.map((g, i) => ({ id: uuid(2, i + 1), opponentName: g.vs, venueName: i % 2 ? "Orchard Park" : "Meadow Field 2", startsAt: iso(g.t), arrivalAt: iso(g.t - 2_700_000), status: g.status, createdAt: stamp, updatedAt: stamp })),
    availability: games.flatMap((_, i) => NAMES.map((n) => ({ gameId: uuid(2, i + 1), playerId: playerId(n), status: i < FINISHED.length || next ? "available" : "unknown", updatedAt: stamp }))),
    schedules: [...FINISHED.map((g, i) => schedule(i + 1, rotation(g.keepers, i * 5), iso(games[i].t - day))), ...(next ? [schedule(5, PLAN, iso(now - day))] : [])],
    liveGames: [], playerPreferences: { schemaVersion: 1, entries: [] }, users: [],
    sessions: [{ tokenHash: createHash("sha256").update(SESSION).digest("hex"), coachId: "eval-coach", coachDisplayName: "Coach", isSuperUser: false, credentialVersion: "1", expiresAt: "2099-01-01T00:00:00.000Z" }],
  };
  mkdirSync(join(dir, "soccer"), { recursive: true });
  writeFileSync(join(dir, "soccer/store.json"), JSON.stringify(store, null, 1));
}

export const read = (dir: string) => JSON.parse(readFileSync(join(dir, "soccer/store.json"), "utf8"));
