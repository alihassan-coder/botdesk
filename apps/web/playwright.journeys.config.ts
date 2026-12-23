import { randomBytes } from "node:crypto";
import { mkdirSync } from "node:fs";
import { defineConfig, devices } from "@playwright/test";
import { API_URL, COMMAND_ARCHIVE_URL, STAND_IN_AI_URL, WEB_URL } from "./journeys/addresses";

/*
 * The journeys (`pnpm test:journeys`): the whole real app, used the way a stranger would. Chrome,
 * the production web build, the real API with its migrations, its worker, Postgres, and a stand-in
 * for the AI company (journeys/stand-in-ai). GitHub walks them on every change ("The whole app").
 *
 * On your machine: an empty Postgres database (with pgvector) in JOURNEYS_DATABASE_URL, and a web
 * build that calls this API: `NEXT_PUBLIC_API_URL=http://localhost:8300 pnpm build` (for the always-on computer's
 * journeys also `COMMAND_ARCHIVE_URL=http://127.0.0.1:8398/botdesk-command.tgz`: journeys/addresses.ts).
 * What each part printed is in test-results-journeys/logs.
 *
 * The desktop app's journeys also need that app built (`pnpm --filter @botdesk/desktop build`) and the real
 * tools, each in a folder of its own (`npm install --prefix <folder>/codex @openai/codex`, and so on for
 * Claude Code and OpenCode; the folders' names are in journeys/steps/own-tools.ts), in JOURNEYS_OWN_TOOLS.
 * Without it, they aren't walked. The always-on computer's journeys (Linux and macOS) need those tools too, and
 * the `botdesk` command packed (`pnpm --filter @botdesk/desktop pack:command`).
 */
const DESKTOP_APP = /desktop-app\.spec\.ts/;
const ALWAYS_ON = /always-on\.spec\.ts/;
const port = (url: string) => new URL(url).port;
const RESULTS = "test-results-journeys";
const LOGS = `${RESULTS}/logs`;
mkdirSync(LOGS, { recursive: true });

const database = process.env.JOURNEYS_DATABASE_URL;
if (!database) throw new Error("Set JOURNEYS_DATABASE_URL to an empty Postgres database (postgresql://…). The journeys fill it with made-up people.");

/** The API and its worker, set up like a public server, but for the one door the stand-in needs. */
const apiSettings = {
  ENVIRONMENT: "production",
  DATABASE_URL: database,
  // Emptied, so nothing in your apps/api/.env joins in: no other database, no real emails, no paid AI.
  ...Object.fromEntries(
    ["DATABASE_URL_DIRECT", "BREVO_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY"].map(
      (name) => [name, ""],
    ),
  ),
  MEMORY_ENABLED: "false",
  SECRET_KEY: randomBytes(32).toString("hex"),
  WORKER_MODE: "separate",
  PLUGINS: "demo",
  WEB_ORIGINS: WEB_URL,
  WEB_APP_URL: WEB_URL,
  API_PUBLIC_URL: API_URL,
  ALLOW_PRIVATE_MODEL_URLS: "true",
};
const inApi = { cwd: "../api", env: apiSettings, timeout: 120_000 };
/** Keeps what a part prints, in this folder's LOGS (`toWeb`: the way here from where the part runs). */
const logged = (command: string, name: string, toWeb = ".") => `(${command}) > ${toWeb}/${LOGS}/${name}.log 2>&1`;
const serveApi = `uv run --no-sync uvicorn src.main:app --port ${port(API_URL)} --loop asyncio:SelectorEventLoop --no-proxy-headers`;

export default defineConfig({
  testDir: "./journeys",
  outputDir: `${RESULTS}/journeys`,
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  // No second chances: a journey that sometimes breaks is a bug, in the app or in the journey.
  retries: 0,
  workers: 2,
  timeout: 120_000,
  // Replies pass through the worker's queue, so give a person's patience, not a click's.
  expect: { timeout: 20_000 },
  reporter: [["list"], ["./journeys/summary-reporter.ts"]],
  use: {
    baseURL: WEB_URL,
    channel: "chrome",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "computer", testIgnore: [DESKTOP_APP, ALWAYS_ON], use: { ...devices["Desktop Chrome"], channel: "chrome", viewport: { width: 1440, height: 900 } } },
    { name: "phone", testMatch: /first-answer\.spec\.ts/, use: { ...devices["Pixel 7"], channel: "chrome" } },
    ...(process.env.JOURNEYS_OWN_TOOLS
      ? [
          { name: "desktop app", testMatch: DESKTOP_APP },
          { name: "always-on computer", testMatch: ALWAYS_ON, use: { ...devices["Desktop Chrome"], channel: "chrome", viewport: { width: 1440, height: 900 } } },
        ]
      : []),
  ],
  // Started in this order, each once the one before it answers.
  webServer: [
    { command: logged(`node journeys/stand-in-ai/server.mts ${port(STAND_IN_AI_URL)}`, "stand-in-ai"), url: STAND_IN_AI_URL },
    { ...inApi, command: logged(`uv run --no-sync alembic upgrade head && ${serveApi}`, "api", "../web"), url: `${API_URL}/api/v1/health` },
    { ...inApi, command: logged("uv run --no-sync python -m src.worker", "worker", "../web"), url: `${API_URL}/api/v1/health/worker` },
    ...(process.env.JOURNEYS_OWN_TOOLS
      ? [{ command: logged(`node journeys/stand-in-releases.mts ${port(COMMAND_ARCHIVE_URL)} ../desktop/release/botdesk-command.tgz`, "stand-in-releases"), url: COMMAND_ARCHIVE_URL }]
      : []),
    { command: logged(`pnpm start --port ${port(WEB_URL)}`, "web"), url: WEB_URL, env: { COMMAND_ARCHIVE_URL } },
  ],
});
