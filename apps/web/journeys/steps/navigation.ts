import type { Page } from "@playwright/test";

/** On a phone the sidebar waits behind a button, and a chat fills the screen. */
const isPhone = (page: Page) => (page.viewportSize()?.width ?? 0) < 768;

/** The way to each settings page: what you click, in order, after Settings. */
const SETTINGS_PAGES = {
  keys: ["Models & keys"],
  members: ["Members"],
} as const;

export async function openSidebar(page: Page) {
  if (!isPhone(page)) return;
  const back = page.getByRole("link", { name: "Back to bots" });
  if (await back.isVisible()) await back.click();
  await page.getByRole("button", { name: /^(Menu|Toggle Sidebar)$/ }).click();
}

export async function openSettings(page: Page, which: keyof typeof SETTINGS_PAGES) {
  await openSidebar(page);
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  const sections = page.getByRole("navigation", { name: "Settings sections" });
  for (const label of SETTINGS_PAGES[which]) await sections.getByRole("link", { name: label }).click();
}

/** The sidebar's New button: a bot, or a group. */
export async function startNew(page: Page, what: "New bot" | "New group") {
  await openSidebar(page);
  await page.getByRole("button", { name: "New", exact: true }).click();
  await page.getByRole("menuitem", { name: what }).click();
}

/** A bot's details beside its chat: in view on a desktop, a sheet on a phone. */
export async function openDetails(page: Page, tab: "Details" | "Tools" | "Routines") {
  const tabs = page.getByRole("tab", { name: tab, exact: true });
  if (!(await tabs.isVisible())) await page.getByRole("button", { name: "Details" }).click();
  await tabs.click();
}
