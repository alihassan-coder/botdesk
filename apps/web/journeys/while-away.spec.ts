import { newPerson, signIn, signUp, skipSetup } from "./steps/account";
import { letItUseTheDemoApp, makeBot } from "./steps/bots";
import { connectAi } from "./steps/keys";
import { makeRoutine, routine, runNow } from "./steps/routines";
import { expect, test } from "./journey";

test("A routine did something while its owner was away: Home says what", async ({ page, friendsPage, ai }) => {
  const maya = newPerson("Maya");
  const job = "Write down what to order for tomorrow";
  await ai.willAnswer(
    { hears: '"saved": true', then: { say: "It's in the notes." } },
    { hears: job, then: { use: "demo__create_note", with: { title: "Flour and salt", body: "20 kilos of flour, 1 of salt." } } },
  );
  await signUp(page, maya);
  await skipSetup(page);
  await connectAi(page, ai);
  await makeBot(page, { name: "Nova", role: "Stock keeper" });
  await letItUseTheDemoApp(page);
  await makeRoutine(page, "Tomorrow's order", job);
  await runNow(page, "Tomorrow's order");
  await expect(routine(page, "Tomorrow's order")).toContainText(/last run worked/i);

  await signIn(friendsPage, maya);
  await test.step("Home says what was done while she was away", async () => {
    const report = friendsPage.getByRole("region", { name: /while you were away.*\b1 done/i });
    await expect(report).toContainText("Tomorrow's order");
    await expect(report.getByRole("list", { name: /what it did/i })).toContainText("Flour and salt");
  });
});
