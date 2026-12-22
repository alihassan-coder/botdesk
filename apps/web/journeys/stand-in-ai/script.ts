/* What a journey tells the stand-in AI company to do. Types only: the server runs in plain Node. */

/** The bot's turn: say something, use a tool, or fail the way AI companies fail. */
export type Answer = {
  /** Think this long first, in milliseconds. */
  waitMs?: number;
} & (
  | {
      /** The words, streamed a few at a time. */
      say: string;
      /** Say this first, then hold the line until the journey calls `carryOn()`: time to see half an answer. */
      first?: string;
    }
  | {
      /** The tool's name as the model sees it: `demo__send_email`. */
      use: string;
      with: Record<string, unknown>;
    }
  | { fail: Failure }
);

export type Failure = "wrong-key" | "out-of-credit" | "overloaded";

/** One line of the script. The first cue that fits what the bot was just told gives the answer. */
export type Cue = {
  /** Words in the last thing the bot was told: a person's message, a tool's result, a teammate's answer. */
  hears: string;
  /** Only this bot's turn, by its name. Leave it out for any bot. */
  bot?: string;
  then: Answer;
};

/** An account at the company: one API key. Every journey opens its own, so they never hear each other's lines. */
export type Account = {
  /** Why the company turns this key away now, if it does (keys expire, credit runs out). */
  refused?: Exclude<Failure, "overloaded">;
  script: Cue[];
};
