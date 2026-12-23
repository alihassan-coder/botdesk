import { expect, test, type Page } from "@playwright/test";
import { openDetails, startNew } from "./navigation";

/** Makes a bot, on the stand-in's model unless it says another, and lands in its chat. */
export async function makeBot(page: Page, bot: { name: string; role: string; model?: RegExp }) {
  await test.step(`Makes a bot, ${bot.name}`, async () => {
    await startNew(page, "New bot");
    await page.getByRole("textbox", { name: "Name" }).fill(bot.name);
    await page.getByRole("textbox", { name: "Role" }).fill(bot.role);
    await page.getByRole("combobox", { name: "Model" }).click();
    await page.getByRole("option", { name: bot.model ?? /^stand-in-large/ }).click();
    await page.getByRole("button", { name: "Create bot" }).click();
    await expect(page.getByRole("heading", { name: bot.name, level: 1 })).toBeVisible();
  }, { box: true });
}

/** The demo app has tools that touch nothing real: a pretend outbox, an inbox, notes. */
export async function letItUseTheDemoApp(page: Page) {
  await test.step("Lets the bot use the demo app", async () => {
    await openDetails(page, "Tools");
    const demo = page.getByRole("switch", { name: "Use Demo" });
    await demo.click();
    await expect(demo).toBeChecked();
  }, { box: true });
}
