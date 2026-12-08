/**
 * Renders explore.html to PNGs, one per section (2×). Motion is turned off, so every bot
 * shows its still face and the team scene shows the approval moment. Run from the repo root:
 *   node docs/design/avatars/tools/render.mjs [section]
 * Uses Playwright from apps/web and the installed Chrome.
 */
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(here, "../../../../apps/web/package.json"));
const { chromium } = require("@playwright/test");

const browser = await chromium.launch({ channel: "chrome" });
const page = await browser.newPage({ deviceScaleFactor: 2, viewport: { width: 1440, height: 1000 }, reducedMotion: "reduce" });
await page.goto(pathToFileURL(join(here, "..", "explore.html")).href, { waitUntil: "networkidle" });
await page.evaluate(() => document.fonts.ready);
await page.waitForTimeout(400);
const only = process.argv[2];
const sections = { hero: "header.hero", faces: "#faces", trick: "#trick", team: "#team", app: "#app", maker: "#maker" };
for (const [name, sel] of Object.entries(sections)) {
  if (only && only !== name) continue;
  const el = page.locator(sel);
  await el.scrollIntoViewIfNeeded();
  await page.waitForTimeout(300);
  await el.screenshot({ path: join(here, "..", `${name}.png`) });
}
await browser.close();
console.log("rendered");
