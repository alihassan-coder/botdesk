import { test } from "@playwright/test";
import { SCREENS } from "./screens";

const ALI = { id: "u_me", name: "Ali Hassan", email: "ali@acme.dev", handle: "ali", role: "owner", presence: "online" };
const wanted = (process.env.SCREENS ?? "").split(/[\s,]+/).filter(Boolean);

for (const screen of SCREENS.filter(({ name }) => !wanted.length || wanted.some((start) => name.startsWith(start)))) {
  test(screen.name, async ({ page, colorScheme }, info) => {
    await page.addInitScript(
      ({ user, theme }) => {
        localStorage.setItem("theme", theme);
        if (user) localStorage.setItem("botdesk.session", JSON.stringify({ user }));
      },
      { user: screen.signedOut ? null : ALI, theme: colorScheme ?? "light" },
    );
    await page.goto(screen.path);
    await page.waitForLoadState("networkidle");
    await screen.first?.(page, info.project.name);
    await page.waitForTimeout(700); // things that slide or fade in have settled
    await page.screenshot({
      path: `pictures/output/${screen.name}--${info.project.name}.png`,
      fullPage: screen.whole,
      animations: "disabled",
    });
  });
}
