import { defineConfig } from "@playwright/test";

/*
 * The desktop app's tests (`pnpm test`, after `pnpm build`):
 * - tests/rules.spec.ts checks the fixed rules (addresses, the bridge's messages) as plain functions;
 * - tests/app.spec.ts opens the real app with Playwright's Electron support, one at a time.
 * Nothing here touches the network: the "servers" are tiny local ones the tests start.
 */
export default defineConfig({
  testDir: "tests",
  workers: 1,
  timeout: 60_000,
  reporter: "list",
});
