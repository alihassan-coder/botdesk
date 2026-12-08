/*
 * The bodies: one flat shape each, drawn in a 100 × 100 box.
 * `face` is where the invisible ball sits behind the eyes: [x, y, radius].
 * `light` is where the online light sits, the same light as on the logo's o.
 */

const TAU = Math.PI * 2;
const DEG = Math.PI / 180;

type Point = readonly [number, number];

const round2 = (n: number) => Math.round(n * 100) / 100;
export const pt = (p: Point) => `${round2(p[0])} ${round2(p[1])}`;
const mix = (a: number, b: number, k: number) => a + (b - a) * k;

/** A smooth closed curve through the points (Catmull-Rom turned into cubic curves). */
function smoothClosed(pts: Point[]): string {
  const n = pts.length;
  let d = `M${pt(pts[0])}`;
  for (let i = 0; i < n; i++) {
    const a = pts[(i - 1 + n) % n], b = pts[i], c = pts[(i + 1) % n], e = pts[(i + 2) % n];
    d += `C${pt([b[0] + (c[0] - a[0]) / 6, b[1] + (c[1] - a[1]) / 6])} ${pt([c[0] - (e[0] - b[0]) / 6, c[1] - (e[1] - b[1]) / 6])} ${pt(c)}`;
  }
  return `${d}Z`;
}

interface PolarOptions { cx?: number; cy?: number; s?: number; n?: number; sx?: number; sy?: number; rot?: number }

/** A shape from its radius at each angle. */
function polarShape(r: (t: number) => number, { cx = 50, cy = 50, s = 44, n = 120, sx = 1, sy = 1, rot = 0 }: PolarOptions = {}): string {
  const pts: Point[] = [];
  for (let i = 0; i < n; i++) {
    const t = (i / n) * TAU;
    const k = r(t - rot * DEG) * s;
    pts.push([cx + Math.cos(t) * k * sx, cy + Math.sin(t) * k * sy]);
  }
  return smoothClosed(pts);
}

/** A polygon with soft corners. */
function roundPoly(v: Point[], rad: number): string {
  const n = v.length;
  let d = "";
  for (let i = 0; i < n; i++) {
    const a = v[(i - 1 + n) % n], p = v[i], b = v[(i + 1) % n];
    const la = Math.hypot(a[0] - p[0], a[1] - p[1]), lb = Math.hypot(b[0] - p[0], b[1] - p[1]);
    const r = Math.min(rad, la / 2, lb / 2);
    const s: Point = [p[0] + ((a[0] - p[0]) / la) * r, p[1] + ((a[1] - p[1]) / la) * r];
    const e: Point = [p[0] + ((b[0] - p[0]) / lb) * r, p[1] + ((b[1] - p[1]) / lb) * r];
    d += `${i ? "L" : "M"}${pt(s)}C${pt([mix(s[0], p[0], 0.6), mix(s[1], p[1], 0.6)])} ${pt([mix(e[0], p[0], 0.6), mix(e[1], p[1], 0.6)])} ${pt(e)}`;
  }
  return `${d}Z`;
}

const regular = (n: number, r: number, cx: number, cy: number, start: number): Point[] =>
  Array.from({ length: n }, (_, i) => {
    const a = (start + (i * 360) / n) * DEG;
    return [cx + Math.cos(a) * r, cy + Math.sin(a) * r] as const;
  });

const superellipse = (p: number) => (t: number) => Math.pow(Math.pow(Math.abs(Math.cos(t)), p) + Math.pow(Math.abs(Math.sin(t)), p), -1 / p);

const roundRect = (x: number, y: number, w: number, h: number, r: number) =>
  `M${x + r} ${y}H${x + w - r}A${r} ${r} 0 0 1 ${x + w} ${y + r}V${y + h - r}A${r} ${r} 0 0 1 ${x + w - r} ${y + h}H${x + r}A${r} ${r} 0 0 1 ${x} ${y + h - r}V${y + r}A${r} ${r} 0 0 1 ${x + r} ${y}Z`;

