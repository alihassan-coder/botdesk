import { defineConfig, devices } from "@playwright/test";

/*
 * Pictures of every screen (`pnpm pictures`, or the "Pictures" workflow on GitHub): the demo app on a
 * production build, on a computer and a phone, light and dark. They check nothing: they're for looking.
 * The screens are listed in pictures/screens.ts. See pictures/README.md.
 */
const PORT = Number(process.env.E2E_PORT ?? 3200);
const computer = { ...devices["Desktop Chrome"], channel: "chrome", viewport: { width: 1440, height: 900 } };
const phone = { ...devices["Pixel 7"], channel: "chrome" };

export default defineConfig({
  testDir: "./pictures",
  testMatch: "take.ts",
  outputDir: "./pictures/output/failed",
  fullyParallel: true,
  retries: 0,
  reporter: [["list"]],
  use: { baseURL: `http://localhost:${PORT}` },
  projects: [
    { name: "computer-light", use: { ...computer, colorScheme: "light" } },
    { name: "computer-dark", use: { ...computer, colorScheme: "dark" } },
    { name: "phone-light", use: { ...phone, colorScheme: "light" } },
    { name: "phone-dark", use: { ...phone, colorScheme: "dark" } },
  ],
  webServer: {
    command: `pnpm build && pnpm start --port ${PORT}`,
    url: `http://localhost:${PORT}`,
    env: { NEXT_PUBLIC_API_URL: "" }, // the demo's data, never a server
    reuseExistingServer: !process.env.CI,
    timeout: 600_000,
  },
});
