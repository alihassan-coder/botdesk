import { pt, type Shape } from "./shapes";

/*
 * The face. The eyes are holes in a flat body, but they sit on an invisible ball behind it.
 * Turning the head turns the ball: the eyes slide around it and the eye moving away gets
 * narrower, so a flat shape reads as a head that turns. Nothing here knows about time; the
 * engine feeds it a pose for each frame, and the server draws the still pose the same way.
 */

export type Mood = "ready" | "thinking" | "working" | "approval" | "done" | "sleeping" | "attention";
export const MOODS: readonly Mood[] = ["ready", "thinking", "working", "approval", "done", "sleeping", "attention"];

export interface Expression {
  /** Where the eyes sit on the ball: half the angle between them, and how far above the middle (degrees). */
  spread: number;
  rise: number;
  /** Eye size, as a part of the ball's radius. */
  w: number;
  h: number;
  /** How round the upper and lower edges are. A negative `bot` bends the lower edge up: happy eyes. */
  top: number;
  bot: number;
  /** Inner corners down (+, focused) or up (−, worried), in degrees. */
  tilt: number;
  /** How much it looks towards what it's watching (0 to 1). */
  gaze: number;
  /** Head turn added on top: left/right, up/down, tilt (degrees). */
  dYaw: number;
  dPitch: number;
  dRoll: number;
  /** How fast the head follows, in ms. Short means quick darting eyes. */
  tau: number;
  noBlink?: boolean;
}

export const EXPRESSIONS: Record<Mood, Expression> = {
  ready: { spread: 22, rise: 5, w: 0.3, h: 0.44, top: 1, bot: 1, tilt: 0, gaze: 1, dYaw: 0, dPitch: 0, dRoll: 0, tau: 110 },
  thinking: { spread: 21, rise: 5, w: 0.3, h: 0.36, top: 1, bot: 0.55, tilt: -5, gaze: 0.2, dYaw: 0, dPitch: 16, dRoll: -5, tau: 320 },
  working: { spread: 20, rise: 1, w: 0.34, h: 0.28, top: 0.6, bot: 1, tilt: 2, gaze: 0.1, dYaw: -4, dPitch: -12, dRoll: 0, tau: 48 },
  approval: { spread: 23, rise: 6, w: 0.32, h: 0.5, top: 1, bot: 1, tilt: -6, gaze: 1, dYaw: 0, dPitch: 3, dRoll: 9, tau: 130 },
  done: { spread: 23, rise: 6, w: 0.37, h: 0.42, top: 1, bot: -0.5, tilt: 0, gaze: 0.8, dYaw: 0, dPitch: 5, dRoll: 0, tau: 110 },
  sleeping: { spread: 22, rise: 0, w: 0.34, h: 0.17, top: 0.08, bot: 1, tilt: -3, gaze: 0, dYaw: 0, dPitch: -13, dRoll: 3, tau: 400, noBlink: true },
  attention: { spread: 20, rise: 3, w: 0.28, h: 0.36, top: 1, bot: 1, tilt: -14, gaze: 0.55, dYaw: 0, dPitch: -5, dRoll: 0, tau: 120 },
};

/** The online light for each mood: a CSS colour variable (apps set them per theme) and how it moves. */
export const LIGHTS: Record<Mood, { color: string; pulse?: "breath" | "slow" | "ring" }> = {
  ready: { color: "var(--bot-light-ready, #2fcb7a)" },
  thinking: { color: "var(--bot-light-working, #f5a524)", pulse: "slow" },
  working: { color: "var(--bot-light-working, #f5a524)", pulse: "breath" },
  approval: { color: "var(--bot-light-approval, #7b73ff)", pulse: "ring" },
  done: { color: "var(--bot-light-ready, #2fcb7a)" },
  sleeping: { color: "var(--bot-light-sleeping, #8e8e93)" },
  attention: { color: "var(--bot-light-attention, #ff6467)", pulse: "slow" },
};

/** Everything that decides how the face looks in one frame. */
export interface Pose {
  yaw: number;
  pitch: number;
  roll: number;
  spread: number;
  rise: number;
  w: number;
  h: number;
  top: number;
  bot: number;
  tilt: number;
  /** The body: a small hop (negative is up) and squash. */
  lift: number;
  sx: number;
  sy: number;
}

export const EYE_KEYS = ["spread", "rise", "w", "h", "top", "bot", "tilt"] as const;
export const BODY_KEYS = ["lift", "sx", "sy"] as const;

/** The pose for a mood, looking in a direction (degrees: + is right and up). */
export function poseFor(mood: Mood, look: { yaw: number; pitch: number } = { yaw: 0, pitch: 0 }): Pose {
  const e = EXPRESSIONS[mood];
  return {
    yaw: look.yaw * e.gaze + e.dYaw,
    pitch: look.pitch * e.gaze + e.dPitch,
    roll: e.dRoll,
    spread: e.spread,
    rise: e.rise,
    w: e.w,
    h: e.h,
    top: e.top,
    bot: e.bot,
    tilt: e.tilt,
    lift: 0,
    sx: 1,
    sy: 1,
  };
}

