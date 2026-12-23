import { expect, test } from "@playwright/test";
import { execFile, execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { homedir } from "node:os";
import { join } from "node:path";
import { FakeDesktopServer, TOKEN } from "../local-agents/fake-server";
import { FIXTURES, localTurn, tempFolder } from "../local-agents/helpers";

/*
 * The packed command on a real system, from the one line a person pastes to `botdesk unlink`: npx gets
 * it from an address that sends it on, as the website does, and the system's own service manager keeps it
 * running. It changes the home folder and the services of whoever runs it, so only GitHub's throwaway
 * machines do (ci.yml, "The command"), with the archive in BOTDESK_COMMAND_ARCHIVE.
 */
const ARCHIVE = process.env.BOTDESK_COMMAND_ARCHIVE;
const CODE = "7Q2K-M9XT-4HBW-ZC3R";
const LAUNCHER = join(homedir(), ".local", "bin", "botdesk");

test.skip(!ARCHIVE || process.platform === "win32", "only on a machine that's thrown away afterwards");
test.setTimeout(240_000);

let server: FakeDesktopServer;
let website: Server;
let tools: ReturnType<typeof tempFolder>;

test.beforeAll(async () => {
  server = await new FakeDesktopServer().start();
  website = createServer((request, response) => {
    if (request.url === "/downloads/botdesk-command.tgz") return void response.writeHead(302, { location: "/release/botdesk-command.tgz" }).end();
    response.writeHead(200, { "content-type": "application/octet-stream" }).end(readFileSync(String(ARCHIVE)));
  });
  await new Promise<void>((resolve) => website.listen(0, "127.0.0.1", resolve));
  tools = tempFolder("botdesk-tools-");
  mkdirSync(join(tools.dir, "bin"));
  writeFileSync(join(tools.dir, "bin", "claude"), `#!/bin/sh\nexec '${process.execPath}' '${join(FIXTURES, "fake-claude.js")}' "$@"\n`, { mode: 0o755 });
});
test.afterAll(async () => {
  website.close();
  await server.stop();
  tools.remove();
});

function shell(command: string, ...args: string[]): Promise<{ code: number; text: string }> {
  return new Promise((resolve) => {
    execFile(command, args, { env: { ...process.env, PATH: `${join(tools.dir, "bin")}:${process.env.PATH}` }, cwd: tools.dir, encoding: "utf8" }, (error, stdout, stderr) => {
      const text = `$ ${[command, ...args].join(" ")}\n${stdout}${stderr}`;
      console.log(text);
      expect(text).not.toContain(TOKEN);
      resolve({ code: error ? (typeof error.code === "number" ? error.code : 1) : 0, text });
    });
  });
}

/** The running program's process, as the service manager started it. */
function pid(): number {
  return Number(execFileSync("pgrep", ["-f", "dist/command/main.js run --service"], { encoding: "utf8" }).trim().split("\n")[0]);
}

async function botWorks(id: string): Promise<void> {
  server.addTurn(localTurn({ id }));
  await expect.poll(() => server.finished.get(id), { timeout: 60_000 }).toMatchObject({ status: "succeeded", reply: "Hello world" });
}

test("one line links the computer and keeps it working, through a crash, a stop and a start", async () => {
  server.linkCodes.add(CODE);
  const address = `http://127.0.0.1:${(website.address() as AddressInfo).port}/downloads/botdesk-command.tgz`;
  expect((await shell("npx", "-y", "--allow-remote=all", address, "--version")).text).toMatch(/\n\d+\.\d+\.\d+\n/);
  const nothing = await shell("npx", "-y", "--allow-remote=all", address, "status");
  expect(nothing.text).toContain("isn't linked to BotDesk");

  const linked = await shell("npx", "-y", "--allow-remote=all", address, "link", CODE, "--server", server.url, "--start");
  expect(linked.code, linked.text).toBe(0);
  expect(linked.text).toContain("BotDesk works on this computer now, and starts again by itself.");
  expect(existsSync(LAUNCHER)).toBe(true);
  await botWorks("after-link");
  expect(await shell(LAUNCHER, "status")).toMatchObject({ code: 0, text: expect.stringContaining("Running, and connected.") });

  // It crashes: the system starts it again, and a bot's work goes on there.
  const crashed = pid();
  process.kill(crashed, "SIGKILL");
  await expect.poll(async () => (await shell(LAUNCHER, "status")).code, { timeout: 60_000, intervals: [2_000] }).toBe(0);
  expect(pid()).not.toBe(crashed);
  await botWorks("after-crash");

  expect(await shell(LAUNCHER, "stop")).toMatchObject({ code: 0, text: expect.stringContaining("Stopped.") });
  expect(() => pid()).toThrow();
  expect(await shell(LAUNCHER, "status")).toMatchObject({ code: 3, text: expect.stringContaining("Not running") });

  expect((await shell(LAUNCHER, "start")).code).toBe(0);
  await botWorks("after-start");

  expect(await shell(LAUNCHER, "unlink")).toMatchObject({ code: 0, text: expect.stringContaining("Unlinked.") });
  expect(server.unauthorized).toBe(true);
  expect(() => pid()).toThrow();
});
