import { expect, test } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { delimiter, dirname, join } from "node:path";
import { FakeDesktopServer, TOKEN } from "../local-agents/fake-server";
import { FIXTURES, localTurn, tempFolder } from "../local-agents/helpers";

/*
 * The compiled command, as a person runs it: in a home folder of its own, with a stand-in for Claude
 * Code on its PATH and a stand-in for the server. Nothing leaves this computer.
 */
const MAIN = join(__dirname, "../../dist/command/main.js");
const windows = process.platform === "win32";
const CODE = "7Q2K-M9XT-4HBW-ZC3R";

let server: FakeDesktopServer;
let home: ReturnType<typeof tempFolder>;
let running: ChildProcess[];
/** Everything any command printed, to look for the token in. */
let printed: string;
/** Set besides what every command gets. */
let env: Record<string, string>;

test.beforeEach(async () => {
  server = await new FakeDesktopServer().start();
  home = tempFolder("botdesk-home-");
  running = [];
  printed = "";
  env = {};
  const bin = join(home.dir, "bin");
  mkdirSync(bin);
  const fake = join(FIXTURES, "fake-claude.js");
  if (windows) writeFileSync(join(bin, "claude.cmd"), `@"${process.execPath}" "${fake}" %*\r\n`);
  else writeFileSync(join(bin, "claude"), `#!/bin/sh\nexec '${process.execPath}' '${fake}' "$@"\n`, { mode: 0o755 });
});
test.afterEach(async () => {
  for (const child of running) child.kill("SIGKILL");
  await server.stop();
  home.remove();
  expect(printed).not.toContain(TOKEN);
  expect(printed).not.toContain(TOKEN.slice(4));
  expect(printed).not.toMatch(/\n\s+at .+:\d+:\d+/); // no stack traces
});

const linkFile = () => join(home.dir, ".config", "botdesk", "botdesk-link.json");

function botdesk(...args: string[]) {
  const { SystemRoot, PATHEXT, TEMP } = process.env;
  const system = windows ? [join(String(SystemRoot), "System32")] : ["/usr/bin", "/bin"];
  const child = spawn(process.execPath, [MAIN, ...args], {
    env: { HOME: home.dir, USERPROFILE: home.dir, PATH: [join(home.dir, "bin"), ...system].join(delimiter), ...(windows ? { SystemRoot, PATHEXT, TEMP } : {}), ...env },
    stdio: ["ignore", "pipe", "pipe"],
  });
  running.push(child);
  let text = "";
  for (const stream of [child.stdout, child.stderr]) {
    stream.setEncoding("utf8").on("data", (chunk: string) => {
      text += chunk;
      printed += chunk;
    });
  }
  const ended = new Promise<number | null>((resolve) => child.once("close", resolve));
  return { child, text: () => text, ended, result: async () => ({ code: await ended, text }) };
}

async function link(...options: string[]) {
  server.linkCodes.add(CODE);
  return botdesk("link", CODE, "--server", server.url, ...options).result();
}

test("link, run, and a bot's turn is done here with the tool on this computer", async () => {
  const linked = await link("--name", "Mini PC");
  expect(linked.code, linked.text).toBe(0);
  expect(linked.text).toContain('Linked. This computer is "Mini PC" in BotDesk.');
  expect(linked.text).toContain(linkFile());
  expect(linked.text).toMatch(/Claude Code \S+\s+ready\n/);
  expect(linked.text).toContain("Not installed: Codex");
  expect(server.linked).toEqual([{ name: "Mini PC", platform: windows ? "win32" : process.platform, appVersion: expect.stringMatching(/^\d+\.\d+\.\d+$/) }]);
  expect(server.reports[0].agents.find(({ id }) => id === "claude-code")).toMatchObject({ status: "ready" }); // the page knows at once

  const stopped = await botdesk("status").result();
  expect(stopped).toMatchObject({ code: 3, text: expect.stringContaining("Not running, so no bot works here.") });

  const run = botdesk("run");
  await expect.poll(run.text, { timeout: 30_000 }).toContain(`Connected to ${server.url}.`);
  server.addTurn(localTurn({ id: "t-1" }));
  await expect.poll(() => server.finished.get("t-1"), { timeout: 30_000 }).toMatchObject({ status: "succeeded", reply: "Hello world" });
  await expect.poll(run.text).toContain("Coder started working.\nCoder stopped working here.\n");
  expect(existsSync(join(home.dir, "BotDesk", "coder"))).toBe(true);
  expect(run.text()).not.toContain("failing test"); // what a chat is about stays in the chat

  // How it's doing comes from the running one: the server isn't asked for a computer that only looks.
  const calls = server.authHeaders.length;
  const status = await botdesk("status").result();
  expect(status).toMatchObject({ code: 0, text: expect.stringContaining(", and connected.") });
  expect(status.text).toMatch(/Claude Code \S+\s+ready\n/);
  expect(server.urls.slice(calls).filter((url) => !url.includes("/turns/next"))).toEqual([]);

  const second = await botdesk("run").result();
  expect(second).toMatchObject({ code: 1, text: "BotDesk already runs on this computer. `botdesk status` shows how it's doing.\n" });
  expect(run.child.exitCode).toBeNull();
});

test("unlinked in BotDesk, a running command says so, forgets the link and ends", async () => {
  await link();
  const run = botdesk("run");
  await expect.poll(run.text, { timeout: 30_000 }).toContain("Connected to");
  server.unauthorized = true;
  server.addTurn(localTurn()); // wakes the call that waits
  expect(await run.result()).toMatchObject({ code: 3, text: expect.stringContaining("This computer was unlinked in BotDesk, so it stops.") });
  expect(existsSync(linkFile())).toBe(false);

  // The system starts a service again unless it ends with 0: there's nothing to do any more.
  expect(await botdesk("run", "--service").result()).toMatchObject({ code: 0, text: expect.stringContaining("isn't linked") });
});