function dropPath(): string {
  const pts: Point[] = [];
  for (let i = 0; i < 120; i++) {
    const t = (i / 120) * TAU;
    pts.push([50 + 54 * Math.sin(t) * Math.sin(t / 2), 51 - 44 * Math.cos(t)]);
  }
  return smoothClosed(pts);
}

const starRadius = (t: number) => 0.7 + 0.3 * Math.pow((1 + Math.cos(5 * (t + Math.PI / 2))) / 2, 1.4);

export interface Shape {
  /** The name people see, for example in a shape picker. */
  label: string;
  d: string;
  face: readonly [x: number, y: number, radius: number];
  light: readonly [x: number, y: number];
}

export const SHAPES = {
  squircle: { label: "Squircle", d: polarShape(superellipse(4.2), { s: 42, cy: 52 }), face: [50, 54, 30], light: [82, 21] },
  cookie: { label: "Cookie", d: polarShape((t) => 1 + 0.05 * Math.cos(9 * t), { s: 43, cy: 51, rot: -90 }), face: [50, 53, 30], light: [80, 21] },
  drop: { label: "Drop", d: dropPath(), face: [50, 63, 25], light: [74, 34] },
  arch: { label: "Arch", d: "M11 53A39 39 0 0 1 89 53V83C89 90 85 94 78 94H22C15 94 11 90 11 83Z", face: [50, 57, 29], light: [79, 25] },
  gem: { label: "Gem", d: roundPoly(regular(6, 47, 50, 52, 0), 13), face: [50, 53, 29], light: [75, 18] },
  clover: { label: "Clover", d: polarShape((t) => 0.87 + 0.13 * Math.cos(4 * t), { s: 49, cy: 51, rot: 45 }), face: [50, 52, 27], light: [80, 21] },
  star: { label: "Star", d: polarShape(starRadius, { s: 49, cy: 55, n: 160 }), face: [50, 58, 23], light: [85, 40] },
  capsule: { label: "Capsule", d: roundRect(24, 5, 52, 90, 26), face: [50, 40, 22], light: [70, 15] },
  pebble: {
    label: "Pebble",
    d: polarShape((t) => 1 + 0.06 * Math.sin(2 * t + 0.5) + 0.045 * Math.cos(3 * t + 0.3), { s: 43, sx: 1.05, sy: 0.95, cy: 53 }),
    face: [50, 55, 29],
    light: [80, 26],
  },
  peak: { label: "Peak", d: roundPoly([[50, 8], [95, 90], [5, 90]], 20), face: [50, 64, 21], light: [68, 39] },
} as const satisfies Record<string, Shape>;

export type ShapeName = keyof typeof SHAPES;
export const SHAPE_NAMES = Object.keys(SHAPES) as ShapeName[];

/** A small, stable hash, so the same name always gets the same shape. */
function hash(text: string): number {
  let h = 0x811c9dc5;
  for (const ch of text.trim().toLowerCase()) {
    h ^= ch.codePointAt(0)!;
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

/** The shape a bot gets from its name until someone picks one. */
export function shapeForName(name: string): ShapeName {
  return SHAPE_NAMES[hash(name) % SHAPE_NAMES.length];
}

/** BotDesk's character colours. Ultramarine and Lilac come from the logo. */
export const PALETTE = {
  ultramarine: { label: "Ultramarine", hex: "#3B30FF" },
  lilac: { label: "Lilac", hex: "#8F88FF" },
  sky: { label: "Sky", hex: "#2E9BFF" },
  mint: { label: "Mint", hex: "#1FCB8B" },
  lime: { label: "Lime", hex: "#B4E33D" },
  sun: { label: "Sun", hex: "#FFC233" },
  tangerine: { label: "Tangerine", hex: "#FF7A2F" },
  pink: { label: "Pink", hex: "#FF5FA8" },
  slate: { label: "Slate", hex: "#7C7A99" },
  snow: { label: "Snow", hex: "#E6E4FF" },
} as const;

export type PaletteName = keyof typeof PALETTE;
