import { nameOrganization, newPerson, signUp, skipSetup } from "./steps/account";
import { makeBot } from "./steps/bots";
import { botIsDone, conversation, reads, say } from "./steps/chat";
import { connectAi } from "./steps/keys";
import { invite, joinWith, startGroup } from "./steps/members";
import { openSidebar } from "./steps/navigation";
import { expect, test } from "./journey";

test("A friend is invited and joins: they share the group, and private chats stay private", async ({ page, friendsPage, ai }) => {
  const omar = newPerson("Omar");
  await ai.willAnswer(
    { hears: "surprise party", then: { say: "My lips are sealed." } },
    { hears: "opening hours", then: { say: "We open at seven, every day but Monday." } },
    { hears: "Thanks", then: { say: "You're welcome." } },
  );

  await signUp(page, newPerson("Maya"));
  await nameOrganization(page, "Corner Bakery");
  await skipSetup(page);
  await connectAi(page, ai);
  await makeBot(page, { name: "Nova", role: "Assistant" });
  await say(page, "Nova", "Help me plan a surprise party for Omar");
  await reads(page, "Nova", "My lips are sealed.");
  await botIsDone(page);
  const privateChat = page.url();

  const link = await invite(page, omar);
  await joinWith(friendsPage, link, omar);
  await page.reload(); // the list of people is read when the app opens
  await startGroup(page, "Shop floor", ["Nova", "Omar"]);
  await say(page, "Shop floor", "What are our opening hours?");
  await reads(page, "Shop floor", "We open at seven, every day but Monday.");

  await test.step("Omar finds the group and reads all of it", async () => {
    await friendsPage.reload();
    await openSidebar(friendsPage);
    await friendsPage.getByRole("link", { name: /Shop floor/ }).click();
    await expect(conversation(friendsPage, "Shop floor").getByText("What are our opening hours?", { exact: true })).toBeVisible();
    await expect(conversation(friendsPage, "Shop floor").getByText("We open at seven, every day but Monday.")).toBeVisible();
  });
  await test.step("Omar writes there, and Maya sees it without reloading", async () => {
    await say(friendsPage, "Shop floor", "Thanks, that helps");
    await expect(conversation(page, "Shop floor").getByText("Thanks, that helps", { exact: true })).toBeVisible();
  });
  await test.step("Maya's own chat with Nova isn't there for Omar, even with its address", async () => {
    await friendsPage.goto(privateChat);
    await expect(friendsPage.getByRole("heading", { name: /chat (doesn't exist|isn't)/ })).toBeVisible();
    await expect(friendsPage.getByText(/surprise party|My lips are sealed/)).toHaveCount(0);
  });
});
