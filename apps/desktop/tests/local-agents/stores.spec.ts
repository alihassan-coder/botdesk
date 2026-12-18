import { expect, test } from "@playwright/test";
import { existsSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { LinkStore, type SecretBox } from "../../src/local-agents/link-store";
import { FolderSettings } from "../../src/local-agents/settings-store";

/** A stand-in for safeStorage: reversible, and obviously not plain text. */
function fakeBox(available = true): SecretBox {
  return {
    isAvailable: () => available,
    encrypt: (text) => Buffer.from(`sealed:${Buffer.from(text).toString("hex")}`),
    decrypt: (data) => {
      const text = data.toString();
      if (!text.startsWith("sealed:")) throw new Error("not ours");
      return Buffer.from(text.slice(7), "hex").toString();
    },
  };
}

const link = { desktopId: "8f0c1d7a-4b7e-4c55-9d62-0e3c2a1b9f10", token: "bdd_" + "T".repeat(43), apiOrigin: "https://botdesk.example.com" };
let dir: string;
test.beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "botdesk-store-test-"));
});
test.afterEach(() => rmSync(dir, { recursive: true, force: true }));

test.describe("the link store", () => {
  test("keeps the link encrypted on disk, and reads it back in a new store", () => {
    const file = join(dir, "local-agents-link.json");
    expect(new LinkStore(file, fakeBox()).save(link)).toEqual({ persisted: true });
    expect(readFileSync(file, "utf8")).not.toContain(link.token);
    const again = new LinkStore(file, fakeBox());
    expect(again.secure).toBe(true);
    expect(again.load()).toEqual(link);
  });

  test("without secure storage the link lives in memory only", () => {
    const file = join(dir, "local-agents-link.json");
    const store = new LinkStore(file, fakeBox(false));
    expect(store.save(link)).toEqual({ persisted: false });
    expect(store.secure).toBe(false);
    expect(store.load()).toEqual(link);
    expect(existsSync(file)).toBe(false);
    expect(new LinkStore(file, fakeBox(false)).load()).toBeNull();
  });

  test("a damaged or foreign file means no link", () => {
    const file = join(dir, "local-agents-link.json");
    writeFileSync(file, "{not json");
    expect(new LinkStore(file, fakeBox()).load()).toBeNull();
    writeFileSync(file, JSON.stringify({ format: 1, data: Buffer.from("someone else's").toString("base64") }));
    expect(new LinkStore(file, fakeBox()).load()).toBeNull();
  });

  test("clear forgets it, on disk too", () => {
    const file = join(dir, "local-agents-link.json");
    const store = new LinkStore(file, fakeBox());
    store.save(link);
    store.clear();
    expect(store.load()).toBeNull();
    expect(existsSync(file)).toBe(false);
  });
});

test.describe("the folder", () => {
  test("defaults to BotDesk in the home folder; a chosen one is remembered", () => {
    const file = join(dir, "local-agents.json");
    const settings = new FolderSettings(file, join(dir, "home"));
    expect(settings.folder).toBe(join(dir, "home", "BotDesk"));
    settings.setFolder(join(dir, "work"));
    expect(new FolderSettings(file, join(dir, "home")).folder).toBe(join(dir, "work"));
  });

  test("relative paths are ignored", () => {
    const settings = new FolderSettings(join(dir, "local-agents.json"), dir);
    settings.setFolder("relative/path");
    expect(settings.folder).toBe(join(dir, "BotDesk"));
  });

  test("each bot's folder is made on first use", async () => {
    const settings = new FolderSettings(join(dir, "local-agents.json"), dir);
    const folder = await settings.botFolder("coder");
    expect(folder).toBe(join(dir, "BotDesk", "coder"));
    expect(statSync(folder).isDirectory()).toBe(true);
  });
});
