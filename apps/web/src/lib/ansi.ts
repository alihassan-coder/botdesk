/**
 * Terminal output as people expect to see it: the colours programs print (npm's red ✗, git's green
 * lines) instead of their raw escape codes, and a progress bar's last state instead of every step.
 * Only colour codes (SGR) are kept; cursor moves and other control sequences are dropped.
 */

export type AnsiColor = "red" | "green" | "yellow" | "blue" | "magenta" | "cyan" | "white" | "gray";

export interface AnsiSpan {
  text: string;
  color?: AnsiColor;
  bold?: boolean;
  dim?: boolean;
}

const COLORS: AnsiColor[] = ["gray", "red", "green", "yellow", "blue", "magenta", "cyan", "white"];
// Colour codes, then every other escape sequence (CSI with any final letter, OSC up to BEL or ST).
const SEQUENCE = /\u001b\[([0-9;]*)m|\u001b\[[0-9;?]*[ -/]*[@-~]|\u001b\][^\u0007\u001b]*(?:\u0007|\u001b\\)|\u001b[@-Z\\-_]/g;

interface Style {
  color?: AnsiColor;
  bold?: boolean;
  dim?: boolean;
}

function applySgr(style: Style, params: string): Style {
  const codes = params === "" ? [0] : params.split(";").map((p) => Number(p) || 0);
  let next = { ...style };
  for (let i = 0; i < codes.length; i++) {
    const code = codes[i];
    if (code === 0) next = {};
    else if (code === 1) next.bold = true;
    else if (code === 2) next.dim = true;
    else if (code === 22) next = { ...next, bold: false, dim: false };
    else if (code >= 30 && code <= 37) next.color = COLORS[code - 30];
    else if (code >= 90 && code <= 97) next.color = code === 90 ? "gray" : COLORS[code - 90];
    else if (code === 39) next.color = undefined;
    else if (code === 38 || code === 48) i += codes[i + 1] === 5 ? 2 : codes[i + 1] === 2 ? 4 : 0; // 256/true colour: skipped
  }
  return next;
}

/** A line after its carriage returns: what's left on screen once each \r went back to the start. */
function lastFrame(line: string): string {
  const parts = line.split("\r");
  for (let i = parts.length - 1; i >= 0; i--) if (parts[i] !== "") return parts[i];
  return "";
}

/** Output split into lines of styled spans. Colours carry over from one line to the next, as in a terminal. */
export function parseAnsi(output: string): AnsiSpan[][] {
  let style: Style = {};
  return output
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((raw) => {
      const line = lastFrame(raw);
      const spans: AnsiSpan[] = [];
      let at = 0;
      const push = (text: string) => {
        if (!text) return;
        const span: AnsiSpan = { text };
        if (style.color) span.color = style.color;
        if (style.bold) span.bold = true;
        if (style.dim) span.dim = true;
        const last = spans.at(-1);
        if (last && last.color === span.color && last.bold === span.bold && last.dim === span.dim) last.text += text;
        else spans.push(span);
      };
      for (const match of line.matchAll(SEQUENCE)) {
        push(line.slice(at, match.index));
        if (match[1] !== undefined) style = applySgr(style, match[1]);
        at = match.index + match[0].length;
      }
      push(line.slice(at));
      return spans;
    });
}

/** The output with every escape code taken out: for copying. */
export function plainText(output: string): string {
  return parseAnsi(output)
    .map((line) => line.map((span) => span.text).join(""))
    .join("\n");
}
