import { nameOrganization, newPerson, signIn, signUp, skipSetup } from "./steps/account";
import { makeBot } from "./steps/bots";
import { botIsDone, conversation, reads, say } from "./steps/chat";
import { connectAi } from "./steps/keys";
import { expect, test } from "./journey";

/* The first ten minutes, on a computer and on a phone (playwright.journeys.config.ts runs it on both). */

test("Someone new signs up, connects an AI key, makes a bot and gets an answer that lasts", async ({ page, friendsPage, ai }) => {
  const maya = newPerson("Maya");
  const question = "Suggest three names for my bakery";
  await ai.willAnswer({
    hears: question,
    then: { first: "Three names that smell of bread: ", say: "Crumb, Early Riser and The Daily Loaf." },
  });

  await signUp(page, maya);
  await nameOrganization(page, "Corner Bakery");
  await skipSetup(page);
  await connectAi(page, ai);
  await makeBot(page, { name: "Nova", role: "Copywriter" });
  await say(page, "Nova", question);

  await test.step("Reads the answer while it's still being written", async () => {
    const unfinished = conversation(page, "Nova").getByText(/^Three names that smell/);
    await expect(unfinished).toBeVisible();
    await expect(unfinished).not.toContainText("Crumb");
    await expect(page.getByRole("button", { name: "Stop replying" })).toBeVisible();
  });
  await ai.carryOn();
  const answer = "Three names that smell of bread: Crumb, Early Riser and The Daily Loaf.";
  await reads(page, "Nova", answer);
  await botIsDone(page);

  await test.step("Reloads the page, and it's all still there", async () => {
    await page.reload();
    await expect(conversation(page, "Nova").getByText(question, { exact: true })).toBeVisible();
    await expect(conversation(page, "Nova").getByText(answer)).toBeVisible();
    await botIsDone(page);
  });

  // This browser keeps a copy of its chats; another device only has what BotDesk saved.
  await signIn(friendsPage, maya);
  await test.step("Opens the chat there, and it's all there too", async () => {
    await friendsPage.goto(page.url());
    await expect(conversation(friendsPage, "Nova").getByText(question, { exact: true })).toBeVisible();
    await expect(conversation(friendsPage, "Nova").getByText(answer)).toBeVisible();
  });
});
