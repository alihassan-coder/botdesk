import type { ChildProcess } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { _electron, expect, test, type ElectronApplication, type Page, type TestInfo } from "@playwright/test";
import { WEB_URL } from "../addresses";
import type { AiAccount } from "./ai";
import type { OwnTool } from "./own-tools";

const DESKTOP = resolve("../desktop"); // the journeys run in apps/web
/** Where the real tools are, each installed by npm in a folder of its own (own-tools.ts). */
const TOOLS_FOLDER = process.env.JOURNEYS_OWN_TOOLS ?? "";
/** Settings of this computer's own that would point the app or a tool at its owner's things. */
const OWNERS_SETTINGS = /^(BOTDESK_|CLAUDE|ANTHROPIC_|CODEX|OPENAI_|OPENCODE|XDG_(CONFIG|DATA|STATE|CACHE)_HOME)/;

/**
 * A person's computer: the desktop app as they installed it, and the AI tool they use, with their own AI company
 * set up in it. It has a home folder of its own, so nothing on the computer that runs this is read or changed.
 */
export class Computer {
  private constructor(
    private readonly home: string,
    private readonly app: ElectronApplication,
    private readonly program: ChildProcess,
    /** The desktop app's window. */
    readonly page: Page,
    /** The AI tool the person has. */
    readonly tool: OwnTool,
  ) {}

  static async start(tool: OwnTool, ai: AiAccount): Promise<Computer> {
    const home = mkdtempSync(join(tmpdir(), "botdesk-journey-"));
    try {
      return await Computer.open(tool, ai, home);
    } catch (error) {
      removeFolder(home); // nobody has this computer yet, so nobody else can
      throw error;
    }
  }

  private static async open(tool: OwnTool, ai: AiAccount, home: string): Promise<Computer> {
    const programs = join(TOOLS_FOLDER, tool.folder, "node_modules", ".bin");
    const inherited = Object.entries(process.env).filter(([name, value]) => value !== undefined && !OWNERS_SETTINGS.test(name));
    const app = await _electron.launch({
      executablePath: createRequire(join(DESKTOP, "package.json"))("electron") as string,
      args: [DESKTOP],
      env: {
        ...(Object.fromEntries(inherited) as Record<string, string>),
        HOME: home,
        USERPROFILE: home,
        BOTDESK_SERVER_URL: WEB_URL,
        BOTDESK_USER_DATA: join(home, "botdesk-app"),
        BOTDESK_AGENTS_PATH: programs,
        ...tool.setUp(home, ai, programs),
      },
    });
    const program = app.process(); // asked now: an app that is gone has none
    for (const out of [program.stdout, program.stderr]) out?.on("data", (words: Buffer) => console.log(`[desktop app] ${words.toString().trimEnd()}`));
    try {
      await app.context().tracing.start({ screenshots: true, snapshots: true });
      return new Computer(home, app, program, await app.firstWindow(), tool);
    } catch (error) {
      await quit(app, program);
      throw error;
    }
  }

  /** A file in the folder where a bot works on this computer. */
  file(botHandle: string, name: string): string {
    return join(this.home, "BotDesk", botHandle, name);
  }

  /** Quits the app; when the journey broke, keeps what was on its screen and its trace first. */
  async stop(testInfo: TestInfo) {
    if (testInfo.status !== testInfo.expectedStatus) {
      const screen = testInfo.outputPath("desktop-screen.md");
      mkdirSync(dirname(screen), { recursive: true });
      writeFileSync(screen, await this.page.locator("body").ariaSnapshot().catch((error: unknown) => `Couldn't read the screen: ${String(error)}`));
      testInfo.attachments.push({ name: "error-context", path: screen, contentType: "text/markdown" });
      await this.page.screenshot({ path: testInfo.outputPath("desktop.png") }).catch(() => undefined);
      await this.app.context().tracing.stop({ path: testInfo.outputPath("desktop-trace.zip") }).catch(() => undefined);
    }
    await quit(this.app, this.program);
    removeFolder(this.home);
  }
}

/** Quits the app, the hard way when it doesn't answer. After work with Codex that sometimes took 14 seconds, sometimes 0.6. */
async function quit(app: ElectronApplication, program: ChildProcess) {
  const asked = Date.now();
  program.once("exit", () => console.log(`[desktop app] gone ${((Date.now() - asked) / 1000).toFixed(1)} seconds after it was asked to quit`));
  const closed = await Promise.race([app.close().then(() => true, () => false), new Promise<boolean>((done) => setTimeout(() => done(false), 30_000))]);
  if (!closed && program.exitCode === null && program.signalCode === null) program.kill("SIGKILL");
}

function removeFolder(folder: string) {
  rmSync(folder, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
}

/** Settings → Local agents: links this computer, and sees the tool it found. */
export async function letBotsUseThisComputer({ page, tool }: Computer) {
  await test.step("Lets bots work on this computer", async () => {
    await page.goto(`${WEB_URL}/settings/local-agents`);
    await page.getByRole("button", { name: "Use this computer", exact: true }).click();
    await expect(page.getByText("Connected: your bots can work here")).toBeVisible();
    const found = page.getByRole("list", { name: "Tools on this computer" }).getByRole("listitem").filter({ hasText: tool.name });
    await expect(found).toContainText("Ready", { timeout: 60_000 }); // it starts the tool to see whether it works
  }, { box: true });
}
