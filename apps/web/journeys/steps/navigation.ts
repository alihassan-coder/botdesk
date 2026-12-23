import { expect, type Page } from "@playwright/test";

/** On a phone the sidebar waits behind a button, and a chat fills the screen. The desktop app's window has no set size. */
const isPhone = (page: Page) => (page.viewportSize()?.width ?? Infinity) < 768;

/** Each settings page, and the place it's under when Settings groups its pages. */
const SETTINGS_PAGES = {
  keys: { page: /^Models & keys/, place: /^AI\b/ },
  members: { page: /^(Members|People)/, place: /^Your team/ },
};

export async function openSidebar(page: Page) {
  if (!isPhone(page)) return;
  const back = page.getByRole("link", { name: "Back to bots" });
  if (await back.isVisible()) await back.click();
  await page.getByRole("button", { name: /^(Menu|Toggle Sidebar)$/ }).click();
}

export async function openSettings(page: Page, which: keyof typeof SETTINGS_PAGES) {
  await openSidebar(page);
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  const sections = page.getByRole("navigation", { name: /settings/i });
  const place = sections.getByRole("link", { name: SETTINGS_PAGES[which].place });
  const link = sections.getByRole("link", { name: SETTINGS_PAGES[which].page });
  await expect(place.or(link).first()).toBeVisible();
  if (!(await link.isVisible())) await place.click();
  await link.click();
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
