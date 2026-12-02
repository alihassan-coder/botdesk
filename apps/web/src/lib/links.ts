/** A piece of text, and where it links to when it's a web address. */
export interface LinkPiece {
  text: string;
  href?: string;
}

// http(s):// or www. at the start of a word, up to a space or a quote. Other schemes
// (javascript:, data:, ftp:) and bare names (example.com) are never links.
const ADDRESS = /(?<![\w@./-])(?:https?:\/\/|www\.)[^\s<>"'`]+/gi;
const ENDS_A_SENTENCE = new Set([".", ",", "!", "?", ";", ":", "'", '"']);
const OPENS: Record<string, string> = { ")": "(", "]": "[", "}": "{" };

/** Splits text into plain pieces and web addresses, in order, so a view can link the addresses. */
export function splitLinks(text: string): LinkPiece[] {
  const pieces: LinkPiece[] = [];
  let last = 0;
  for (const match of text.matchAll(ADDRESS)) {
    const address = trimmed(match[0]);
    const start = match.index;
    if (start > last) pieces.push({ text: text.slice(last, start) });
    pieces.push({ text: address, href: address.toLowerCase().startsWith("www.") ? `https://${address}` : address });
    last = start + address.length;
  }
  if (last < text.length) pieces.push({ text: text.slice(last) });
  return pieces.length > 0 ? pieces : [{ text }];
}

/**
 * The address without what ends the sentence around it: a full stop, or a bracket it didn't open.
 * Brackets are counted once, then kept up to date while trimming, so a long run of them stays quick.
 */
function trimmed(address: string): string {
  const count: Record<string, number> = {};
  for (const char of address) if (char in OPENS || Object.values(OPENS).includes(char)) count[char] = (count[char] ?? 0) + 1;
  let end = address.length;
  while (end > 0) {
    const char = address[end - 1];
    const opener = OPENS[char];
    if (ENDS_A_SENTENCE.has(char)) end -= 1;
    else if (opener && (count[opener] ?? 0) < (count[char] ?? 0)) {
      count[char] -= 1;
      end -= 1;
    } else break;
  }
  return address.slice(0, end);
}
