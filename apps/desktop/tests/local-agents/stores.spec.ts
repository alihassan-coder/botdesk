import { expect, test } from "@playwright/test";
import { existsSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { LinkStore, type SecretBox } from "../../src/local-agents/link-store";
import { FolderSettings } from "../../src/local-agents/settings-store";

/** A stand-in for safeStorage: reversible, and obviously not plain text. `rotated`: its key changed since. */
function fakeBox(available = true, rotated = false): SecretBox & { encrypted: number } {
  const box = {
    encrypted: 0,
    isAvailable: async () => available,
    encrypt: async (text: string) => {
      box.encrypted++;
      return Buffer.from(`sealed:${Buffer.from(text).toString("hex")}`);
    },
    decrypt: async (data: Buffer) => {
      const text = data.toString();
      if (!text.startsWith("sealed:")) throw new Error("not ours");
      return { text: Buffer.from(text.slice(7), "hex").toString(), reEncrypt: rotated };
    },
  };
  return box;
}

const link = { desktopId: "8f0c1d7a-4b7e-4c55-9d62-0e3c2a1b9f10", token: "bdd_" + "T".repeat(43), apiOrigin: "https://botdesk.example.com" };
let dir: string;
test.beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "botdesk-store-test-"));
});
test.afterEach(() => rmSync(dir, { recursive: true, force: true }));

test.describe("the link store", () => {
  test("keeps the link encrypted on disk, and reads it back in a new store", async () => {
    const file = join(dir, "local-agents-link.json");
    expect(await new LinkStore(file, fakeBox()).save(link)).toEqual({ persisted: true });
    expect(readFileSync(file, "utf8")).not.toContain(link.token);
    const again = new LinkStore(file, fakeBox());
    expect(await again.load()).toEqual(link);
    expect(again.secure).toBe(true);
  });

  test("a link sealed with an older key is sealed again with the new one", async () => {
    const file = join(dir, "local-agents-link.json");
    await new LinkStore(file, fakeBox()).save(link);
    const box = fakeBox(true, true);
    expect(await new LinkStore(file, box).load()).toEqual(link);
    expect(box.encrypted).toBe(1);
  });

  test("without secure storage the link lives in memory only", async () => {
    const file = join(dir, "local-agents-link.json");
    const store = new LinkStore(file, fakeBox(false));
    expect(await store.save(link)).toEqual({ persisted: false });
    expect(store.secure).toBe(false);
    expect(await store.load()).toEqual(link);
    expect(existsSync(file)).toBe(false);
    expect(await new LinkStore(file, fakeBox(false)).load()).toBeNull();
  });

  test("a damaged or foreign file means no link", async () => {
    const file = join(dir, "local-agents-link.json");
    writeFileSync(file, "{not json");
    expect(await new LinkStore(file, fakeBox()).load()).toBeNull();
    writeFileSync(file, JSON.stringify({ format: 1, data: Buffer.from("someone else's").toString("base64") }));
    expect(await new LinkStore(file, fakeBox()).load()).toBeNull();
  });

  test("clear forgets it, on disk too", async () => {
    const file = join(dir, "local-agents-link.json");
    const store = new LinkStore(file, fakeBox());
    await store.save(link);
    store.clear();
    expect(await store.load()).toBeNull();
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
