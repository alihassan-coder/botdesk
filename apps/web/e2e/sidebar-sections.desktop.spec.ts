import { expect, test } from "./fixtures";

/* The sidebar's sections fold with one click, like VS Code's side bar, and stay folded after a reload. */

test("folding Bots hides its chats until it's opened again, even after a reload", async ({ page }) => {
  await page.goto("/chat/t_chief");
  const bots = page.getByRole("button", { name: /^Bots/ });
  await expect(page.getByRole("link", { name: /Inbox Manager/ }).first()).toBeVisible();

  await bots.click();
  await expect(bots).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("link", { name: /Inbox Manager/ }).first()).toBeHidden();

  await page.reload();
  await expect(page.getByRole("button", { name: /^Bots/ })).toHaveAttribute("aria-expanded", "false");

  await page.getByRole("button", { name: /^Bots/ }).click();
  await expect(page.getByRole("link", { name: /Inbox Manager/ }).first()).toBeVisible();
});

test("folding Workspace hides the page links, and the icon rail still shows them", async ({ page }) => {
  await page.goto("/chat/t_chief");
  await page.getByRole("button", { name: /^Workspace/ }).click();
  await expect(page.getByRole("link", { name: "Routines" })).toBeHidden();

  await page.keyboard.press("Control+b");
  await expect(page.getByRole("link", { name: "Routines" })).toBeVisible();
});
