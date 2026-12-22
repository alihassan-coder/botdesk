import { expect, test, type Page } from "@playwright/test";
import { fillSignUp, type Person } from "./account";
import { openSettings, startNew } from "./navigation";

/** Invites someone and returns the link the dialog shows once. */
export async function invite(page: Page, friend: Person): Promise<string> {
  return test.step(`Invites ${friend.name}`, async () => {
    await openSettings(page, "members");
    await page.getByRole("button", { name: "Invite", exact: true }).click();
    await page.getByRole("dialog", { name: "Invite someone" }).getByLabel("Email").fill(friend.email);
    await page.getByRole("button", { name: "Send invite" }).click();
    const sent = page.getByRole("dialog", { name: "Invite sent" });
    const link = await sent.getByRole("textbox", { name: "Invite link" }).inputValue();
    await sent.getByRole("button", { name: "Done" }).click();
    return link;
  }, { box: true });
}

/** Opens the invite as someone with no account yet, and joins. */
export async function joinWith(page: Page, link: string, friend: Person) {
  await test.step(`${friend.name} joins with the invite`, async () => {
    await page.goto(link);
    await page.getByRole("link", { name: "Create an account" }).click();
    await fillSignUp(page, friend);
    await expect(page).toHaveURL(/\/home$/);
  }, { box: true });
}

export async function startGroup(page: Page, name: string, members: string[]) {
  await test.step(`Starts a group, ${name}, with ${members.join(" and ")}`, async () => {
    await startNew(page, "New group");
    const dialog = page.getByRole("dialog", { name: "New group" });
    await dialog.getByLabel("Name").fill(name);
    for (const member of members) await dialog.getByRole("checkbox", { name: new RegExp(member) }).click();
    await dialog.getByRole("button", { name: "Create", exact: true }).click();
    await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  }, { box: true });
}