type Vec3 = [number, number, number];
const DEG = Math.PI / 180;
/* x right, y down, z towards you */
const rotY = (v: Vec3, a: number): Vec3 => { const c = Math.cos(a), s = Math.sin(a); return [v[0] * c + v[2] * s, v[1], -v[0] * s + v[2] * c]; };
const rotX = (v: Vec3, a: number): Vec3 => { const c = Math.cos(a), s = Math.sin(a); return [v[0], v[1] * c - v[2] * s, v[1] * s + v[2] * c]; };
const rotZ = (v: Vec3, a: number): Vec3 => { const c = Math.cos(a), s = Math.sin(a); return [v[0] * c - v[1] * s, v[0] * s + v[1] * c, v[2]]; };

/** Eyes are this much bigger than the expression says; small sizes get a little more. */
const EYE_SCALE = 1.45;
const SMALL_EYES = 1.25;

export interface EyeFrame {
  /** Centre of the eye on screen (100 × 100 box). */
  x: number;
  y: number;
  /** Width on screen once turned, before blinking. */
  width: number;
  /** How much the eye faces you: 1 straight on, 0 at the edge of the ball. */
  facing: number;
  /** The eye's own right and down directions on screen. */
  u: Vec3;
  w: Vec3;
}

/** Where each eye sits for a pose: left eye first. */
export function eyeFrames(shape: Shape, pose: Pose, small = false): [EyeFrame, EyeFrame] {
  const [fx, fy, R] = shape.face;
  const spread = (pose.spread + 3) * (small ? 1.05 : 1);
  const turn = (v: Vec3) => rotZ(rotX(rotY(v, pose.yaw * DEG), pose.pitch * DEG), pose.roll * DEG);
  const frame = (side: -1 | 1): EyeFrame => {
    const A = side * spread * DEG, B = pose.rise * DEG;
    const dir = turn([Math.sin(A) * Math.cos(B), -Math.sin(B), Math.cos(A) * Math.cos(B)]);
    const u = turn([Math.cos(A), 0, -Math.sin(A)]);
    const w = turn([Math.sin(A) * Math.sin(B), Math.cos(B), Math.cos(A) * Math.sin(B)]);
    const size = pose.w * EYE_SCALE * (small ? SMALL_EYES : 1) * R;
    return { x: fx + dir[0] * R, y: fy + dir[1] * R, width: Math.hypot(u[0], u[1]) * size, facing: dir[2], u, w };
  };
  return [frame(-1), frame(1)];
}

const K = 0.5523;

/** One eye: four curves in the eye's own plane, laid onto the ball. */
function eyePath(f: EyeFrame, R: number, W: number, H: number, top: number, bot: number, tilt: number): string {
  const hw = W / 2, ht = (H / 2) * top, hb = (H / 2) * bot;
  const local: [number, number][] = [
    [-hw, 0], [-hw, -K * ht], [-K * hw, -ht], [0, -ht], [K * hw, -ht], [hw, -K * ht], [hw, 0],
    [hw, K * hb], [K * hw, hb], [0, hb], [-K * hw, hb], [-hw, K * hb], [-hw, 0],
  ];
  const c = Math.cos(tilt * DEG), s = Math.sin(tilt * DEG);
  const o = local.map(([x, y]): [number, number] => {
    const a = x * c - y * s, b = x * s + y * c;
    return [f.x + (f.u[0] * a + f.w[0] * b) * R, f.y + (f.u[1] * a + f.w[1] * b) * R];
  });
  let d = `M${pt(o[0])}`;
  for (let i = 1; i < 13; i += 3) d += `C${pt(o[i])} ${pt(o[i + 1])} ${pt(o[i + 2])}`;
  return `${d}Z`;
}

export interface FaceDrawing {
  eyes: [string, string];
  /** Transform for the body group: hop, squash and a little lean with the head. */
  body: string;
}

/** Draws a pose. `lids` are 1 for open eyes and 0 for closed, per eye. */
export function drawFace(shape: Shape, pose: Pose, { lids = [1, 1], small = false }: { lids?: readonly [number, number]; small?: boolean } = {}): FaceDrawing {
  const R = shape.face[2];
  const frames = eyeFrames(shape, pose, small);
  const boost = EYE_SCALE * (small ? SMALL_EYES : 1);
  const eyes = frames.map((f, i) => {
    const seen = Math.min(1, Math.max(0, f.facing / 0.25));
    const H = pose.h * boost * (0.07 + 0.93 * lids[i]) * seen, W = pose.w * boost * seen;
    return eyePath(f, R, W, H, pose.top, pose.bot, i === 0 ? pose.tilt : -pose.tilt);
  }) as [string, string];
  const r2 = (n: number) => Math.round(n * 100) / 100;
  const shift = Math.sin(pose.yaw * DEG) * 1.4;
  const body = `translate(${r2(50 + shift)} ${r2(93 + pose.lift)}) rotate(${r2(pose.roll * 0.3)}) scale(${r2(pose.sx)} ${r2(pose.sy)}) translate(-50 -93)`;
  return { eyes, body };
}
