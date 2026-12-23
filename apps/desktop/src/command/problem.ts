/*
 * How the command ends. Everything that goes wrong is a sentence and an exit code: people read the
 * first, scripts and the system's service manager the second.
 */
export const EXIT = {
  ok: 0,
  /** It didn't work; the sentence says why. */
  failed: 1,
  /** The command line isn't one of ours. */
  usage: 2,
  /** `status`: not linked, not running or not connected. `run`: not linked. */
  notWorking: 3,
} as const;

export class Problem extends Error {
  constructor(
    message: string,
    readonly exitCode: number = EXIT.failed,
  ) {
    super(message);
    this.name = "Problem";
  }
}
