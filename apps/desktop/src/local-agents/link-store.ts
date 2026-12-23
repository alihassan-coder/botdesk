/*
 * The link to this computer's desktop on the server, kept with the operating system's secure
 * storage (Electron safeStorage, injected as a SecretBox). Without secure storage the link stays
 * in memory only, and the app says so (`secureStorage: false`): it lasts until the app closes.
 */
import { mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import type { Link } from "./types";

/** Electron's safeStorage (its asynchronous calls), narrowed to what the store needs. */
export interface SecretBox {
  /** True only for real OS-backed encryption (not Linux's "basic_text" fallback). */
  isAvailable(): Promise<boolean>;
  encrypt(text: string): Promise<Buffer>;
  /** `reEncrypt`: the key changed since this was sealed; seal it again. */
  decrypt(data: Buffer): Promise<{ text: string; reEncrypt: boolean }>;
}

/** Where a link is kept: LinkStore in the app; the command has its own (command/link-file.ts), which the app never loads. */
export interface LinkKeeper {
  /** Whether a saved link outlives the program. */
  readonly secure: boolean;
  load(): Promise<Link | null>;
  save(link: Link): Promise<{ persisted: boolean }>;
  clear(): void;
}

const FORMAT = 1;

export class LinkStore implements LinkKeeper {
  private memory: Link | null = null;
  private available = false;

  constructor(
    private readonly file: string,
    private readonly box: SecretBox,
  ) {}

  /** Whether a saved link outlives the app (known once the store has been read or written). */
  get secure(): boolean {
    return this.available;
  }

  async load(): Promise<Link | null> {
    this.available = await this.box.isAvailable().catch(() => false);
    if (this.memory) return this.memory;
    if (!this.available) return null;
    try {
      const saved = JSON.parse(readFileSync(this.file, "utf8")) as { format?: unknown; data?: unknown };
      if (saved.format !== FORMAT || typeof saved.data !== "string") return null;
      const opened = await this.box.decrypt(Buffer.from(saved.data, "base64"));
      const link = parseLink(JSON.parse(opened.text));
      if (!link) return null;
      this.memory = link;
      if (opened.reEncrypt) await this.save(link);
      return link;
    } catch {
      return null; // none yet, or unreadable (another user's keys, a damaged file): linking again fixes it
    }
  }

  /** Keeps the link; `persisted` says whether it was written to disk, encrypted. */
  async save(link: Link): Promise<{ persisted: boolean }> {
    this.memory = link;
    this.available = await this.box.isAvailable().catch(() => false);
    if (!this.available) return { persisted: false };
    try {
      const sealed = await this.box.encrypt(JSON.stringify(link));
      mkdirSync(dirname(this.file), { recursive: true });
      const temp = `${this.file}.tmp`;
      writeFileSync(temp, JSON.stringify({ format: FORMAT, data: sealed.toString("base64") }), { encoding: "utf8", mode: 0o600 });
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

export function parseLink(value: unknown): Link | null {
  if (typeof value !== "object" || value === null) return null;
  const { desktopId, token, apiOrigin } = value as Record<string, unknown>;
  if (typeof desktopId !== "string" || typeof token !== "string" || typeof apiOrigin !== "string") return null;
  return { desktopId, token, apiOrigin };
}
