// Score the Journeys graph layout on real maps: drawing size, how much of it the boxes fill, the zoom and label
// size at Fit, mean line length, crossings and lines the router could not route. Each argument is a map as
// GET /api/journeys/map returns it (?path=<repo>&file=<map>&proposal=all), saved to a file.
// Run: cd client && node scripts/journey-layout-score.mts <map.json>...   (SW and SH set the pane size)
import { readFileSync } from "node:fs";
import { layout } from "@draftably/runtime/graph";
import { graphInput, type JourneyMap } from "../src/viz/journeys/model.ts";

type Pt = { x: number; y: number };
const STAGE = { w: Number(process.env.SW ?? 900), h: Number(process.env.SH ?? 700) };
const PAD = 56; // JourneyCanvas's fit padding

function crossings(edges: Pt[][]) {
  const segs = edges.map((pts, i) => pts.slice(1).map((p, j) => ({ a: pts[j], b: p, e: i }))).flat();
  const cross = (s: any, t: any) => {
    const d = (p: Pt, q: Pt, r: Pt) => (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x);
    const d1 = d(s.a, s.b, t.a), d2 = d(s.a, s.b, t.b), d3 = d(t.a, t.b, s.a), d4 = d(t.a, t.b, s.b);
    return d1 * d2 < 0 && d3 * d4 < 0;
  };
  let n = 0;
  for (let i = 0; i < segs.length; i++) for (let j = i + 1; j < segs.length; j++) if (segs[i].e !== segs[j].e && cross(segs[i], segs[j])) n++;
  return n;
}


for (const f of process.argv.slice(2)) {
  const map = JSON.parse(readFileSync(f, "utf8")) as JourneyMap;
  const r = await layout(graphInput(map));
  const b = r.bounds;
  const k = Math.min(1.15, (STAGE.w - PAD * 2) / b.width, (STAGE.h - PAD * 2 - 24) / b.height);
  const boxes = Object.values(r.nodes);
  const fill = boxes.reduce((a, n) => a + n.width * n.height, 0) / (b.width * b.height);
  const edges = Object.values(r.edges);
  const len = edges.reduce((s, e) => s + e.points.slice(1).reduce((a, p, i) => a + Math.hypot(p.x - e.points[i].x, p.y - e.points[i].y), 0), 0);
  console.log(
    `${f}: ${Math.round(b.width)}x${Math.round(b.height)}, boxes fill ${(fill * 100).toFixed(1)}%, fit ${k.toFixed(2)} (12px label at ${(12 * k).toFixed(1)}px), ` +
      `${edges.length} lines, mean ${Math.round(len / Math.max(1, edges.length))}px, ${crossings(edges.map((e) => e.points))} crossings, ${edges.filter((e) => e.blocked).length} blocked`,
  );
}
