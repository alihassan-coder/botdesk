/**
 * Helpers for drawing a reply's markdown while it streams in.
 *
 * `splitBlocks` cuts the text into its top-level blocks (paragraphs, headings, lists, code blocks,
 * tables), so a streaming reply only re-renders its last block each frame: the ones above are done
 * and stay as they are. Each block renders the same on its own as inside the whole text, with one
 * known exception: a reference-style link (`[x][1]` with `[1]: url` elsewhere), which replies rarely use.
 *
 * `closeIncomplete` is for that last block only: it closes or hides markdown that is half written,
 * so `**bold`, a link's address or a table's first row never flash as raw characters.
 */

/** A code fence's opening or closing line: three or more backticks or tildes, indented at most 3 spaces. */
const FENCE = /^ {0,3}(`{3,}|~{3,})/;
const LIST_ITEM = /^ {0,3}([-*+]|\d{1,9}[.)])\s/;
const INDENTED = /^(\t| {2,})\S/;

/** Whether we're inside a fenced code block: `open` is its fence, null outside one. */
type Fence = { open: string | null };

/** Moves `fence` past `line`: a fence line opens a code block, and the matching one closes it. */
function passLine(fence: Fence, line: string) {
  const marker = line.match(FENCE)?.[1];
  if (!marker) return;
  if (fence.open === null) fence.open = marker;
  // Closed by the same character, at least as long, with nothing after it.
  else if (marker[0] === fence.open[0] && marker.length >= fence.open.length && line.trim() === marker) fence.open = null;
}

/** The text's top-level blocks, without the blank lines between them. */
export function splitBlocks(text: string): string[] {
  const blocks: string[] = [];
  let current: string[] = [];
  let afterBlank = false;
  const fence: Fence = { open: null };
  for (const line of text.split("\n")) {
    if (fence.open !== null) {
      current.push(line); // inside a code block: blank lines and all
      passLine(fence, line);
      continue;
    }
    if (line.trim() === "") {
      if (current.length > 0) afterBlank = true;
      continue;
    }
    if (afterBlank) {
      // An indented line, or the next item of a list, continues the block above (a loose list).
      const continues = INDENTED.test(line) || (LIST_ITEM.test(current[0]) && LIST_ITEM.test(line));
      if (continues) current.push("");
      else {
        blocks.push(current.join("\n"));
        current = [];
      }
      afterBlank = false;
    }
    current.push(line);
    passLine(fence, line);
  }
  if (current.length > 0) blocks.push(current.join("\n"));
  return blocks;
}

/** Whether the block ends inside a code block that hasn't closed yet. */
function endsInFence(block: string): boolean {
  const fence: Fence = { open: null };
  for (const line of block.split("\n")) passLine(fence, line);
  return fence.open !== null;
}

const TABLE_ROW = /^\s*\|/;
const TABLE_DIVIDER = /^[\s|:]*-{3,}[\s|:-]*$/;
/** A line that is only a marker so far: a heading's #, a list's dash or number, the start of a rule. */
const BARE_MARKER = /(^|\n)[ \t]*(#{1,6}|[-*+]|\d{1,9}[.)]|[-=_*]{2,})[ \t]*$/;

/** How many cells a table row has: `| a | b |` and `a | b` both have two. */
const cellsOf = (row: string) => row.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").length;

/** The last block of a streaming reply, with its half-written markdown closed or held back. */
export function closeIncomplete(block: string): string {
  if (endsInFence(block)) return block; // an unfinished code block already shows as code

  // A table shows once its header row and its whole divider are in (a divider with fewer cells
  // than the header isn't one yet, and the rows would show as raw text with pipes).
  const lines = block.split("\n");
  let firstRow = lines.length;
  while (firstRow > 0 && TABLE_ROW.test(lines[firstRow - 1])) firstRow--;
  const [header, divider] = lines.slice(firstRow);
  if (header !== undefined && !(divider !== undefined && TABLE_DIVIDER.test(divider) && cellsOf(divider) >= cellsOf(header))) {
    block = lines.slice(0, firstRow).join("\n");
  }

  // A link shows as its words until its address is complete.
  let text = block.replace(/\[([^\]\n]*)\]\([^)\s]*$/, "$1").replace(/\[([^\]\n]*)$/, "$1");
  text = text.replace(BARE_MARKER, "");

  // Close what's still open, the most recently opened first. Markers inside code don't count.
  const masked = text.replace(/`[^`\n]*`/g, (span) => " ".repeat(span.length));
  const openCode = masked.lastIndexOf("`");
  const outsideCode = openCode >= 0 ? masked.slice(0, openCode) : masked;
  const open: [number, string][] = [];
  if (openCode >= 0) open.push([openCode, "`"]);
  for (const marker of ["**", "~~"]) {
    if (outsideCode.split(marker).length % 2 === 0) open.push([outsideCode.lastIndexOf(marker), marker]);
  }
  return text + open.sort((a, b) => b[0] - a[0]).map(([, marker]) => marker).join("");
}
