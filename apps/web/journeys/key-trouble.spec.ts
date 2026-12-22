import { newPerson, signUp, skipSetup } from "./steps/account";
import { makeBot } from "./steps/bots";
import { botIsDone, reads, readsWhatWentWrong, say } from "./steps/chat";
import { connectAi, submitKey } from "./steps/keys";
import { expect, test } from "./journey";

/* Keys get mistyped, expire and run out of money. BotDesk says which it was, and where to put it right. */

const WHERE_TO_FIX_IT = /Settings.*Models & keys/;

test("A mistyped key is refused on the spot, in plain words", async ({ page, ai }) => {
  await signUp(page, newPerson("Maya"));
  await skipSetup(page);
  await test.step("Pastes only half the key", async () => {
    const dialog = await submitKey(page, ai, ai.key.slice(0, 20));
    await expect(dialog.getByText(/key didn't work/).first()).toBeVisible();
    await expect(dialog.getByLabel("Base URL")).toHaveValue(ai.baseUrl); // nothing to type again but the key
  });
});

test("The AI company stops accepting the key: the chat says so, and what to do", async ({ page, ai }) => {
  await signUp(page, newPerson("Maya"));
  await skipSetup(page);
  await connectAi(page, ai);
  await makeBot(page, { name: "Nova", role: "Assistant" });

  await ai.startsRefusing("wrong-key");
  await say(page, "Nova", "Good morning");
  await readsWhatWentWrong(page, "Nova", /refused the (API )?key/, WHERE_TO_FIX_IT);
  await botIsDone(page);
});

test("The AI account runs out of credit: the chat says so, and works again once it's topped up", async ({ page, ai }) => {
  await signUp(page, newPerson("Maya"));
  await skipSetup(page);
  await connectAi(page, ai);
  await makeBot(page, { name: "Nova", role: "Assistant" });

  await ai.startsRefusing("out-of-credit");
  await say(page, "Nova", "Good morning");
  await readsWhatWentWrong(page, "Nova", /out of credit/, WHERE_TO_FIX_IT);
  await botIsDone(page);

  await test.step("Tops up the account and asks again", async () => {
    await ai.acceptsAgain();
    await ai.willAnswer({ hears: "Are you back", then: { say: "I am. Good morning, Maya." } });
    await say(page, "Nova", "Are you back?");
    await reads(page, "Nova", "I am. Good morning, Maya.");
  });
});
