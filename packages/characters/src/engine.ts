import { BODY_KEYS, drawFace, EXPRESSIONS, EYE_KEYS, LIGHTS, poseFor, type Mood, type Pose } from "./face";
import { SHAPES, type ShapeName } from "./shapes";

/*
 * The life of every character on the page: one animation loop for all of them, which runs
 * only while at least one is on screen. They watch the pointer (or whatever they're told to
 * look at), blink, drift and glance around when nothing is happening, and react when you
 * hover them. A change of mood or shape waits for a blink, so it never jumps.
 * With reduced motion, or where the browser can't tell what's on screen, they hold still.
 */

export type Reaction = "hello" | "wink" | "happy" | "nod" | "look" | "shy" | "surprise";
export interface Point { x: number; y: number }
/** Something to look at, in page coordinates (like a pointer event's clientX and clientY). */
export type LookTarget = Point | (() => Point) | null;

export interface Parts {
  svg: SVGSVGElement;
  eyes: [SVGPathElement, SVGPathElement];
  body: SVGGElement;
  shape: SVGPathElement;
  light: SVGCircleElement;
  ring: SVGCircleElement;
  halo: SVGCircleElement;
}

export interface Settings {
  shape: ShapeName;
  mood: Mood;
  /** Follow the pointer with its eyes. */
  track: boolean;
  /** React when hovered. */
  reacts: boolean;
  /** How much it drifts and glances when idle, 0 to 1. Lists use less. */
  life: number;
}

export interface Actor {
  update(settings: Partial<Settings>): void;
  react(kind?: Reaction): void;
  lookAt(target: LookTarget): void;
  /** Hold the head at a fixed turn (degrees), or `null` to let it look around again. */
  turnTo(turn: { yaw: number; pitch: number } | null): void;
  detach(): void;
}

/* ---------- small maths ---------- */
const TAU = Math.PI * 2;
const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v));
const mix = (a: number, b: number, k: number) => a + (b - a) * k;
const smooth = (a: number, b: number, x: number) => { const k = clamp((x - a) / (b - a), 0, 1); return k * k * (3 - 2 * k); };
const plateau = (p: number, i = 0.18, o = 0.78) => smooth(0, i, p) * (1 - smooth(o, 1, p));
const rand = (a: number, b: number) => a + Math.random() * (b - a);
const r2 = (n: number) => String(Math.round(n * 100) / 100);

/** A blink: shut quickly, open a little slower. 1 is open. */
function blinkLid(ms: number) {
  if (ms < 70) return 1 - ms / 70;
  if (ms < 90) return 0;
  if (ms < 200) return smooth(90, 200, ms);
  return 1;
}

/* ---------- hover reactions: picked at random, never the same twice in a row ---------- */
const REACTIONS: Record<Reaction, { dur: number; apply(T: Pose, p: number, lids: [number, number]): void }> = {
  hello: { dur: 950, apply(T, p) { const e = Math.sin(Math.PI * clamp(p * 1.25, 0, 1)); T.h *= 1 + 0.18 * e; T.w *= 1 + 0.1 * e; T.lift -= 3.2 * e; } },
  wink: { dur: 1000, apply(T, p, lids) { const e = plateau(p, 0.12, 0.6); lids[1] = Math.min(lids[1], 1 - 0.94 * e); T.roll += 8 * plateau(p); T.bot = mix(T.bot, -0.25, plateau(p)); } },
  happy: { dur: 1200, apply(T, p) { const e = plateau(p); T.top = 1; T.bot = mix(T.bot, -0.5, e); T.w = mix(T.w, 0.37, e); T.h = mix(T.h, 0.42, e); T.lift -= 3 * e; } },
  nod: { dur: 900, apply(T, p) { T.pitch += -13 * Math.sin(TAU * p) * (1 - p * 0.5); } },
  look: { dur: 1500, apply(T, p) { const l = smooth(0, 0.08, p) * (1 - smooth(0.36, 0.44, p)), r = smooth(0.42, 0.5, p) * (1 - smooth(0.8, 0.9, p)); T.yaw = T.yaw * (1 - Math.max(l, r)) - 30 * l + 30 * r; } },
  shy: { dur: 1400, apply(T, p) { const e = plateau(p); T.yaw = mix(T.yaw, -26, e); T.pitch = mix(T.pitch, -13, e); T.roll -= 9 * e; T.top = 1; T.bot = mix(T.bot, -0.45, e); } },
  surprise: { dur: 850, apply(T, p) { const e = plateau(p, 0.08, 0.6); T.w = mix(T.w, 0.36, e); T.h = mix(T.h, 0.55, e); T.top = mix(T.top, 1, e); T.bot = mix(T.bot, 1, e); T.lift -= 2.5 * Math.sin(Math.PI * p); } },
};
const REACTION_NAMES = Object.keys(REACTIONS) as Reaction[];
let lastReaction: Reaction | "" = "";

