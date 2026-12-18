/*
 * The link to this computer's desktop on the server, kept with the operating system's secure
 * storage (Electron safeStorage, injected as a SecretBox). Without secure storage the link stays
 * in memory only, and the app says so (`secureStorage: false`): it lasts until the app closes.
 */
import { mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import type { Link } from "./types";

/** Electron's safeStorage, narrowed to what the store needs. */
export interface SecretBox {
  /** True only for real OS-backed encryption (not Linux's "basic_text" fallback). */
  isAvailable(): boolean;
  encrypt(text: string): Buffer;
  decrypt(data: Buffer): string;
}

const FORMAT = 1;

export class LinkStore {
  private memory: Link | null = null;

  constructor(
    private readonly file: string,
    private readonly box: SecretBox,
  ) {}

  /** Whether a saved link outlives the app. */
  get secure(): boolean {
    return this.box.isAvailable();
  }

  load(): Link | null {
    if (this.memory) return this.memory;
    if (!this.box.isAvailable()) return null;
    try {
      const saved = JSON.parse(readFileSync(this.file, "utf8")) as { format?: unknown; data?: unknown };
      if (saved.format !== FORMAT || typeof saved.data !== "string") return null;
      const link = parseLink(JSON.parse(this.box.decrypt(Buffer.from(saved.data, "base64"))));
      this.memory = link;
      return link;
    } catch {
      return null; // none yet, or unreadable (another user's keys, a damaged file): linking again fixes it
    }
  }

  /** Keeps the link; `persisted` says whether it was written to disk, encrypted. */
  save(link: Link): { persisted: boolean } {
    this.memory = link;
    if (!this.box.isAvailable()) return { persisted: false };
    try {
      mkdirSync(dirname(this.file), { recursive: true });
      const temp = `${this.file}.tmp`;
      writeFileSync(temp, JSON.stringify({ format: FORMAT, data: this.box.encrypt(JSON.stringify(link)).toString("base64") }), { encoding: "utf8", mode: 0o600 });
      renameSync(temp, this.file);
      return { persisted: true };
    } catch {
      return { persisted: false };
    }
  }

  clear(): void {
    this.memory = null;
    rmSync(this.file, { force: true });
  }
}

function parseLink(value: unknown): Link | null {
  if (typeof value !== "object" || value === null) return null;
  const { desktopId, token, apiOrigin } = value as Record<string, unknown>;
  if (typeof desktopId !== "string" || typeof token !== "string" || typeof apiOrigin !== "string") return null;
  return { desktopId, token, apiOrigin };
}
