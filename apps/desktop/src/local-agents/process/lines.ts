import type { Readable } from "node:stream";

/** Lines longer than this are dropped rather than held in memory. */
const MAX_LINE = 16 * 1024 * 1024;

/** Calls `onLine` with each non-empty line of `stream` (UTF-8, "\n" or "\r\n"), including a last one with no newline. */
export function readLines(stream: Readable, onLine: (line: string) => void): void {
  let buffer = "";
  stream.setEncoding("utf8");
  stream.on("data", (chunk: string) => {
    buffer += chunk;
    let index: number;
    while ((index = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, index).trim();
      buffer = buffer.slice(index + 1);
      if (line) onLine(line);
    }
    if (buffer.length > MAX_LINE) buffer = "";
  });
  stream.on("end", () => {
    const line = buffer.trim();
    buffer = "";
    if (line) onLine(line);
  });
}