/* ---------- shared page state, set up on first use (never on the server) ---------- */
const actors = new Set<ActorImpl>();
const pointer = { x: 0, y: 0, active: false, last: 0 };
let ready = false;
let reduced = false;
let observer: IntersectionObserver | null = null;
let visibleCount = 0;
let raf = 0;
let lastFrame = 0;
let epoch = 0;
let lastEpoch = 0;

function setUp() {
  if (ready || typeof window === "undefined") return;
  ready = true;
  const query = typeof window.matchMedia === "function" ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  reduced = query?.matches ?? false;
  query?.addEventListener?.("change", (e) => {
    reduced = e.matches;
    for (const a of actors) a.still();
    if (reduced && raf) { cancelAnimationFrame(raf); raf = 0; } else wake();
  });
  if (typeof IntersectionObserver === "function" && typeof requestAnimationFrame === "function") {
    observer = new IntersectionObserver((entries) => {
      for (const e of entries) {
        const a = (e.target as SVGSVGElement & { __actor?: ActorImpl }).__actor;
        if (!a || a.visible === e.isIntersecting) continue;
        a.visible = e.isIntersecting;
        visibleCount += a.visible ? 1 : -1;
      }
      epoch++;
      wake();
    }, { rootMargin: "64px" });
  }
  window.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch") return;
    pointer.x = e.clientX; pointer.y = e.clientY; pointer.active = true; pointer.last = performance.now();
  }, { passive: true });
  document.documentElement.addEventListener("pointerleave", () => { pointer.active = false; });
  window.addEventListener("scroll", () => { epoch++; }, { passive: true, capture: true });
  window.addEventListener("resize", () => { epoch++; });
}

const animating = () => observer !== null && !reduced;

function wake() {
  if (raf || !animating() || visibleCount <= 0) return;
  lastFrame = performance.now();
  raf = requestAnimationFrame(frame);
}

function frame(now: number) {
  const dt = Math.min(50, now - lastFrame);
  lastFrame = now;
  if (now - lastEpoch > 600) { epoch++; lastEpoch = now; }
  if (pointer.active && now - pointer.last > 4500) pointer.active = false;
  for (const a of actors) if (a.visible) a.paint(now, dt);
  raf = visibleCount > 0 && animating() ? requestAnimationFrame(frame) : 0;
}

/* ---------- one character ---------- */
class ActorImpl implements Actor {
  visible = false;
  private small = false;
  private P: Pose;
  private T: Pose;
  private lids: [number, number] = [1, 1];
  private blinkAt = -1e9;
  private nextBlink: number;
  private reaction: { kind: Reaction; t0: number; dur: number } | null = null;
  private lastOwnReaction: Reaction | "" = "";
  private pendingMood: Mood | null = null;
  private pendingShape: ShapeName | null = null;
  private glance = { yaw: 0, pitch: 0, until: 0, next: 0 };
  private seed = rand(0, 100);
  private rest = { yaw: rand(-14, 14), pitch: rand(-4, 8) };
  private target: LookTarget = null;
  private turn: { yaw: number; pitch: number } | null = null;
  private tau = 110;
  private rectEpoch = -1;
  private centre: Point = { x: 0, y: 0 };
  private lastPaint = 0;
  private onEnter = () => { if (this.s.reacts && !this.small) this.react(); };

  constructor(private parts: Parts, private s: Settings) {
    setUp();
    const now = performance.now();
    this.nextBlink = now + rand(500, 3500);
    this.glance.next = now + rand(1500, 4000);
    this.P = poseFor(s.mood);
    this.T = { ...this.P };
    (parts.svg as SVGSVGElement & { __actor?: ActorImpl }).__actor = this;
    parts.svg.addEventListener("pointerenter", this.onEnter);
    actors.add(this);
    this.measure();
    if (observer) observer.observe(parts.svg);
    if (!animating()) this.still();
  }

  update(next: Partial<Settings>) {
    const { mood, shape, ...rest } = next;
    Object.assign(this.s, rest);
    const live = animating() && this.visible;
    if (mood && mood !== (this.pendingMood ?? this.s.mood)) {
      if (live) { this.pendingMood = mood; this.blinkAt = performance.now(); } else this.applyMood(mood);
    }
    if (shape && shape !== (this.pendingShape ?? this.s.shape)) {
      if (live) { this.pendingShape = shape; this.blinkAt = performance.now(); } else this.applyShape(shape);
    }
    if (!live) this.still();
  }

