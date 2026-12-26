import { expect, test } from "@playwright/test";
import { deflateSync, inflateSync } from "node:zlib";
import { drawn } from "../../src/local-agents/browser/picture";

/* What's drawn on the picture of a card (ADR 0064). Chrome's own pictures: browser-holds.spec.ts. */

/** A white picture whose rows are packed in each of PNG's five ways in turn. */
function white(width: number, height: number, each: 3 | 4): Buffer {
  const rows = Buffer.alloc((width * each + 1) * height);
  for (let y = 0; y < height; y++) {
    const filter = y % 5;
    rows[y * (width * each + 1)] = filter;
    for (let x = 0; x < width * each; x++) {
      const [left, up] = [x >= each ? 255 : 0, y > 0 ? 255 : 0];
      rows[y * (width * each + 1) + 1 + x] = 255 - [0, left, up, (left + up) >> 1, left || up][filter];
    }
  }
  const part = (kind: string, body: Buffer) => Buffer.concat([Buffer.from([0, 0, body.length >> 8, body.length & 255]), Buffer.from(kind), body, Buffer.alloc(4)]);
  return Buffer.concat([Buffer.from("\x89PNG\r\n\x1a\n", "latin1"), part("IHDR", Buffer.from([0, 0, 0, width, 0, 0, 0, height, 8, each === 4 ? 6 : 2, 0, 0, 0])), part("IDAT", deflateSync(rows)), part("IEND", Buffer.alloc(0))]);
}

/** Its pixels as letters: "." white, "#" covered, "|" the line. */
function look(png: Buffer, width: number, each: 3 | 4): string[] {
  const at = png.indexOf("IDAT");
  const rows = inflateSync(png.subarray(at + 4, at + 4 + png.readUInt32BE(at - 4)));
  const long = width * each;
  const above = Buffer.alloc(long);
  return Array.from({ length: rows.length / (long + 1) }, (_, y) => {
    for (let x = 0; x < long; x++) above[x] = rows[y * (long + 1) + 1 + x] + (rows[y * (long + 1)] === 2 ? above[x] : 0);
    return Array.from({ length: width }, (__, x) => ({ 255: above[x * each + 1] === 255 ? "." : "|", 58: "#" })[above[x * each]] ?? "?").join("");
  });
}

for (const each of [3, 4] as const)
  test(`covers what's covered and draws a line around what was pressed (${each} bytes a pixel)`, () => {
    // The page is 10 across, the picture 20: everything is twice as big in it.
    const seen = look(drawn(white(20, 16, each), 10, { outline: { x: 3, y: 3, width: 3, height: 2 }, covers: [{ x: 7.5, y: 0, width: 100, height: 1 }] })!, 20, each);
    expect(seen.slice(0, 3)).toEqual(["...............#####", "...............#####", "..||||||||||||||...."]);
    expect(seen[7]).toBe("..|||........|||....");
    expect(seen[15]).toBe("....................");
  });

test("what isn't a picture it can draw on isn't used", () => {
  expect(drawn(Buffer.from("no picture"), 10, { outline: null, covers: [] })).toBeNull();
});
