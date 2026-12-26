/*
 * Draws on a picture of the bots' browser (ADR 0064): a line around what was pressed, and covers over what the person
 * typed. On the picture and not on the page, so the page can neither see nor undo it. Pure: PNG as Chrome makes it, with
 * eight bits a channel and no interlacing.
 */
import { crc32, deflateSync, inflateSync } from "node:zlib";

/** A place on the page, in the page's own measure. */
export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

interface Pixels {
  width: number;
  height: number;
  /** Bytes for each pixel: 3 or 4. */
  each: number;
  data: Buffer;
}

const SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const COVER = [0x3a, 0x3a, 0x46];
const LINE = [0xff, 0x3b, 0x30];
const THICK = 3;

/** `across`: how wide the page is in its own measure, for a picture that has more or fewer pixels. Null when it can't be drawn on. */
export function drawn(png: Buffer, across: number, { outline, covers }: { outline: Box | null; covers: Box[] }): Buffer | null {
  const picture = pixelsOf(png);
  if (!picture) return null;
  const scale = picture.width / across;
  const at = ({ x, y, width, height }: Box, more = 0): [number, number, number, number] => [x * scale - more, y * scale - more, (x + width) * scale + more, (y + height) * scale + more];
  for (const cover of covers) fill(picture, at(cover), COVER);
  if (outline) {
    const [left, top, right, bottom] = at(outline, THICK + 1);
    for (const side of [[left, top, right, top + THICK], [left, bottom - THICK, right, bottom], [left, top, left + THICK, bottom], [right - THICK, top, right, bottom]] as const) fill(picture, side, LINE);
  }
  return pngOf(picture);
}

function fill({ width, height, each, data }: Pixels, [left, top, right, bottom]: readonly [number, number, number, number], colour: number[]): void {
  const [x0, x1] = [Math.max(0, Math.floor(left)), Math.min(width, Math.ceil(right))];
  for (let y = Math.max(0, Math.floor(top)); y < Math.min(height, Math.ceil(bottom)); y++)
    for (let x = x0; x < x1; x++) for (let part = 0; part < each; part++) data[(y * width + x) * each + part] = part === 3 ? 0xff : colour[part];
}

function pixelsOf(png: Buffer): Pixels | null {
  if (!png.subarray(0, 8).equals(SIGNATURE)) return null;
  const packed: Buffer[] = [];
  let [width, height, each] = [0, 0, 0];
  for (let at = 8; at + 8 <= png.length; ) {
    const size = png.readUInt32BE(at);
    const kind = png.toString("latin1", at + 4, at + 8);
    const data = png.subarray(at + 8, at + 8 + size);
    if (kind === "IHDR") {
      [width, height] = [data.readUInt32BE(0), data.readUInt32BE(4)];
      each = data[8] === 8 && data[12] === 0 ? ({ 2: 3, 6: 4 }[data[9]] ?? 0) : 0;
    }
    if (kind === "IDAT") packed.push(data);
    at += size + 12;
  }
  if (!each) return null;
  const rows = inflateSync(Buffer.concat(packed));
  const long = width * each;
  const data = Buffer.alloc(long * height);
  for (let y = 0; y < height; y++) {
    const filter = rows[y * (long + 1)];
    for (let x = 0; x < long; x++) {
      const [left, up, corner] = [x >= each ? data[y * long + x - each] : 0, y > 0 ? data[(y - 1) * long + x] : 0, x >= each && y > 0 ? data[(y - 1) * long + x - each] : 0];
      const guess = filter === 1 ? left : filter === 2 ? up : filter === 3 ? (left + up) >> 1 : filter === 4 ? nearest(left, up, corner) : 0;
      data[y * long + x] = rows[y * (long + 1) + 1 + x] + guess;
    }
  }
  return { width, height, each, data };
}

/** PNG's own guess (Paeth): which of the three the sum of two less the third comes closest to. */
function nearest(left: number, up: number, corner: number): number {
  const guess = left + up - corner;
  const [a, b, c] = [Math.abs(guess - left), Math.abs(guess - up), Math.abs(guess - corner)];
  return a <= b && a <= c ? left : b <= c ? up : corner;
}

function pngOf({ width, height, each, data }: Pixels): Buffer {
  const long = width * each;
  const rows = Buffer.alloc((long + 1) * height);
  for (let y = 0; y < height; y++) {
    // What stands above it, taken away: pages are mostly even, so it packs well.
    rows[y * (long + 1)] = y > 0 ? 2 : 0;
    for (let x = 0; x < long; x++) rows[y * (long + 1) + 1 + x] = data[y * long + x] - (y > 0 ? data[(y - 1) * long + x] : 0);
  }
  const head = Buffer.alloc(13);
  head.writeUInt32BE(width, 0);
  head.writeUInt32BE(height, 4);
  head.set([8, each === 4 ? 6 : 2, 0, 0, 0], 8);
  const part = (kind: string, body: Buffer) => {
    const named = Buffer.concat([Buffer.from(kind, "latin1"), body]);
    const [size, sum] = [Buffer.alloc(4), Buffer.alloc(4)];
    size.writeUInt32BE(body.length);
    sum.writeUInt32BE(crc32(named));
    return Buffer.concat([size, named, sum]);
  };
  return Buffer.concat([SIGNATURE, part("IHDR", head), part("IDAT", deflateSync(rows, { level: 6 })), part("IEND", Buffer.alloc(0))]);
}
