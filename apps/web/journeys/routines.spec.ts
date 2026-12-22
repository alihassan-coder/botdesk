import { newPerson, signUp, skipSetup } from "./steps/account";
import { makeBot } from "./steps/bots";
import { reads } from "./steps/chat";
import { connectAi } from "./steps/keys";
import { openSidebar } from "./steps/navigation";
import { makeRoutine, openRoutines, routine, runNow } from "./steps/routines";
import { expect, test } from "./journey";

test("Someone makes a routine and runs it now", async ({ page, ai }) => {
  const job = "Sum up yesterday's sales in one line";
  await ai.willAnswer({ hears: job, then: { say: "Yesterday: 212 loaves, 1,480 euros." } });
  await signUp(page, newPerson("Maya"));
  await skipSetup(page);
  await connectAi(page, ai);
  await makeBot(page, { name: "Nova", role: "Bookkeeper" });

  await makeRoutine(page, "Morning numbers", job);
  await expect(routine(page, "Morning numbers")).toContainText("Weekdays at 9 AM");
  await runNow(page, "Morning numbers");

  await test.step("Finds the answer in the chat with Nova", async () => {
    await openSidebar(page);
    await page.getByRole("link", { name: /^Nova/ }).click();
    await reads(page, "Nova", /^Routine: Morning numbers$/);
    await reads(page, "Nova", "Yesterday: 212 loaves, 1,480 euros.");
  });
  await test.step("The routine says its last run worked", async () => {
    await openRoutines(page);
    await expect(routine(page, "Morning numbers")).toContainText("Last run worked");
  });
});
