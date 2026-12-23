import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { _electron, expect, test, type ElectronApplication, type Page, type TestInfo } from "@playwright/test";
import { STAND_IN_AI_URL, WEB_URL } from "../addresses";
import type { AiAccount } from "./ai";

const DESKTOP = resolve("../desktop"); // the journeys run in apps/web
/** Where the real OpenCode is (a folder with `opencode` in it); without it the desktop journeys aren't walked. */
export const OPENCODE_FOLDER = process.env.JOURNEYS_OPENCODE;
/** The model the person set up in OpenCode, as BotDesk lists it. */
export const OWN_MODEL = /Stand-in large/;

/**
 * A person's computer: the desktop app as they installed it, and OpenCode with their own AI company set up
 * in it. It has a home folder of its own, so nothing on the computer that runs this is read or changed.
 */
export class Computer {
  private constructor(
    private readonly home: string,
    private readonly app: ElectronApplication,
    /** The desktop app's window. */
    readonly page: Page,
  ) {}

  static async start(ai: AiAccount): Promise<Computer> {
    const home = mkdtempSync(join(tmpdir(), "botdesk-journey-"));
    setUpOpenCode(home, ai);
    // Their home, and nothing that points at this computer's own settings.
    const inherited = Object.entries(process.env).filter(([name, value]) => value !== undefined && !/^(BOTDESK_|OPENCODE|XDG_(CONFIG|DATA|STATE|CACHE)_HOME)/.test(name));
    const app = await _electron.launch({
      executablePath: createRequire(join(DESKTOP, "package.json"))("electron") as string,
      args: [DESKTOP],
      env: {
        ...(Object.fromEntries(inherited) as Record<string, string>),
        HOME: home,
        USERPROFILE: home,
        BOTDESK_SERVER_URL: WEB_URL,
        BOTDESK_USER_DATA: join(home, "botdesk-app"),
        BOTDESK_AGENTS_PATH: OPENCODE_FOLDER ?? "",
      },
    });
    for (const out of [app.process().stdout, app.process().stderr]) out?.on("data", (words: Buffer) => console.log(`[desktop app] ${words.toString().trimEnd()}`));
    await app.context().tracing.start({ screenshots: true, snapshots: true });
    return new Computer(home, app, await app.firstWindow());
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
    const quit = await Promise.race([this.app.close().then(() => true), new Promise<boolean>((done) => setTimeout(() => done(false), 15_000))]);
    if (!quit) this.app.process().kill("SIGKILL");
    rmSync(this.home, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  }
}

/** What `opencode` reads at start: an AI company of the person's own, and its key. */
function setUpOpenCode(home: string, ai: AiAccount) {
  const folder = join(home, ".config", "opencode");
  mkdirSync(folder, { recursive: true });
  const standIn = {
    name: "Stand-in AI",
    package: "@opencode/ai/providers/openai-compatible",
    settings: { baseURL: `${STAND_IN_AI_URL}/v1`, apiKey: ai.key },
    models: { "stand-in-large": { name: "Stand-in large" } },
  };
  writeFileSync(join(folder, "opencode.json"), JSON.stringify({ model: "stand-in/stand-in-large", providers: { "stand-in": standIn } }, null, 2));
}

/** Settings → Local agents: links this computer, and sees the tool it found. */
export async function letBotsUseThisComputer(page: Page) {
  await test.step("Lets bots work on this computer", async () => {
    await page.goto(`${WEB_URL}/settings/local-agents`);
    await page.getByRole("button", { name: "Use this computer", exact: true }).click();
    await expect(page.getByText("Connected: your bots can work here")).toBeVisible();
    const openCode = page.getByRole("list", { name: "Tools on this computer" }).getByRole("listitem").filter({ hasText: "OpenCode" });
    await expect(openCode).toContainText("Ready", { timeout: 60_000 }); // it starts OpenCode to see whether it works
  }, { box: true });
}
