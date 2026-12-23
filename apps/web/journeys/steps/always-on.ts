import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { createReadStream, mkdirSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { delimiter, dirname, join, resolve } from "node:path";
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { API_URL, WEB_URL } from "../addresses";
import type { AiAccount } from "./ai";
import { cleanSettings, newHome, programsOf, removeFolder } from "./home";
import type { OwnTool } from "./own-tools";

/** The `botdesk` command as a release holds it (apps/desktop/scripts/pack-command.mjs). */
const ARCHIVE = resolve("../desktop/release/botdesk-command.tgz");
/** Where the page's command gets it: there it would be the newest release's, so the journey puts its own address in. */
const ADDRESS = `${WEB_URL}/downloads/botdesk-command.tgz`;

/**
 * A person's computer that's always on: no window, a terminal, and the AI tool they use, with their own AI
 * company set up in it. A home folder of its own, so nothing on the computer that runs this is read or changed.
 */
export class AlwaysOnComputer {
  private readonly home = newHome();
  private readonly settings: Record<string, string>;
  /** Everything its terminal showed. */
  private shown = "";
  /** The `botdesk run` that's open. */
  private working: ChildProcess | null = null;

  constructor(
    readonly tool: OwnTool,
    ai: AiAccount,
  ) {
    const programs = programsOf(tool);
    const settings = cleanSettings(this.home);
    this.settings = { ...settings, ...tool.setUp(this.home, ai, programs), PATH: [programs, settings.PATH].join(delimiter) };
  }

  /** A file in the folder where a bot works on this computer. */
  file(botHandle: string, name: string): string {
    return join(this.home, "BotDesk", botHandle, name);
  }

  /** Runs a line in its terminal, and waits for it to end well. */
  async types(line: string): Promise<string> {
    const before = this.shown.length;
    const code = await ends(this.open(line));
    const said = this.shown.slice(before);
    expect(code, `"${line}" on the computer that's always on:\n${said}`).toBe(0);
    return said;
  }

  /** `botdesk run`, by the name linking gave it. */
  startsWorking() {
    this.working = this.open(`exec "${join(this.home, ".local", "bin", "botdesk")}" run`);
  }

  /** Ctrl+C in its terminal: whatever runs there hears it. */
  async pressesCtrlC() {
    const working = this.working!;
    process.kill(-working.pid!, "SIGINT");
    expect(await ends(working)).toBe(0);
    this.working = null;
  }

  /** Everything on it ends at once, the agent too, with no time to tell anybody. */
  async losesPower() {
    const working = this.working!;
    const all = [working.pid!, ...startedBy(working.pid!)];
    for (const pid of all) signal(pid, "SIGKILL");
    await ends(working);
    this.working = null;
  }

  /** Stops what it runs; when the journey broke, keeps what its terminal showed first. */
  throwAway(testInfo: TestInfo) {
    if (testInfo.status !== testInfo.expectedStatus) {
      const terminal = testInfo.outputPath("always-on-terminal.txt");
      mkdirSync(dirname(terminal), { recursive: true });
      writeFileSync(terminal, this.shown);
    }
    if (this.working) for (const pid of [this.working.pid!, ...startedBy(this.working.pid!)]) signal(pid, "SIGKILL");
    removeFolder(this.home);
  }

  private open(line: string): ChildProcess {
    // A process group of its own, as a line in a terminal has.
    const program = spawn(line, { shell: true, detached: true, cwd: this.home, env: this.settings as NodeJS.ProcessEnv, stdio: ["ignore", "pipe", "pipe"] });
    for (const out of [program.stdout, program.stderr]) {
      out.setEncoding("utf8").on("data", (words: string) => {
        this.shown += words;
        console.log(`[always-on computer] ${words.trimEnd()}`);
      });
    }
    return program;
  }
}

const ends = (program: ChildProcess) =>
  program.exitCode !== null || program.signalCode !== null
    ? Promise.resolve(program.exitCode)
    : new Promise<number | null>((done) => program.once("close", (code) => done(code)));

function signal(pid: number, name: NodeJS.Signals) {
  try {
    process.kill(pid, name);
  } catch {
    // It ended by itself meanwhile.
  }
}

/** Every program that one started, and what those started. */
function startedBy(pid: number): number[] {
  const all = execFileSync("ps", ["-eo", "pid=,ppid="], { encoding: "utf8" }).trim().split("\n").map((row) => row.trim().split(/\s+/).map(Number));
  const below = (parent: number): number[] => all.filter(([, itsParent]) => itsParent === parent).flatMap(([child]) => [child, ...below(child)]);
  return below(pid);
}

/** The packed command at an address, as a release has it: npx gets a program from there otherwise than from a file. */
async function offerDownload() {
  const server = createServer((_, response) => createReadStream(ARCHIVE).pipe(response.writeHead(200, { "content-type": "application/octet-stream" })));
  await new Promise<void>((listening) => server.listen(0, "127.0.0.1", listening));
  const { port } = server.address() as AddressInfo;
  return { address: `http://127.0.0.1:${port}/botdesk-command.tgz`, end: () => void server.close() };
}

/** Settings → Local agents, in any browser: gets the one command, pastes it there, and sees the computer appear. */
export async function addAlwaysOnComputer(page: Page, computer: AlwaysOnComputer) {
  await test.step("Adds a computer that's always on, with the one command the page shows", async () => {
    await page.goto(`${WEB_URL}/settings/local-agents`);
    await page.getByRole("button", { name: "Add a computer that's always on" }).click();
    const command = await page.getByRole("dialog").getByLabel("Command to run on the other computer").innerText();
    expect(command.startsWith(`npx -y --allow-remote=all ${ADDRESS} link `), command).toBe(true);
    expect(command.endsWith(` --start --server ${API_URL}`), command).toBe(true);
    // `--start` hands it to the service manager of the computer that runs this, which knows nothing of the made-up
    // home folder. apps/desktop/tests/command/real-service.spec.ts tries that half.
    const download = await offerDownload();
    const said = await computer.types(command.replace(ADDRESS, download.address).replace(" --start", "")).finally(download.end);
    expect(said).not.toContain("bdd_"); // the computer's token
    computer.startsWorking();

    const linked = page.getByRole("dialog", { name: /is linked$/ });
    await expect(linked).toContainText(`${computer.tool.name} is ready there`, { timeout: 60_000 });
    await linked.getByRole("button", { name: "Done" }).click();
    const row = page.getByRole("list", { name: "Your computers" }).getByRole("listitem");
    await expect(row).toContainText("Always on");
    await expect(row).toContainText("Online");
  }, { box: true });
}