  react(kind?: Reaction, force = false) {
    if (!animating()) return;
    const now = performance.now();
    if (!force && this.reaction && now < this.reaction.t0 + this.reaction.dur + 250) return;
    if (!kind) {
      const options = REACTION_NAMES.filter((k) => k !== this.lastOwnReaction && k !== lastReaction);
      kind = options[Math.floor(Math.random() * options.length)];
    }
    this.reaction = { kind, t0: now, dur: REACTIONS[kind].dur };
    this.lastOwnReaction = lastReaction = kind;
  }

  lookAt(target: LookTarget) { this.target = target; }

  turnTo(turn: { yaw: number; pitch: number } | null) { this.turn = turn; if (!animating()) this.still(); }

  detach() {
    actors.delete(this);
    observer?.unobserve(this.parts.svg);
    if (this.visible) { this.visible = false; visibleCount--; }
    this.parts.svg.removeEventListener("pointerenter", this.onEnter);
  }

  private applyMood(mood: Mood) {
    this.s.mood = mood;
    const { color } = LIGHTS[mood];
    this.parts.light.style.fill = color;
    this.parts.ring.style.stroke = color;
    if (mood === "done" && animating()) this.react("happy", true);
  }

  private applyShape(shape: ShapeName) {
    this.s.shape = shape;
    this.parts.shape.setAttribute("d", SHAPES[shape].d);
    this.placeLight();
  }

  private placeLight() {
    const [x, y] = SHAPES[this.s.shape].light;
    const r = this.small ? 11 : 7.5;
    for (const c of [this.parts.light, this.parts.ring, this.parts.halo]) { c.setAttribute("cx", r2(x)); c.setAttribute("cy", r2(y)); }
    this.parts.light.setAttribute("r", r2(r));
    this.parts.halo.setAttribute("r", r2(r * 1.48));
  }

  /** Reads where it is on the page (cached until something scrolls or resizes). */
  private measure() {
    if (this.rectEpoch === epoch) return;
    this.rectEpoch = epoch;
    const r = this.parts.svg.getBoundingClientRect();
    this.centre = { x: r.left + r.width / 2, y: r.top + r.height * 0.52 };
    const small = r.width > 0 && r.width <= 44;
    if (small !== this.small) { this.small = small; this.placeLight(); }
  }

  private lookTarget(): Point | null {
    if (this.target) return typeof this.target === "function" ? this.target() : this.target;
    return this.s.track && pointer.active ? pointer : null;
  }

  /** What the face is heading towards this frame. */
  private aim(now: number) {
    const t = now / 1000, mood = this.s.mood, e = EXPRESSIONS[mood], T = this.T;
    for (const k of EYE_KEYS) T[k] = e[k];
    T.lift = 0; T.sx = 1; T.sy = 1;
    let yaw: number, pitch: number;
    const seen = this.lookTarget();
    if (this.turn) { yaw = this.turn.yaw; pitch = this.turn.pitch; }
    else if (seen) {
      this.measure();
      yaw = 34 * Math.tanh((seen.x - this.centre.x) / 320) + 1.2 * Math.sin(t * 1.9 + this.seed);
      pitch = -22 * Math.tanh((seen.y - this.centre.y) / 280) + Math.sin(t * 2.3 + this.seed);
    } else {
      if (now > this.glance.next) this.glance = { yaw: rand(-24, 24), pitch: rand(-8, 12), until: now + rand(700, 1700), next: now + rand(2600, 6500) };
      const g = now < this.glance.until ? this.glance : { yaw: 0, pitch: 0 };
      yaw = (g.yaw + 6 * Math.sin(t * 0.53 + this.seed) + 2.5 * Math.sin(t * 1.31 + this.seed * 2)) * this.s.life;
      pitch = (g.pitch + 3.5 * Math.sin(t * 0.71 + this.seed * 3)) * this.s.life;
    }
    const gaze = this.turn ? 1 : e.gaze;
    T.yaw = yaw * gaze + e.dYaw;
    T.pitch = pitch * gaze + e.dPitch;
    T.roll = e.dRoll + 1.5 * Math.sin(t * 0.41 + this.seed) * this.s.life;
    this.tau = e.tau;
    if (mood === "thinking") T.yaw += 14 * Math.sign(Math.sin((t * TAU) / 3.4 + this.seed));
    if (mood === "working") { const i = Math.floor(t / 0.42 + this.seed); T.yaw += [-11, -4, 3, 10][i % 4]; T.pitch += i % 8 < 4 ? 0 : 2.5; }
    if (mood === "approval") T.roll += 2.2 * Math.sin((t * TAU) / 2.6);
    if (mood === "sleeping") { const b = Math.sin((t * TAU) / 3.8 + this.seed); T.sy = 1 + 0.02 * b; T.sx = 1 - 0.008 * b; }
    if (mood === "attention") { const ph = (t + this.seed) % 3.4; if (ph < 0.55) T.roll += 6 * Math.sin((ph / 0.55) * TAU * 2) * (1 - ph / 0.55); }
  }

