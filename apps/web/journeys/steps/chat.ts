import { expect, test, type Page } from "@playwright/test";

/** A chat's messages. The chat list beside it shows the newest one too, so look here. */
export const conversation = (page: Page, title: string) => page.getByRole("region", { name: `Conversation with ${title}` });

export async function say(page: Page, title: string, words: string) {
  await test.step(`Writes to ${title}: "${words}"`, async () => {
    await page.getByRole("textbox", { name: `Message ${title}` }).fill(words);
    await page.getByRole("button", { name: "Send", exact: true }).click();
    await expect(conversation(page, title).getByText(words, { exact: true })).toBeVisible();
  }, { box: true });
}

export async function reads(page: Page, title: string, words: string | RegExp) {
  await test.step(`Reads in ${title}'s chat: ${words}`, async () => {
    await expect(conversation(page, title).getByText(words)).toBeVisible();
  }, { box: true });
}

/** The bot has nothing left to say: the Stop button is gone. */
export async function botIsDone(page: Page) {
  await expect(page.getByRole("button", { name: "Stop replying" })).toBeHidden();
}
