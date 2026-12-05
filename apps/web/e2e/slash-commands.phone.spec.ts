import { expect, test } from "./fixtures";

/* Slash commands on a phone (Pixel 7 size): the list fits the screen and a tap picks a command. */

test("the / list fits a phone screen, and tapping a command puts it in the box", async ({ page }) => {
  await page.goto("/chat/t_chief");
  const box = page.getByRole("textbox", { name: "Message Chief" });
  await box.fill("/");

  const list = page.getByRole("listbox", { name: "Slash commands" });
  await expect(list).toBeVisible();
  const screenWidth = page.viewportSize()!.width;
  const bounds = (await list.boundingBox())!;
  expect(bounds.x).toBeGreaterThanOrEqual(0);
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(screenWidth);
  // Nothing on the page scrolls sideways.
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

  await list.getByRole("option", { name: /\/summarize/ }).click();
  await expect(box).toHaveValue("/summarize ");
  await box.pressSequentially("the dates");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("/summarize the dates")).toBeVisible();
});

test("/new on a phone shows the new conversation line", async ({ page }) => {
  await page.goto("/chat/t_chief");
  const box = page.getByRole("textbox", { name: "Message Chief" });
  await box.fill("/new");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("New conversation", { exact: true })).toBeVisible();
  await expect(page.getByText(/Chief won't read the messages above/)).toBeVisible();
});
