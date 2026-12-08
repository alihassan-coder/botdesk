import { describe, expect, it } from "vitest";
import { drawFace, eyeFrames, MOODS, poseFor } from "./face";
import { SHAPE_NAMES, SHAPES, shapeForName } from "./shapes";

/** Top and bottom of a path's points (good enough for curves this small). */
function heightOf(d: string) {
  const ys = [...d.matchAll(/(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)/g)].map((m) => Number(m[2]));
  return Math.max(...ys) - Math.min(...ys);
}

describe("bot characters", () => {
  it("gives the same name the same shape, and different names a spread of shapes", () => {
    expect(shapeForName("Scout")).toBe(shapeForName("  scout "));
    const names = ["Manager", "Scout", "Writer", "Coder", "Designer", "Inbox Manager", "Researcher", "Sales Outbound", "Bug Fixer", "Expense Manager", "Chief", "Ada", "Rex", "Nova", "Pip"];
    expect(new Set(names.map(shapeForName)).size).toBeGreaterThanOrEqual(6);
  });

  it("turns its head like a ball: both eyes move that way and the far eye gets narrower", () => {
    const shape = SHAPES.squircle;
    const [left0, right0] = eyeFrames(shape, poseFor("ready"));
    const [left, right] = eyeFrames(shape, poseFor("ready", { yaw: 30, pitch: 0 }));
    expect(left.x).toBeGreaterThan(left0.x);
    expect(right.x).toBeGreaterThan(right0.x);
    expect(right0.width).toBeCloseTo(left0.width, 5);
    expect(right.width).toBeLessThan(left.width * 0.85);
  });

  it("closes its eyes when it blinks", () => {
    const shape = SHAPES.cookie;
    const open = drawFace(shape, poseFor("ready"));
    const shut = drawFace(shape, poseFor("ready"), { lids: [0, 0] });
    expect(heightOf(shut.eyes[0])).toBeLessThan(heightOf(open.eyes[0]) * 0.15);
  });

  it("draws every shape in every mood without broken numbers", () => {
    for (const name of SHAPE_NAMES) {
      for (const mood of MOODS) {
        for (const small of [false, true]) {
          const { eyes, body } = drawFace(SHAPES[name], poseFor(mood, { yaw: 20, pitch: -10 }), { small });
          for (const d of [...eyes, body, SHAPES[name].d]) expect(d).not.toMatch(/NaN|Infinity/);
        }
      }
    }
  });
});
