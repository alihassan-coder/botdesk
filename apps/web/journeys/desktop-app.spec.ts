import { existsSync, readFileSync } from "node:fs";
import { newPerson, signUp, skipSetup } from "./steps/account";
import { letItUseTheDemoApp, makeBot } from "./steps/bots";
import { approvalCard, botIsDone, deny, openReceipt, reads, say } from "./steps/chat";
import { letBotsUseThisComputer } from "./steps/computer";
import { OWN_TOOLS } from "./steps/own-tools";
import { expect, test } from "./journey";

/*
 * The AI you already have, as a team: the real desktop app and the real tool a person has (Claude Code, Codex,
 * OpenCode), with no AI key in BotDesk at all. Only the AI company is a stand-in (steps/own-tools.ts).
 */

const REQUEST = "Write down when lunch is, then tell Sam";
const NOTE = "Lunch is at noon on Friday.";
const THROW_IT_AWAY = "Now throw the note away";
const EMAIL = { to: "sam@example.com", subject: "Lunch", body: NOTE };

for (const ownTool of OWN_TOOLS) {
  test.describe(() => {
    test.use({ ownTool });

    test(`A bot does a whole job on your own computer, on your own ${ownTool.name}: it asks before a command and before an email, and a no is a no`, async ({ computer, ai }) => {
      test.setTimeout(300_000);
      const { page, tool } = computer;
      await ai.willAnswer(
        { hears: REQUEST, then: tool.runs(`echo "${NOTE}" > lunch.txt && echo "The note is saved"`) },
        { hears: "The note is saved", then: { use: tool.botDeskTool("demo__send_email"), with: EMAIL } },
        { hears: '"sent": true', then: { say: "Done. The note is in lunch.txt, and Sam knows." } },
      );
      await signUp(page, newPerson("Maya"));
      await skipSetup(page);
      await letBotsUseThisComputer(computer);
      await makeBot(page, { name: "Nova", role: "Assistant", model: tool.model });
      await letItUseTheDemoApp(page);
      await say(page, "Nova", REQUEST);

      const note = computer.file("nova", "lunch.txt");
      await test.step("Is asked before a command runs on the computer, and allows it", async () => {
        const command = approvalCard(page, "Nova").filter({ hasText: "lunch.txt" });
        await expect(command).toBeVisible({ timeout: 90_000 });
        expect(existsSync(note)).toBe(false); // not before the yes
        await command.getByRole("button", { name: "Approve", exact: true }).click();
        await expect(command).toContainText(/approved by you/i);
      });
      await test.step("Is asked before the email goes out, and approves it", async () => {
        const email = approvalCard(page, "Nova").filter({ hasText: EMAIL.to });
        await expect(email).toBeVisible({ timeout: 90_000 });
        await email.getByRole("button", { name: "Approve", exact: true }).click();
        await expect(email).toContainText(/approved by you/i);
      });
      await reads(page, "Nova", "Done. The note is in lunch.txt, and Sam knows.");
      await botIsDone(page);
      await test.step("Finds the note in the bot's folder", async () => {
        expect(readFileSync(note, "utf8").trim()).toBe(NOTE);
      });
      await test.step("Opens the receipt: BotDesk found the email itself", async () => {
        const proof = await openReceipt(page, "Nova", /\b1 confirmed/);
        await expect(proof).toContainText(EMAIL.to);
        await page.keyboard.press("Escape");
      });

      await ai.willAnswer(
        // A tool that goes on in its own session hears only what's new.
        { hears: REQUEST, then: { say: "I was told the whole chat again: this isn't the session I was in." } },
        { hears: THROW_IT_AWAY, then: tool.runs("rm lunch.txt") },
      );
      await say(page, "Nova", THROW_IT_AWAY);
      const removal = approvalCard(page, "Nova").filter({ hasText: "rm lunch.txt" });
      await expect(removal).toBeVisible({ timeout: 90_000 });
      await deny(page, removal);
      await botIsDone(page);
      await test.step("Finds the note still there", async () => {
        expect(readFileSync(note, "utf8").trim()).toBe(NOTE);
      });
    });
  });
}