test("a code that doesn't work leaves nothing behind", async () => {
  const refused = await botdesk("link", "0000-0000-0000-0000", "--server", server.url).result();
  expect(refused).toEqual({ code: 1, text: "This link code doesn't work.\n" });
  expect(existsSync(linkFile())).toBe(false);
});

test("a code isn't used up on a computer that's linked, or by a server that's out of reach or something else", async () => {
  await link();
  const again = await link();
  expect(again).toMatchObject({ code: 1, text: expect.stringContaining("This computer is linked already, as \"Ali's PC\"") });
  expect(server.linkCodes.has(CODE)).toBe(true);

  // Unlinked in BotDesk since: linking just works.
  server.unauthorized = true;
  expect(await botdesk("link", CODE, "--server", server.url).result()).toMatchObject({ code: 0 });

  await botdesk("unlink").result();
  expect(await botdesk("link", CODE, "--server", "http://127.0.0.1:9").result()).toMatchObject({ code: 1, text: expect.stringContaining("run this again. If the code doesn't work any more, make a new one.") });
  const shop = createServer((_request, response) => void response.writeHead(404, { "content-type": "text/html" }).end("<h1>Nothing here</h1>"));
  await new Promise<void>((resolve) => shop.listen(0, "127.0.0.1", resolve));
  const other = await botdesk("link", CODE, "--server", `http://127.0.0.1:${(shop.address() as AddressInfo).port}/some/page`).result();
  shop.close();
  expect(other).toMatchObject({ code: 1, text: expect.stringContaining("doesn't answer like a BotDesk server") });
  expect(await botdesk("link", CODE, "--server", "http://bots.example.com").result()).toMatchObject({ code: 2, text: expect.stringContaining("Use an https:// address.") });
});

test("with sudo it stops before the code is used up", async () => {
  server.linkCodes.add(CODE);
  env = { SUDO_USER: "ali" };
  const { code, text } = await botdesk("link", CODE, "--server", server.url).result();
  expect({ code, text }).toEqual({ code: 1, text: expect.stringContaining("Run this without sudo.") });
  expect(server.linkCodes.has(CODE)).toBe(true);
  expect(existsSync(linkFile())).toBe(false);
});

test("unlink ends the link here and in BotDesk, and says when BotDesk couldn't be told", async () => {
  await link();
  const token = (JSON.parse(readFileSync(linkFile(), "utf8")) as { token: string }).token;
  expect(token).toBe(TOKEN);
  expect(await botdesk("unlink").result()).toMatchObject({ code: 0, text: expect.stringContaining("Unlinked.") });
  expect(server.unauthorized).toBe(true);
  expect(existsSync(linkFile())).toBe(false);
  expect(await botdesk("unlink").result()).toEqual({ code: 0, text: "This computer isn't linked to BotDesk.\n" });

  await link();
  await server.stop();
  expect(await botdesk("unlink").result()).toMatchObject({ code: 1, text: expect.stringContaining("Unlink it there too, in Settings → Local agents.") });
  expect(existsSync(linkFile())).toBe(false);
});

test("Ctrl+C stops at once, without waiting for the agent, and leaves nothing running", async () => {
  test.skip(windows, "Node.js can't send another program Ctrl+C on Windows");
  await link();
  writeFileSync(join(home.dir, "bin", "claude"), readFileSync(join(home.dir, "bin", "claude"), "utf8").replace("exec ", "FAKE_SCENARIO=hang exec "), { mode: 0o755 });
  const run = botdesk("run");
  await expect.poll(run.text, { timeout: 30_000 }).toContain("Connected to");
  server.addTurn(localTurn({ id: "t-stop" }));
  await expect.poll(() => run.text(), { timeout: 30_000 }).toContain("Coder started working.");
  await expect.poll(() => server.events("t-stop").length, { timeout: 30_000 }).toBeGreaterThan(0);
  const asked = Date.now();
  run.child.kill("SIGINT");
  expect(await run.result()).toMatchObject({ code: 0, text: expect.stringContaining("goes on when BotDesk runs here again") });
  expect(Date.now() - asked).toBeLessThan(15_000);
  expect(existsSync(join(home.dir, ".config", "botdesk", "live.sock"))).toBe(false);
  expect(existsSync(linkFile())).toBe(true);
});

test("after a crash it can run again, and what it left behind isn't in the way", async () => {
  await link();
  const run = botdesk("run");
  await expect.poll(run.text, { timeout: 30_000 }).toContain("Connected to");
  run.child.kill("SIGKILL");
  await run.ended;
  const again = botdesk("run");
  await expect.poll(again.text, { timeout: 30_000 }).toContain("Connected to");
});

test("wrong use is a sentence and exit code 2", async () => {
  for (const args of [["nope"], ["link"], ["link", "X", "--serve", "y"], ["status", "--start"], ["run", "now"]]) {
    const { code, text } = await botdesk(...args).result();
    expect(code, args.join(" ")).toBe(2);
    expect(text.trim().split("\n"), args.join(" ")).toHaveLength(1);
  }
  expect(await botdesk("--help").result()).toMatchObject({ code: 0, text: expect.stringContaining("botdesk link <code>") });
  const { version } = JSON.parse(readFileSync(join(dirname(MAIN), "../../package.json"), "utf8")) as { version: string };
  expect(await botdesk("--version").result()).toEqual({ code: 0, text: `${version}\n` });
});
