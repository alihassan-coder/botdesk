/*
 * This computer's token, kept out of what its agents say. They run as the person who linked it, so they can read
 * the file the command keeps it in (link-file.ts), and what they say is shown to everyone in the chat. It
 * catches the token as it is; an agent that sets out to pass it on in another form still could.
 */
const INSTEAD = "bdd_…";

export function withoutToken(text: string, token: string | null): string {
  return token ? text.replaceAll(token, INSTEAD) : text;
}

/** The same for words that arrive in pieces, each sent before the next is there: the token may lie across them. */
export class HeldWords {
  private held = "";

  constructor(private readonly token: string | null) {}

  /** What can be sent now: all but an end that may be the token's beginning. */
  next(piece: string): string {
    const text = withoutToken(this.held + piece, this.token);
    const sure = text.length - this.beginning(text);
    this.held = text.slice(sure);
    return text.slice(0, sure);
  }

  /** What was kept back, when nothing comes after it. */
  rest(): string {
    const { held } = this;
    this.held = "";
    return held;
  }

  private beginning(text: string): number {
    const { token } = this;
    if (!token) return 0;
    for (let length = Math.min(token.length - 1, text.length); length > 0; length--) if (text.endsWith(token.slice(0, length))) return length;
    return 0;
  }
}
