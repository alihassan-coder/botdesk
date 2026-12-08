import { useEffect, useState, type RefObject } from "react";

/*
 * The hand-off lines, measured from where the parts really are, so the scene can lay itself
 * out with plain CSS (a row of three columns when wide, a tree from top to bottom when narrow)
 * and the lines still meet their ends. Coordinates are pixels inside the stage.
 */
/** The teammates' places, whoever is in them for the job; the third one asks for approval. */
export const TEAMMATES = ["first", "second", "third"] as const;
export type Teammate = (typeof TEAMMATES)[number];
export type WireId = "ask" | Teammate | "card";

/** The stage width where the scene turns from a tree into columns. Matches `@min-[760px]/scene`. */
export const WIDE_SCENE = 760;

export interface SceneWires {
  width: number;
  height: number;
  paths: Record<WireId, string>;
}

type Box = { l: number; t: number; r: number; b: number; cx: number; cy: number };

const n = (v: number) => Math.round(v * 10) / 10;
/** Sideways, leaving and arriving level. */
const across = (x1: number, y1: number, x2: number, y2: number) => {
  const mx = n((x1 + x2) / 2);
  return `M${n(x1)} ${n(y1)}C${mx} ${n(y1)} ${mx} ${n(y2)} ${n(x2)} ${n(y2)}`;
};
/** Downwards, leaving and arriving upright. */
const down = (x1: number, y1: number, x2: number, y2: number) => {
  const my = n((y1 + y2) / 2);
  return `M${n(x1)} ${n(y1)}C${n(x1)} ${my} ${n(x2)} ${my} ${n(x2)} ${n(y2)}`;
};
/** A tree branch: down, a rounded corner, then right. */
const branch = (x1: number, y1: number, x2: number, y2: number) => {
  const r = Math.max(0, Math.min(14, (x2 - x1) / 2, (y2 - y1) / 2));
  return `M${n(x1)} ${n(y1)}V${n(y2 - r)}Q${n(x1)} ${n(y2)} ${n(x1 + r)} ${n(y2)}H${n(x2)}`;
};

/** The CSS `translate` on a part (it moves the box without moving the layout). */
function settleShift(el: Element): [number, number] {
  const value = getComputedStyle(el).translate;
  if (!value || value === "none") return [0, 0];
  const [x, y] = value.split(" ").map((v) => parseFloat(v) || 0);
  return [x ?? 0, y ?? 0];
}

function measure(stage: HTMLElement): SceneWires | null {
  const base = stage.getBoundingClientRect();
  const box = (selector: string): Box | null => {
    const el = stage.querySelector(selector);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    // Where it settles, not where it is now: the approval card waits 8px low until it arrives.
    const [dx, dy] = settleShift(el);
    const l = r.left - base.left - dx;
    const t = r.top - base.top - dy;
    return { l, t, r: l + r.width, b: t + r.height, cx: l + r.width / 2, cy: t + r.height / 2 };
  };
  const msg = box('[data-anchor="msg"]');
  const chief = box('[data-anchor="chief"]');
  const card = box('[data-anchor="card"]');
  const askerRow = box('[data-row="third"]');
  const mates = TEAMMATES.map((id) => box(`[data-anchor="${id}"]`));
  if (!msg || !chief || !card || !askerRow || mates.some((m) => !m)) return null;
  const [first, second, third] = mates as Box[];
  const gap = 6;

  const wide = stage.clientWidth >= WIDE_SCENE;
  const toMate = (m: Box) =>
    wide ? across(chief.r + gap, chief.cy, m.l - gap, m.cy) : branch(chief.cx, chief.b + gap, m.l - gap, m.cy);
  return {
    width: n(base.width),
    height: n(base.height),
    paths: {
      // Narrow, your message sits to the right of Chief: the line leaves from its left side.
      ask: wide ? down(msg.cx, msg.b + gap, chief.cx, chief.t - gap) : down(msg.l + 20, msg.b + gap, chief.cx, chief.t - gap),
      first: toMate(first),
      second: toMate(second),
      third: toMate(third),
      card: wide
        ? across(askerRow.r + gap, third.cy, card.l - gap, card.cy)
        : `M${n(third.cx)} ${n(third.b + gap)}V${n(card.t - gap)}`,
    },
  };
}

/** `layout` names what is on stage (the job): when it changes, the new parts are measured and watched. */
export function useSceneWires(stage: RefObject<HTMLElement | null>, layout?: string): SceneWires | null {
  const [wires, setWires] = useState<SceneWires | null>(null);

  useEffect(() => {
    const el = stage.current;
    if (!el || typeof requestAnimationFrame !== "function") return;
    let frame = 0;
    let live = true;
    const update = () => {
      if (!live) return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setWires(measure(el)));
    };
    update();
    // Any part changing size moves the others; fonts arriving late do too.
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(update) : null;
    observer?.observe(el);
    el.querySelectorAll("[data-anchor], [data-row]").forEach((part) => observer?.observe(part));
    document.fonts?.ready.then(update).catch(() => {});
    return () => {
      live = false;
      cancelAnimationFrame(frame);
      observer?.disconnect();
    };
  }, [stage, layout]);

  return wires;
}
