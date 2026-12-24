// A window's screenshot and where it differs from the window it came from: the picture keeps its own colors, and a box
// goes around each part that changed. A small change is drawn close up, with a locator. It is only a picture: no
// finding reads it.

const W = 880;
const RATIO = 1.6;
const H = W / RATIO;
/** A channel moves by more than this before a pixel counts: JPEG noise stays under it. */
const NOISE = 28;
const BLOCK = 6;
/** More boxes than this on one picture is noise. */
const MOST = 6;

export interface Lens {
  canvas: HTMLCanvasElement;
  /** The parts that changed, as shares of the picture. */
  changed: Box[];
  /** Set on a close-up: the whole window, and the part shown, as shares of it. */
  whole?: HTMLCanvasElement;
  at?: Box;
  /** The whole window, uncropped, for the before-and-after pair. */
  full: HTMLCanvasElement;
  /** The window it came from, drawn the same way, and the changed parts as shares of the whole window. */
  before?: HTMLCanvasElement;
  boxes: Box[];
  /** Height over width of the screenshot, and of the one before: a picture taller than the frame is cut at the foot. */
  aspect: number;
  beforeAspect?: number;
}

const sheet = (w: number, h: number) => {
  const c = document.createElement("canvas");
  c.width = Math.round(w);
  c.height = Math.round(h);
  const x = c.getContext("2d", { willReadFrequently: true })!;
  x.imageSmoothingQuality = "high";
  return [c, x] as const;
};
const pictures = new Map<string, Promise<HTMLImageElement>>();
const picture = (url: string) => {
  if (!pictures.has(url))
    pictures.set(
      url,
      new Promise((ok, no) => {
        const i = new Image();
        i.onload = () => ok(i);
        i.onerror = () => (pictures.delete(url), no(new Error(url)));
        i.src = url;
      }),
    );
  return pictures.get(url)!;
};
export type Box = { x: number; y: number; w: number; h: number };
const FULL: Box = { x: 0, y: 0, w: 1, h: 1 };
/** A part of a window's picture, drawn to the size of a card. */
const draw = (i: HTMLImageElement, at = FULL) => {
  const [c, x] = sheet(W, H);
  x.fillStyle = "#fff";
  x.fillRect(0, 0, W, H);
  const [w, h] = [W / at.w, (W * i.naturalHeight) / i.naturalWidth / at.w];
  x.drawImage(i, -at.x * w, -at.y * (W / at.w / RATIO), w, h);
  return [c, x, x.getImageData(0, 0, W, H)] as const;
};
/** The middle 94% of a run of counts, so a stray block does not widen a close-up. */
const span = (counts: Uint16Array) => {
  const total = counts.reduce((a, b) => a + b, 0);
  let sum = 0;
  let lo = 0;
  let hi = counts.length - 1;
  counts.forEach((n, i) => {
    if (sum <= total * 0.03) lo = i;
    if (sum < total * 0.97) hi = i;
    sum += n;
  });
  return [lo, hi];
};

/** The changed blocks as a few boxes: blocks a gap apart belong together. None when one box would hold it all. */
function boxes(hit: Uint8Array, bw: number, bh: number) {
  const GAP = 4;
  const seen = new Uint8Array(hit.length);
  let out: { x0: number; y0: number; x1: number; y1: number; n: number }[] = [];
  for (let q = 0; q < hit.length; q++) {
    if (!hit[q] || seen[q]) continue;
    const b = { x0: bw, y0: bh, x1: 0, y1: 0, n: 0 };
    const todo = [q];
    seen[q] = 1;
    while (todo.length) {
      const c = todo.pop()!;
      const [x, y] = [c % bw, (c / bw) | 0];
      b.n++;
      b.x0 = Math.min(b.x0, x);
      b.y0 = Math.min(b.y0, y);
      b.x1 = Math.max(b.x1, x);
      b.y1 = Math.max(b.y1, y);
      for (let v = Math.max(0, y - GAP); v <= Math.min(bh - 1, y + GAP); v++)
        for (let u = Math.max(0, x - GAP); u <= Math.min(bw - 1, x + GAP); u++) {
          const k = v * bw + u;
          if (hit[k] && !seen[k]) (seen[k] = 1), todo.push(k);
        }
    }
    if (b.n > 5) out.push(b);
  }
  // The closest pair becomes one box, until none touch and few are left: each join adds the least that did not change.
  const area = (b: Omit<(typeof out)[number], "n">) => (b.x1 - b.x0 + 1) * (b.y1 - b.y0 + 1);
  for (;;) {
    let best: { a: number; b: number; cost: number; box: (typeof out)[number] } | null = null;
    out.forEach((p, a) =>
      out.slice(a + 1).forEach((q, k) => {
        const box = { x0: Math.min(p.x0, q.x0), y0: Math.min(p.y0, q.y0), x1: Math.max(p.x1, q.x1), y1: Math.max(p.y1, q.y1), n: p.n + q.n };
        const touch = p.x0 <= q.x1 + 2 && q.x0 <= p.x1 + 2 && p.y0 <= q.y1 + 2 && q.y0 <= p.y1 + 2;
        const cost = touch ? -1 : area(box) - area(p) - area(q);
        if (!best || cost < best.cost) best = { a, b: a + 1 + k, cost, box };
      }),
    );
    const b = best as { a: number; b: number; cost: number; box: (typeof out)[number] } | null;
    if (!b || (b.cost >= 0 && out.length <= MOST)) break;
    out = [...out.filter((_, i) => i !== b.a && i !== b.b), b.box];
  }
  if (out.some((b) => area(b) > bw * bh * 0.85)) return [];
  return out.map((b) => ({ x: (b.x0 * BLOCK - 3) / W, y: (b.y0 * BLOCK - 3) / H, w: ((b.x1 - b.x0 + 1) * BLOCK + 6) / W, h: ((b.y1 - b.y0 + 1) * BLOCK + 6) / H }));
}

