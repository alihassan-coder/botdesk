import type { Page } from "@playwright/test";
import { newPerson, signUp, skipSetup } from "./steps/account";
import type { AiAccount } from "./steps/ai";
import { letItUseTheDemoApp, makeBot } from "./steps/bots";
import { botIsDone, conversation, reads, say } from "./steps/chat";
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
  const card = conversation(page, "Nova").getByRole("group", { name: "Approval: Send an email" });
  await test.step("Sees exactly what the bot wants to send", async () => {
    await expect(card).toContainText(EMAIL.to);
    await expect(card).toContainText(EMAIL.body);
    await expect(page.getByRole("link", { name: "Approvals, 1 waiting" })).toBeVisible();
  });
  return card;
}

test("A bot asks before it sends an email; approved, it's sent", async ({ page, ai }) => {
  const card = await askForAnEmail(page, ai);
  await test.step("Approves it", async () => {
    await card.getByRole("button", { name: "Approve", exact: true }).click();
    await expect(card).toContainText("Approved by you");
  });
  await reads(page, "Nova", "Sent. Sam knows about lunch.");
  await expect(page.getByRole("link", { name: "Approvals", exact: true })).toBeVisible();
  await botIsDone(page);
});

test("A bot asks before it sends an email; denied, it doesn't, and carries on", async ({ page, ai }) => {
  const card = await askForAnEmail(page, ai);
  await test.step("Says no", async () => {
    await card.getByRole("button", { name: "Deny" }).click();
    await expect(card).toContainText("Denied by you");
  });
  await reads(page, "Nova", "All right, I won't send it. Shall I keep the text as a note?");
  await botIsDone(page);
});
