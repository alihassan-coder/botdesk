/*
 * Where local agents work: one folder (by default BotDesk in the home folder) with a subfolder per
 * bot. Kept in local-agents.json in the app's user-data folder.
 */
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { mkdir } from "node:fs/promises";
import { dirname, isAbsolute, join } from "node:path";
import { botFolder } from "./checks";

export class FolderSettings {
  private current: string;

  constructor(
    private readonly file: string,
    home: string,
  ) {
    this.current = readFolder(file) ?? join(home, "BotDesk");
  }

  get folder(): string {
    return this.current;
  }

  /** Only absolute paths; anything else is ignored. */
  setFolder(folder: string): void {
    if (!isAbsolute(folder)) return;
    this.current = folder;
    try {
      mkdirSync(dirname(this.file), { recursive: true });
      const temp = `${this.file}.tmp`;
      writeFileSync(temp, JSON.stringify({ folder }, null, 2), "utf8");
      renameSync(temp, this.file);
    } catch (error) {
      console.error("[botdesk] Couldn't save the local agents folder:", error);
    }
  }

  /** `<folder>/<bot handle>`, created if missing. */
  async botFolder(handle: string): Promise<string> {
    const folder = botFolder(this.current, handle);
    await mkdir(folder, { recursive: true });
    return folder;
  }
}

function readFolder(file: string): string | null {
  try {
    const { folder } = JSON.parse(readFileSync(file, "utf8")) as { folder?: unknown };
    return typeof folder === "string" && isAbsolute(folder) ? folder : null;
  } catch {
    return null;
  }
}
