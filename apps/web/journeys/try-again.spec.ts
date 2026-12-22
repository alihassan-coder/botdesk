import { newPerson, signUp, skipSetup } from "./steps/account";
import { makeBot } from "./steps/bots";
import { botIsDone, conversation, say } from "./steps/chat";
import { connectAi } from "./steps/keys";
import { expect, test } from "./journey";

test("A reply fails; Try again brings the answer, once, without typing it again", async ({ page, ai }) => {
  const question = "How long do we proof the sourdough?";
  const answer = "Twelve hours in the fridge.";
  await ai.willAnswer({ hears: question, then: { say: answer } });
  await signUp(page, newPerson("Maya"));
  await skipSetup(page);
  await connectAi(page, ai);
  await makeBot(page, { name: "Nova", role: "Baker" });
  const chat = conversation(page, "Nova");
  const tryAgain = chat.getByRole("button", { name: "Try again" });

  await ai.startsRefusing("overloaded");
  await say(page, "Nova", question);
  await expect(tryAgain).toBeVisible();

  await ai.acceptsAgain();
  await tryAgain.click();
  const answeredOnce = async () => {
    await expect(chat.getByText(answer)).toBeVisible();
    await botIsDone(page);
    await expect(tryAgain).toBeHidden();
    await expect(chat.getByText(answer)).toHaveCount(1);
    await expect(chat.getByText(question, { exact: true })).toHaveCount(1);
  };
  await test.step("Reads one question and one answer, and nothing about what went wrong", answeredOnce);
  await test.step("Reloads the page, and it's still that way", async () => {
    await page.reload();
    await answeredOnce();
  });
});
