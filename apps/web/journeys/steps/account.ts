import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { WEB_URL } from "../addresses";

export type Person = { name: string; email: string; password: string };

/** Someone BotDesk has never met. */
export function newPerson(name: string): Person {
  return { name, email: `${name.toLowerCase()}.${randomUUID().slice(0, 8)}@example.com`, password: `${name}-likes-long-passwords` };
}

const setupQuestion = (page: Page) => page.getByRole("textbox", { name: "Organization name" });

export async function signUp(page: Page, person: Person) {
  await test.step(`${person.name} signs up`, async () => {
    await page.goto(`${WEB_URL}/sign-up`);
    await fillSignUp(page, person);
    await expect(setupQuestion(page)).toBeVisible();
  }, { box: true });
}

/** The sign-up form, from the landing page or from an invite. */
export async function fillSignUp(page: Page, person: Person) {
  const create = page.getByRole("button", { name: "Create account" });
  // What's typed before the page is ready is lost, and the button stays off: type it again.
  await expect(async () => {
    await page.getByRole("textbox", { name: "Your name" }).fill(person.name);
    await page.getByRole("textbox", { name: "Work email" }).fill(person.email);
    await page.getByLabel("Password", { exact: true }).fill(person.password);
    await expect(create).toBeEnabled({ timeout: 1_000 });
  }).toPass();
  await create.click();
}

export async function signIn(page: Page, person: Person) {
  await test.step(`${person.name} signs in on another device`, async () => {
    await page.goto("/sign-in");
    const go = page.getByRole("button", { name: "Sign in", exact: true });
    await expect(async () => {
      await page.getByRole("textbox", { name: "Email" }).fill(person.email);
      await page.getByLabel("Password", { exact: true }).fill(person.password);
      await expect(go).toBeEnabled({ timeout: 1_000 });
    }).toPass();
    await go.click();
    await expect(page).toHaveURL(/\/home$/);
  }, { box: true });
}

export async function nameOrganization(page: Page, name: string) {
  await test.step(`Names the organization ${name}`, async () => {
    await setupQuestion(page).fill(name);
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByRole("heading", { name: /\bAI\b/ }).first()).toBeVisible();
  }, { box: true });
}

/** Into the app; its AI key and bots come later. */
export async function skipSetup(page: Page) {
  await test.step("Skips the rest of the setup", async () => {
    await page.getByRole("button", { name: "Skip setup" }).click();
    await expect(page).toHaveURL(/\/home$/);
  }, { box: true });
}
