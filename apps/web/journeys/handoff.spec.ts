import { newPerson, signUp, skipSetup } from "./steps/account";
import { makeBot } from "./steps/bots";
import { botIsDone, conversation, reads, say } from "./steps/chat";
import { connectAi } from "./steps/keys";
import { expect, test } from "./journey";

test("A bot hands work to another bot, and the answer comes back", async ({ page, ai }) => {
  const task = "Find out how much flour we have left";
  await ai.willAnswer(
    { bot: "Nova", hears: "<task-results>", then: { say: "Scout counted: 12 kilos of flour. Enough until Thursday." } },
    { bot: "Nova", hears: "Can we bake until the weekend?", then: { use: "team__handoff", with: { bot: "@scout", task } } },
    { bot: "Scout", hears: task, then: { say: "There are 12 kilos of flour in the store room." } },
  );
  await signUp(page, newPerson("Maya"));
  await skipSetup(page);
  await connectAi(page, ai);
  await makeBot(page, { name: "Scout", role: "Stock keeper" });
  await makeBot(page, { name: "Nova", role: "Planner" });

  await say(page, "Nova", "Can we bake until the weekend?");
  await test.step("Sees who got the work, and that it's done", async () => {
    const card = conversation(page, "Nova").getByRole("article", { name: "Nova handed a task to Scout" });
    await expect(card).toContainText(task);
    await expect(card).toContainText("Done");
  });
  await reads(page, "Nova", "Scout counted: 12 kilos of flour. Enough until Thursday.");
  await botIsDone(page);
});
