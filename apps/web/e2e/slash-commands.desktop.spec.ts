import { expect, test } from "./fixtures";

/* Slash commands in real Chrome, on the demo data: the / list, a task command, and the app commands. */

const box = (page: import("@playwright/test").Page) => page.getByRole("textbox", { name: "Message Chief" });

test("typing / lists every command with what it does, and letters narrow it", async ({ page }) => {
  await page.goto("/chat/t_chief");
  await box(page).fill("/");
  const list = page.getByRole("listbox", { name: "Slash commands" });
  await expect(list).toBeVisible();
  await expect(list.getByRole("option")).toHaveCount(9);
  await expect(list.getByRole("option").first()).toContainText("/help");
  await expect(list).toContainText("Decisions, open questions and next steps");

  await box(page).pressSequentially("rese");
  await expect(list.getByRole("option")).toHaveCount(1);
  await expect(list.getByRole("option")).toContainText("/research");
});

test("a task command is picked, gets your words and is sent for the bot", async ({ page }) => {
  await page.goto("/chat/t_chief");
  await box(page).pressSequentially("/summ");
  await box(page).press("Enter");
  await expect(box(page)).toHaveValue("/summarize ");

  await box(page).pressSequentially("the launch dates");
  await box(page).press("Enter");
  await expect(box(page)).toHaveValue("");
  await expect(page.getByText("/summarize the launch dates")).toBeVisible();
});

test("/help shows every command, and picking one puts it in the box", async ({ page }) => {
  await page.goto("/chat/t_chief");
  await box(page).fill("/help");
  await box(page).press("Enter");
  const help = page.getByRole("dialog", { name: "Slash commands" });
  await expect(help).toBeVisible();
  await help.getByRole("button", { name: /\/remember/ }).click();
  await expect(help).toBeHidden();
  await expect(box(page)).toHaveValue("/remember ");
});

test("/approvals opens the Approvals page", async ({ page }) => {
  await page.goto("/chat/t_chief");
  await box(page).fill("/approvals");
  await box(page).press("Enter");
  await expect(page).toHaveURL(/\/approvals$/);
});

test("/routine opens a new routine for this bot with your words", async ({ page }) => {
  await page.goto("/chat/t_chief");
  await box(page).fill("/routine check my inbox every morning");
  await box(page).press("Enter");
  await expect(page).toHaveURL(/\/routines\/new\?/);
  await expect(page.getByText("check my inbox every morning")).toBeVisible();
});

test("/forget opens this bot's memories, searched for your words", async ({ page }) => {
  await page.goto("/chat/t_chief");
  await box(page).fill("/forget my old address");
  await box(page).press("Enter");
  await expect(page).toHaveURL(/\/settings\/memory\?/);
  await expect(page.getByRole("searchbox", { name: "Search what Chief remembers" })).toHaveValue("my old address");
});

test("/new starts a fresh conversation without deleting anything", async ({ page }) => {
  await page.goto("/chat/t_chief");
  const earlier = page.getByText(/The 36 drafts are sitting in the queue/);
  await expect(earlier).toBeVisible();

  await box(page).fill("/new");
  await box(page).press("Enter");

  await expect(page.getByText("New conversation", { exact: true })).toBeVisible();
  await expect(page.getByText(/Chief won't read the messages above. What it remembers stays./)).toBeVisible();
  // Nothing was deleted: what was said before is still in the chat.
  await expect(earlier).toBeAttached();
});
