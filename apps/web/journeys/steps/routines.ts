import { expect, test, type Page } from "@playwright/test";
import { openSidebar } from "./navigation";

export const routine = (page: Page, name: string) => page.getByRole("article", { name });

export async function openRoutines(page: Page) {
  await openSidebar(page);
  await page.getByRole("link", { name: "Routines", exact: true }).click();
}

export async function makeRoutine(page: Page, name: string, whatToDo: string) {
  await test.step(`Makes a routine, ${name}`, async () => {
    await openRoutines(page);
    await page.getByRole("link", { name: "New routine" }).click();
    await page.getByRole("textbox", { name: "Name" }).fill(name);
    await page.getByRole("textbox", { name: /^What (to do|it does)/ }).fill(whatToDo);
    await page.getByRole("button", { name: "Save routine" }).click();
    await expect(routine(page, name)).toBeVisible();
  }, { box: true });
}

export async function runNow(page: Page, name: string) {
  await test.step(`Runs ${name} now`, async () => {
    await routine(page, name).getByRole("button", { name: "Run now" }).click();
    await expect(page.getByText(new RegExp(`${name}.* is running`))).toBeVisible();
  }, { box: true });
}
