import { expect, test, type Locator, type Page } from "@playwright/test";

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

/** The chat's explanation when an answer couldn't be given: what happened, and where to put it right. */
export async function readsWhatWentWrong(page: Page, title: string, whatHappened: RegExp, whereToFixIt: RegExp) {
  await test.step(`Reads what went wrong (${whatHappened.source}) and what to do`, async () => {
    await expect(conversation(page, title)).toContainText(whatHappened);
    await expect(conversation(page, title)).toContainText(whereToFixIt);
  }, { box: true });
}

/** The card a bot shows before it does something that needs a yes. */
export const approvalCard = (page: Page, title: string) => conversation(page, title).getByRole("group", { name: /^Approval/ });

export async function deny(page: Page, card: Locator) {
  await test.step("Says no", async () => {
    await card.getByRole("button", { name: "Deny" }).click();
    // The card may first offer to say what was wrong; saying nothing is fine.
    const decided = card.getByText(/denied by you/i);
    const back = card.getByRole("button", { name: "Back" });
    await expect(decided.or(back)).toBeVisible();
    if (await back.isVisible()) await card.getByRole("button", { name: "Deny" }).click();
    await expect(decided).toBeVisible();
  }, { box: true });
}

/** The line under the newest reply that says what was checked; opened, it lists what was done and how BotDesk knows. */
export async function openReceipt(page: Page, title: string, summary: RegExp): Promise<Locator> {
  await conversation(page, title).getByRole("button", { name: summary }).last().click();
  return conversation(page, title).getByRole("list", { name: /what was done/i });
}

/** The bot has nothing left to say: the Stop button is gone. */
export async function botIsDone(page: Page) {
  await expect(page.getByRole("button", { name: "Stop replying" })).toBeHidden();
}