function compare(img: HTMLImageElement, before: HTMLImageElement): Omit<Lens, "aspect"> {
  const [plain, , { data: A }] = draw(img);
  const [old, , { data: B }] = draw(before);
  const bw = Math.ceil(W / BLOCK);
  const bh = Math.ceil(H / BLOCK);
  const count = new Uint16Array(bw * bh);
  for (let y = 0, i = 0; y < H; y++)
    for (let c = 0; c < W; c++, i += 4)
      if (Math.abs(A[i] - B[i]) > NOISE || Math.abs(A[i + 1] - B[i + 1]) > NOISE || Math.abs(A[i + 2] - B[i + 2]) > NOISE) count[((y / BLOCK) | 0) * bw + ((c / BLOCK) | 0)]++;
  const hit = new Uint8Array(count.length);
  const cols = new Uint16Array(bw);
  const rows = new Uint16Array(bh);
  let n = 0;
  count.forEach((h, q) => {
    if (h < 2) return;
    hit[q] = 1;
    n++;
    cols[q % bw]++;
    rows[(q / bw) | 0]++;
  });
  // Nearly all of the window is new: a box around everything says nothing.
  if (!n || n > bw * bh * 0.5) return { canvas: plain, changed: [], full: plain, before: old, boxes: [] };
  const changed = boxes(hit, bw, bh);
  const pair = { full: plain, before: old, boxes: changed };
  const [x0, x1] = span(cols);
  const [y0, y1] = span(rows);
  const w = Math.max((x1 - x0 + 7) * BLOCK, (y1 - y0 + 7) * BLOCK * RATIO, W * 0.4) / W;
  if (w > 0.66) return { canvas: plain, changed, ...pair };
  const mid = (lo: number, hi: number, size: number) => Math.max(0, Math.min(1 - w, (((lo + hi + 1) / 2) * BLOCK) / size - w / 2));
  const at = { x: mid(x0, x1, W), y: mid(y0, y1, H), w, h: w };
  const [whole, wx] = sheet(128, 80);
  wx.drawImage(plain, 0, 0, 128, 80);
  return { canvas: draw(img, at)[0], changed: changed.map((b) => ({ x: (b.x - at.x) / w, y: (b.y - at.y) / w, w: b.w / w, h: b.h / w })), whole, at, ...pair };
}

/** No comparison: a different size, or no window before. The window before is still drawn when there is one. */
const plainLens = (img: HTMLImageElement, old: HTMLImageElement | null): Omit<Lens, "aspect"> => {
  const canvas = draw(img)[0];
  return { canvas, changed: [], full: canvas, before: old ? draw(old)[0] : undefined, boxes: [] };
};

const lenses = new Map<string, Promise<Lens>>();
let queue: Promise<unknown> = Promise.resolve();
/** One at a time with a break between, so a click never waits for more than one picture. */
export function lens(url: string, before: string | null): Promise<Lens> {
  const key = `${url}\n${before}`;
  if (!lenses.has(key)) {
    const made = Promise.all([picture(url), before ? picture(before).catch(() => null) : null]).then(([img, old]) => {
      const run = queue.then(() => new Promise((r) => setTimeout(r))).then(() => (old && Math.abs(old.naturalHeight / old.naturalWidth - img.naturalHeight / img.naturalWidth) < 0.01 ? compare(img, old) : plainLens(img, old))).then((l) => ({ ...l, aspect: img.naturalHeight / img.naturalWidth, beforeAspect: old ? old.naturalHeight / old.naturalWidth : undefined }));
      queue = run.catch(() => {});
      return run;
    });
    made.catch(() => lenses.delete(key));
    lenses.set(key, made);
    // The pictures of the maps read last, and no more.
    if (lenses.size > 80) lenses.delete(lenses.keys().next().value!);
  }
  return lenses.get(key)!;
}
