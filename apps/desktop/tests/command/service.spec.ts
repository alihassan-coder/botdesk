import { expect, test } from "@playwright/test";
import { existsSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { placesFor, type Places } from "../../src/command/places";
import { launchAgent, serviceEnv, startService, stopService, systemdUnit, type RunTool, type ServiceOptions } from "../../src/command/service";
import { tempFolder } from "../local-agents/helpers";

type Answer = { code: number | null; stdout?: string; stderr?: string };

let home: ReturnType<typeof tempFolder>;
let places: Places;
let calls: string[];
test.beforeEach(() => {
  home = tempFolder("botdesk-home-");
  calls = [];
  const at = (...parts: string[]) => join(home.dir, ...parts);
  places = { ...placesFor("linux", {}, "/home/ali"), systemdUnit: at("systemd", "user", "botdesk.service"), launchAgent: at("LaunchAgents", "botdesk.plist"), log: at("Logs", "botdesk.log") };
});
test.afterEach(() => home.remove());

/** The system's own programs: `answers` by how the call starts; everything else works and says nothing. */
function system(answers: Record<string, Answer | (() => Answer)> = {}): RunTool {
  return async (command, args) => {
    const call = [command, ...args].join(" ");
    calls.push(call);
    const found = Object.entries(answers).find(([start]) => call.startsWith(start))?.[1];
    return { code: 0, stdout: "", stderr: "", ...(typeof found === "function" ? found() : found) };
  };
}

const options = (platform: NodeJS.Platform, run: RunTool): ServiceOptions => ({
  platform, places, run, uid: 501, userName: "ali", node: "/usr/bin/node", main: "/home/ali/.local/share/botdesk/program/dist/command/main.js", version: "0.4.0", home: "/home/ali", env: { PATH: "/usr/bin:/home/ali/.local/bin" },
});

test("on Linux: a user service that comes back after a crash, and lingering, said in words", async () => {
  let lingers = false;
  const run = system({ "loginctl show-user": () => ({ code: 0, stdout: `Linger=${lingers ? "yes" : "no"}\n` }), "loginctl enable-linger": () => ((lingers = true), { code: 0 }) });
  const { notes } = await startService(options("linux", run));

  const unit = readFileSync(places.systemdUnit, "utf8");
  expect(unit).toContain('ExecStart="/usr/bin/node" "/home/ali/.local/share/botdesk/program/dist/command/main.js" run --service\n');
  expect(unit).toContain('Environment="PATH=/usr/bin:/home/ali/.local/bin"\n');
  expect(unit).toContain("Restart=on-failure\n");
  if (process.platform !== "win32") expect(statSync(places.systemdUnit).mode & 0o777).toBe(0o600);
  expect(calls.slice(1, 4)).toEqual(["systemctl --user daemon-reload", "systemctl --user enable botdesk.service", "systemctl --user restart botdesk.service"]);
  expect(notes.join()).toContain("loginctl disable-linger ali");

  calls = [];
  expect((await startService(options("linux", run))).notes).toEqual([]); // it lingers already
  expect(calls).not.toContain("loginctl enable-linger");

  expect(await stopService(options("linux", run))).toBe(true);
  expect(calls).toContain("systemctl --user disable --now botdesk.service");
  expect(existsSync(places.systemdUnit)).toBe(false);
});

test("a Linux where a person may not linger by themselves says what to run", async () => {
  const { notes } = await startService(options("linux", system({ "loginctl show-user": { code: 0, stdout: "Linger=no\n" }, "loginctl enable-linger": { code: 1 } })));
  expect(notes.join()).toContain("sudo loginctl enable-linger ali");
});

test("a Linux without systemd, and one reached with su, each get their own sentence, and nothing is written", async () => {
  await expect(startService(options("linux", system({ systemctl: { code: null } })))).rejects.toThrow("This Linux has no systemd");
  await expect(startService(options("linux", system({ systemctl: { code: 1, stderr: "Failed to connect to bus" } })))).rejects.toThrow("Sign in as ali itself, not with su or sudo");
  expect(existsSync(places.systemdUnit)).toBe(false);
});

test("nothing in a path or a setting is read as more than itself", async () => {
  const unit = systemdUnit({ node: "/opt/node 22/bin/node", main: '/home/a"li\\$x/100%/main.js', version: "0.4.0", home: "/home/50%", env: { PATH: "/a%b:/c$d" } });
  expect(unit).toContain('ExecStart="/opt/node 22/bin/node" "/home/a\\"li\\\\$$x/100%%/main.js" run --service');
  expect(unit).toContain('Environment="PATH=/a%%b:/c$d"');
  expect(unit).toContain("WorkingDirectory=/home/50%%");
  const bad = { ...options("linux", system()), env: { PATH: "/usr/bin\nExecStartPre=/tmp/evil" } };
  await expect(startService(bad)).rejects.toThrow("line break");

  const plist = launchAgent({ node: "/usr/bin/node", main: "/Users/a&b/<x>/main.js", home: "/Users/ali", env: { PATH: "/usr/bin" }, log: "/Users/ali/Library/Logs/botdesk.log" });
  expect(plist).toContain("<string>/Users/a&amp;b/&lt;x&gt;/main.js</string>");
});

test("on macOS: a launch agent for the signed-in person, tried again while the old one ends", async () => {
  let ends = 2;
  const run = system({ "launchctl bootstrap": () => (ends-- > 0 ? { code: 5, stderr: "Bootstrap failed: 5: Input/output error" } : { code: 0 }) });
  const { notes } = await startService(options("darwin", run));
  expect(calls.filter((call) => call === `launchctl bootstrap gui/501 ${places.launchAgent}`)).toHaveLength(3);
  expect(readFileSync(places.launchAgent, "utf8")).toContain("<key>SuccessfulExit</key>\n    <false/>");
  expect(notes.join()).toContain("when you sign in");

  expect(await stopService(options("darwin", run))).toBe(true);
  expect(calls).toContain("launchctl bootout gui/501/dev.botdesk.command");
  expect(existsSync(places.launchAgent)).toBe(false);
});

test("on a Mac nobody is signed in to, it says so", async () => {
  await expect(startService(options("darwin", system({ "launchctl bootstrap": { code: 125, stderr: "Bootstrap failed: 125: Domain does not support specified action" } })))).rejects.toThrow("signed in on the Mac itself");
  expect(existsSync(places.launchAgent)).toBe(false);
});

test("on Windows it points to the desktop app", async () => {
  await expect(startService(options("win32", system()))).rejects.toThrow("the BotDesk desktop app does this");
  expect(calls).toEqual([]);
});

test("the service gets the tools' PATH and where they keep their sign-ins, and never a key", () => {
  expect(serviceEnv({ PATH: "/usr/bin", CODEX_HOME: "/data/codex", ANTHROPIC_API_KEY: "test-anthropic-key-not-real-1234", OPENAI_API_KEY: "test-openai-key-not-real-1234", HOME: "/home/ali" }, "/found/bin")).toEqual({
    PATH: "/found/bin",
    CODEX_HOME: "/data/codex",
  });
});
