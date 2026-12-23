/*
 * The command's link, in a file only this person can read (ADR 0052): a computer without a screen has
 * no keyring to rely on. Only the command uses this. The desktop app keeps its link with the system's
 * secure storage or in memory (link-store.ts), and never loads this file: a test checks that.
 */
import { chmodSync, mkdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { parseLink, type LinkKeeper } from "../local-agents/link-store";
import type { Link } from "../local-agents/types";

const FORMAT = 1;

export class LinkFile implements LinkKeeper {
  /** A saved link outlives the program. */
  readonly secure = true;

  constructor(private readonly file: string) {}

  async load(): Promise<Link | null> {
    return this.read();
  }

  read(): Link | null {
    try {
      const saved = JSON.parse(readFileSync(this.file, "utf8")) as { format?: unknown };
      if (saved.format !== FORMAT) return null;
      // Opened up since (a copy, a restored backup): only this person again.
      if (process.platform !== "win32" && (statSync(this.file).mode & 0o077) !== 0) chmodSync(this.file, 0o600);
      return parseLink(saved);
    } catch {
      return null; // none yet, or damaged: linking again fixes it
    }
  }

  /** Whether a link could be saved here, before a code is used up for one. */
  prepare(): boolean {
    try {
      const folder = dirname(this.file);
      mkdirSync(folder, { recursive: true, mode: 0o700 });
      chmodSync(folder, 0o700);
      const temp = this.temp();
      writeFileSync(temp, "", { mode: 0o600, flag: "wx" });
      rmSync(temp);
      return true;
    } catch {
      return false;
    }
  }

  async save({ desktopId, token, apiOrigin }: Link): Promise<{ persisted: boolean }> {
    if (!this.prepare()) return { persisted: false };
    try {
      const temp = this.temp();
      // "wx": a new file with these rights, never one that lies there already with others.
      writeFileSync(temp, JSON.stringify({ format: FORMAT, desktopId, token, apiOrigin }), { encoding: "utf8", mode: 0o600, flag: "wx" });
      renameSync(temp, this.file);
      return { persisted: true };
    } catch {
      return { persisted: false };
    }
  }

  clear(): void {
    rmSync(this.file, { force: true });
  }

  private temp(): string {
    const temp = `${this.file}.tmp`;
    rmSync(temp, { force: true });
    return temp;
  }
}
