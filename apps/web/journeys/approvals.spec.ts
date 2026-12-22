import type { Page } from "@playwright/test";
import { newPerson, signUp, skipSetup } from "./steps/account";
import type { AiAccount } from "./steps/ai";
import { letItUseTheDemoApp, makeBot } from "./steps/bots";
import { approvalCard, botIsDone, deny, openReceipt, reads, say } from "./steps/chat";
import { connectAi } from "./steps/keys";
import { expect, test } from "./journey";

/* A bot wants to send an email. New bots ask first, so nothing leaves BotDesk until a person says yes. */

const REQUEST = "Tell Sam that lunch is at noon";
const EMAIL = { to: "sam@example.com", subject: "Lunch", body: "Lunch is at noon on Friday." };

async function askForAnEmail(page: Page, ai: AiAccount) {
  await ai.willAnswer(
    { hears: REQUEST, then: { use: "demo__send_email", with: EMAIL } },
    { hears: '"sent": true', then: { say: "Sent. Sam knows about lunch." } },
    { hears: "denied this action", then: { say: "All right, I won't send it. Shall I keep the text as a note?" } },
  );
  await signUp(page, newPerson("Maya"));
  await skipSetup(page);
  await connectAi(page, ai);
  await makeBot(page, { name: "Nova", role: "Assistant" });
  await letItUseTheDemoApp(page);
  await say(page, "Nova", REQUEST);
  const card = approvalCard(page, "Nova");
  await test.step("Sees exactly what the bot wants to send", async () => {
    await expect(card).toContainText(EMAIL.to);
    await expect(card).toContainText(EMAIL.body);
    await expect(page.getByRole("link", { name: /^Approvals.*\b1\b/ })).toBeVisible();
  });
  return card;
}

test("A bot asks before it sends an email; approved, it's sent, and the receipt says so", async ({ page, ai }) => {
  const card = await askForAnEmail(page, ai);
  await test.step("Approves it", async () => {
    await card.getByRole("button", { name: "Approve", exact: true }).click();
    await expect(card).toContainText(/approved by you/i);
  });
  await reads(page, "Nova", "Sent. Sam knows about lunch.");
  await expect(page.getByRole("link", { name: "Approvals", exact: true })).toBeVisible();
  await botIsDone(page);
  await test.step("Opens the receipt under the reply: BotDesk looked for the email itself, and found it", async () => {
    const proof = await openReceipt(page, "Nova", /\b1 confirmed/);
    await expect(proof).toContainText(EMAIL.to);
    await expect(proof).toContainText(/BotDesk found it/);
  });
});

test("A bot asks before it sends an email; denied, it doesn't, and carries on", async ({ page, ai }) => {
  const card = await askForAnEmail(page, ai);
  await deny(page, card);
  await reads(page, "Nova", "All right, I won't send it. Shall I keep the text as a note?");
  await botIsDone(page);
});
