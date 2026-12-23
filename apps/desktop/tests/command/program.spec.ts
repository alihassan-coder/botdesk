import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, symlinkSync, writeFileSync } from "node:fs";
import { delimiter, join } from "node:path";
import { placesFor } from "../../src/command/places";
import { callIt, lastingFolders, programAt, settle, stableNode } from "../../src/command/program";
import { newerVersion } from "../../src/command/words";
import { tempFolder } from "../local-agents/helpers";

const windows = process.platform === "win32";
let home: ReturnType<typeof tempFolder>;
test.beforeEach(() => {
  home = tempFolder("botdesk-home-");
});
test.afterEach(() => home.remove());

/** A program as an archive installs it, that prints how it was called. */
function installed(folder: string, version = "0.4.0") {
  mkdirSync(join(folder, "dist", "command"), { recursive: true });
  writeFileSync(join(folder, "package.json"), JSON.stringify({ name: "botdesk-command", version }));
  writeFileSync(join(folder, "dist", "command", "main.js"), `console.log(${JSON.stringify(version)}, process.argv.slice(2).join("|"));`);
  return programAt(folder);
}

test("run through npx, it gets a home and a `botdesk` of its own; a newer one takes its place", () => {
  test.skip(windows, "npx on Windows is for a try; the desktop app is what stays");
  const places = placesFor(process.platform, {}, home.dir);
  const npx = (version: string) => installed(join(home.dir, ".npm", "_npx", version, "node_modules", "botdesk-command"), version);
  const first = settle(npx("0.4.0"), places, process.execPath);
  expect(first).toMatchObject({ root: places.program, version: "0.4.0", fromNpx: false });
  expect(execFileSync(places.launcher, ["status", "it's two words"], { encoding: "utf8" })).toBe("0.4.0 status|it's two words\n");

  settle(npx("0.5.0"), places, "/gone/bin/node"); // a Node.js that has moved since: the terminal's is used
  expect(execFileSync(places.launcher, ["start"], { encoding: "utf8" })).toBe("0.5.0 start\n");
  expect(callIt(first, places, "/usr/bin")).toBe(places.launcher);
  expect(callIt(first, places, `/usr/bin:${join(home.dir, ".local", "bin")}`)).toBe("botdesk");
  mkdirSync(join(home.dir, "app"));
  writeFileSync(join(home.dir, "app", "botdesk"), ""); // the desktop app, found first
  expect(callIt(first, places, `${join(home.dir, "app")}:${join(home.dir, ".local", "bin")}`)).toBe(places.launcher);
});

test("another program called botdesk isn't replaced, and an installed one stays where it is", () => {
  test.skip(windows, "npx on Windows is for a try; the desktop app is what stays");
  const places = placesFor(process.platform, {}, home.dir);
  mkdirSync(join(home.dir, ".local", "bin"), { recursive: true });
  writeFileSync(places.launcher, "#!/bin/sh\necho mine\n");
  settle(installed(join(home.dir, "_npx", "x", "botdesk-command")), places, process.execPath);
  expect(readFileSync(places.launcher, "utf8")).toContain("echo mine");
  expect(callIt(programAt(places.program), places, join(home.dir, ".local", "bin"))).toBe(`node ${join(places.program, "dist", "command", "main.js")}`);

  const global = installed(join(home.dir, "lib", "node_modules", "botdesk-command"));
  expect(settle(global, places, process.execPath)).toBe(global);
});

test("the service gets the `node` a link leads to, not the folder an update removes", () => {
  test.skip(windows, "there are no services on Windows");
  const [cellar, bin] = [join(home.dir, "Cellar", "node", "22.1.0", "bin"), join(home.dir, "bin")];
  mkdirSync(cellar, { recursive: true });
  mkdirSync(bin);
  writeFileSync(join(cellar, "node"), "");
  symlinkSync(join(cellar, "node"), join(bin, "node"));
  expect(stableNode(join(cellar, "node"), `/usr/bin:${bin}`)).toBe(join(bin, "node"));
  expect(stableNode(join(cellar, "node"), "/usr/bin")).toBe(join(cellar, "node"));
});

test("npx's own folders don't go into the service's PATH", () => {
  const [bin, tools] = windows ? ["C:\\bin", "C:\\tools"] : ["/usr/bin", "/home/ali/.local/bin"];
  const npx = [join(home.dir, "_npx", "1", "node_modules", ".bin"), join(home.dir, "node_modules", "@npmcli", "run-script", "lib", "node-gyp-bin")];
  expect(lastingFolders([...npx, bin, "relative/bin", "", tools, bin].join(delimiter))).toEqual([bin, tools]);
});

test("the folders follow the person's own settings, and a name that's too long for a socket is refused in words", () => {
  const places = placesFor("linux", { XDG_CONFIG_HOME: "/data/settings", XDG_DATA_HOME: "relative" }, "/home/ali");
  expect(places).toMatchObject({ link: "/data/settings/botdesk/botdesk-link.json", systemdUnit: "/data/settings/systemd/user/botdesk.service", program: "/home/ali/.local/share/botdesk/program" });
  expect(() => placesFor("linux", {}, `/home/${"a".repeat(100)}`)).toThrow("too long a name");
  expect(placesFor("win32", {}, "C:\\Users\\Ali").live).toBe(placesFor("win32", {}, "c:\\users\\ali").live);
  expect(placesFor("win32", {}, "C:\\Users\\Ali").live).not.toBe(placesFor("win32", {}, "C:\\Users\\Sara").live);
  expect(existsSync(join(home.dir, ".config"))).toBe(false);
});

test("a newer version is one line to run, from the project's own releases only", async () => {
  const asked: string[] = [];
  const look = (location: string | null, version = "0.4.0") =>
    newerVersion({ program: { version, root: "", main: "", fromNpx: false }, leadsTo: async (url) => (asked.push(url), location) }, "https://bots.example.com");
  const release = (version: string) => `https://github.com/alihassan-coder/botdesk/releases/download/desktop-v${version}/botdesk-command.tgz`;
  expect(await look(release("0.10.0"))).toBe(`BotDesk 0.10.0 is out; this is 0.4.0. To get it: npx -y --allow-remote=all ${release("0.10.0")} start`);
  expect(asked).toEqual(["https://bots.example.com/downloads/botdesk-command.tgz"]);
  for (const nothing of [release("0.4.0"), release("0.3.9"), null, "https://evil.example.com/releases/download/desktop-v9.0.0/botdesk-command.tgz", `${release("9.0.0")};rm -rf ~`, "https://github.com/someone/botdesk/releases/download/desktop-v9.0.0/botdesk-command.tgz"]) {
    expect(await look(nothing), String(nothing)).toBeNull();
  }
});