  paint(now: number, frameDt: number) {
    // Small characters (lists) move little, so 30 frames a second is plenty.
    if (this.small && now - this.lastPaint < 32) return;
    const dt = this.lastPaint ? Math.min(50, now - this.lastPaint) : frameDt;
    this.lastPaint = now;
    if (this.pendingMood && Math.min(...this.lids) < 0.3) { this.applyMood(this.pendingMood); this.pendingMood = null; }
    if (this.pendingShape && Math.min(...this.lids) < 0.3) { this.applyShape(this.pendingShape); this.pendingShape = null; }
    this.measure();
    this.aim(now);
    const P = this.P, T = this.T, e = EXPRESSIONS[this.s.mood];
    if (!e.noBlink && now >= this.nextBlink) { this.blinkAt = now; this.nextBlink = now + (Math.random() < 0.16 ? 280 : rand(2300, 5600)); }
    if (!e.noBlink && Math.abs(T.yaw - P.yaw) > 24 && now - this.blinkAt > 900) this.blinkAt = now;
    const lid = blinkLid(now - this.blinkAt);
    this.lids[0] = this.lids[1] = lid;
    if (this.reaction) {
      const p = (now - this.reaction.t0) / this.reaction.dur;
      if (p >= 1) this.reaction = null;
      else REACTIONS[this.reaction.kind].apply(T, p, this.lids);
    }
    // Ease towards the aim: fast at first, then settling, never overshooting.
    const ease = (tau: number) => 1 - Math.exp(-dt / tau);
    const head = ease(this.tau), tilt = ease(170), eyes = ease(110), body = ease(95);
    P.yaw += (T.yaw - P.yaw) * head;
    P.pitch += (T.pitch - P.pitch) * head;
    P.roll += (T.roll - P.roll) * tilt;
    for (const k of EYE_KEYS) P[k] += (T[k] - P[k]) * eyes;
    for (const k of BODY_KEYS) P[k] += (T[k] - P[k]) * body;
    this.draw(now / 1000, false);
  }

  /** The resting face for the current mood: no blinks, no drift, light steady. */
  still() {
    const k = this.s.life < 1 ? 0.25 : 1;
    this.P = poseFor(this.s.mood, this.turn ?? { yaw: this.rest.yaw * k, pitch: this.rest.pitch * k });
    this.T = { ...this.P };
    this.lids = [1, 1];
    this.draw(0, true);
  }

  private draw(t: number, still: boolean) {
    const { eyes, body } = drawFace(SHAPES[this.s.shape], this.P, { lids: this.lids, small: this.small });
    this.parts.eyes[0].setAttribute("d", eyes[0]);
    this.parts.eyes[1].setAttribute("d", eyes[1]);
    this.parts.body.setAttribute("transform", body);
    const { pulse } = LIGHTS[this.s.mood];
    const r = this.small ? 11 : 7.5;
    let glow = 1, ring = 0, ringR = r;
    if (!still) {
      if (pulse === "breath") glow = 0.5 + 0.25 * (1 + Math.sin((t * TAU) / 1.1));
      if (pulse === "slow") glow = 0.72 + 0.28 * Math.sin((t * TAU) / 2.4);
      if (pulse === "ring") { const p = (t % 1.8) / 1.8; ringR = r * (1 + 1.6 * p); ring = 0.85 * Math.pow(1 - p, 1.6); }
    }
    this.parts.light.setAttribute("opacity", r2(glow));
    this.parts.ring.setAttribute("r", r2(ringR));
    this.parts.ring.setAttribute("opacity", r2(ring));
  }
}

/** Brings a drawn character to life. Call `detach` when it leaves the page. */
export function attach(parts: Parts, settings: Settings): Actor {
  return new ActorImpl(parts, { ...settings });
}
