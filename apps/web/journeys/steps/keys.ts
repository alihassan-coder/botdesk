import { expect, test, type Page } from "@playwright/test";
import type { AiAccount } from "./ai";
import { openSettings } from "./navigation";

/** The AI company's name, as the person types it. */
export const AI_NAME = "Our AI server";

/** Fills in Settings → Models & keys → Custom server and presses "Check and save". */
export async function submitKey(page: Page, ai: AiAccount, key = ai.key) {
  await openSettings(page, "keys");
  await page.getByRole("button", { name: "Custom server" }).click();
  const dialog = page.getByRole("dialog", { name: /custom server/i });
  await dialog.getByLabel("Name").fill(AI_NAME);
  await dialog.getByLabel("Base URL").fill(ai.baseUrl);
  await dialog.getByRole("textbox", { name: "API key" }).fill(key);
  await dialog.getByRole("button", { name: "Check and save" }).click();
  return dialog;
}

export async function connectAi(page: Page, ai: AiAccount) {
  await test.step("Connects an AI key", async () => {
    await submitKey(page, ai);
    await expect(page.getByText(new RegExp(`${AI_NAME} is connected`))).toBeVisible();
  }, { box: true });
}
