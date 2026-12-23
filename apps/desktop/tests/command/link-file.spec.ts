import { expect, test } from "@playwright/test";
import { chmodSync, existsSync, mkdirSync, readFileSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { LinkFile } from "../../src/command/link-file";
import { placesFor } from "../../src/command/places";
import { touchesToolSettings } from "../../src/local-agents/tool-settings";
import { tempFolder } from "../local-agents/helpers";

const link = { desktopId: "8f0c1d7a-4b7e-4c55-9d62-0e3c2a1b9f10", token: "bdd_" + "T".repeat(43), apiOrigin: "https://botdesk.example.com" };
const windows = process.platform === "win32";
const rights = (path: string) => statSync(path).mode & 0o777;

let home: ReturnType<typeof tempFolder>;
let file: string;
test.beforeEach(() => {
  home = tempFolder("botdesk-home-");
  file = join(home.dir, ".config", "botdesk", "botdesk-link.json");
});
test.afterEach(() => home.remove());

test("keeps the link for the next start, and forgets it", async () => {
  expect(new LinkFile(file).read()).toBeNull();
  expect(await new LinkFile(file).save(link)).toEqual({ persisted: true });
  expect(await new LinkFile(file).load()).toEqual(link);
  new LinkFile(file).clear();
  expect(existsSync(file)).toBe(false);
  expect(new LinkFile(file).read()).toBeNull();
});

test("only this person can open the file and its folder, whatever was there before", async () => {
  test.skip(windows, "Windows keeps others out of the home folder by itself");
  mkdirSync(dirname(file), { recursive: true });
  chmodSync(dirname(file), 0o755);
  writeFileSync(file, "{}");
  chmodSync(file, 0o644);
  // Someone else's file where the new one is written first: it's replaced, not written through.
  const elsewhere = join(home.dir, "elsewhere");
  writeFileSync(elsewhere, "");
  symlinkSync(elsewhere, `${file}.tmp`);

  await new LinkFile(file).save(link);
  expect(rights(file)).toBe(0o600);
  expect(rights(dirname(file))).toBe(0o700);
  expect(readFileSync(elsewhere, "utf8")).toBe("");

  chmodSync(file, 0o644); // a restored backup
  expect(new LinkFile(file).read()).toEqual(link);
  expect(rights(file)).toBe(0o600);
});

test("a folder nothing can be written in is known before a code is used up", async () => {
  writeFileSync(join(home.dir, ".config"), "a file where the folder should be");
  expect(new LinkFile(file).prepare()).toBe(false);
  expect(await new LinkFile(file).save(link)).toEqual({ persisted: false });
});

test("a damaged file means no link", () => {
  mkdirSync(dirname(file), { recursive: true });
  for (const text of ["", "{not json", "{}", JSON.stringify({ format: 2, ...link }), JSON.stringify({ format: 1, desktopId: "x" })]) {
    writeFileSync(file, text);
    expect(new LinkFile(file).read(), text).toBeNull();
  }
});

test("a bot that asks to read the link is asking for the riskiest kind of thing", () => {
  for (const env of [{}, { XDG_CONFIG_HOME: "/data/settings" }]) {
    const { link: place } = placesFor("linux", env, "/home/ali");
    expect(touchesToolSettings(`cat ${place}`), place).toBe(true);
  }
  expect(touchesToolSettings("cat ~/.config/botdesk/*")).toBe(true);
  expect(touchesToolSettings("/home/ali/BotDesk/coder/notes.md")).toBe(false); // where the bots work
});

test("so is one that asks to change the program that does the asking, or what starts it", () => {
  for (const env of [{}, { XDG_CONFIG_HOME: "/data/settings", XDG_DATA_HOME: "/data/share" }]) {
    const { program, launcher, systemdUnit, launchAgent } = placesFor("linux", env, "/home/ali");
    for (const place of [`${program}/dist/command/main.js`, launcher, systemdUnit, `${systemdUnit}.d/override.conf`, launchAgent]) expect(touchesToolSettings(place), place).toBe(true);
  }
  expect(touchesToolSettings("rm -r ~/.local/share/botdesk")).toBe(true);
  expect(touchesToolSettings("/home/ali/code/botdesk/programs.md")).toBe(false);
});
