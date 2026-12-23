import { newPerson, signUp, skipSetup } from "./steps/account";
import { makeBot } from "./steps/bots";
import { botIsDone, conversation, reads, say } from "./steps/chat";
import { connectAi } from "./steps/keys";
import { expect, test } from "./journey";

test("A big question is read by helpers at the same time, and the bot writes one answer", async ({ page, ai }) => {
  const question = "Which is cheaper for our bakery, Xero or Sage?";
  const helpers = [
    { looking_for: "Xero: price a month", task: "Find out what Xero costs a month." },
    { looking_for: "Sage: price a month", task: "Find out what Sage costs a month." },
  ];
  await ai.willAnswer(
    { bot: "Nova", hears: "Xero costs 16 pounds.", then: { say: "Xero is cheaper: 16 pounds a month, against 18 for Sage." } },
    { bot: "Nova", hears: question, then: { use: "web__helpers", with: { helpers } } },
    { hears: "what Xero costs", then: { say: "Xero costs 16 pounds." } },
    { hears: "what Sage costs", then: { first: "Sage costs ", say: "18 pounds." } },
  );
  await signUp(page, newPerson("Maya"));
  await skipSetup(page);
  await connectAi(page, ai);
  await makeBot(page, { name: "Nova", role: "Researcher" });

  await say(page, "Nova", question);
  const line = conversation(page, "Nova").getByRole("button", { name: /helpers/ });
  await test.step("Watches both at work: one is back, the other still reading", async () => {
    await expect(line).toHaveText(/Reading with 2 helpers · 1 of 2 done/);
    const each = conversation(page, "Nova").getByRole("listitem");
    await expect(each.filter({ hasText: "Xero: price a month" })).toContainText("Done");
    await expect(each.filter({ hasText: "Sage: price a month" })).toContainText("Working");
  });

  await ai.carryOn();
  await reads(page, "Nova", "Xero is cheaper: 16 pounds a month, against 18 for Sage.");
  await botIsDone(page);
  await test.step("The line has folded, and is still there after coming back", async () => {
    await expect(line).toHaveAttribute("aria-expanded", "false");
    await page.reload();
    await expect(line).toHaveText(/Looked into it with 2 helpers/);
    await expect(conversation(page, "Nova").getByText("Sage: price a month")).toBeHidden();
  });
});
