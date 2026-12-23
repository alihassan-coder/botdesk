import { existsSync, readFileSync } from "node:fs";
import { newPerson, signUp, skipSetup } from "./steps/account";
import { addAlwaysOnComputer, type AlwaysOnComputer } from "./steps/always-on";
import { letItUseTheDemoApp, makeBot } from "./steps/bots";
import { approvalCard, botIsDone, openReceipt, reads, say } from "./steps/chat";
import { OWN_TOOLS } from "./steps/own-tools";
import { expect, test } from "./journey";

/*
 * Work goes on while your laptop is closed (ADR 0052): the packed `botdesk` command on a computer that's
 * always on, linked with the line the page shows, and the real tool a person has there. The browser is the
 * phone or laptop they look with. Only the AI company is a stand-in (steps/own-tools.ts).
 */

/** The first words of a turn that goes on (apps/api/src/runtime/local_prompt.py, CARRY_ON). */
const GO_ON = "You were stopped in the middle of this request";

const JOBS = {
  friday: { day: "Friday", request: "Write down when Friday's lunch is, then tell Sam", note: "Friday: lunch is at noon.", done: "Friday is in lunch.txt, and Sam knows." },
  monday: { day: "Monday", request: "Now do the same for Monday", note: "Monday: lunch is at one.", done: "Monday is in lunch.txt too, and Sam knows." },
};

const HALFWAY: Record<string, { title: string; stops(computer: AlwaysOnComputer): Promise<void> }> = {
  "Claude Code": { title: "Ctrl+C", stops: (computer) => computer.pressesCtrlC() },
  Codex: { title: "a power cut", stops: (computer) => computer.losesPower() },
};

for (const ownTool of OWN_TOOLS.filter(({ name }) => name in HALFWAY)) {
  test.describe(() => {
    test.use({ ownTool });
    const halfway = HALFWAY[ownTool.name];

    test(`A bot does whole jobs on a computer that's always on, on your own ${ownTool.name}, and finishes the one that ${halfway.title} stopped halfway`, async ({ page, alwaysOn, ai }) => {
      test.setTimeout(300_000);
      const { tool } = alwaysOn;
      const lunch = alwaysOn.file("nova", "lunch.txt");
      const willDo = ({ day, request, note, done }: (typeof JOBS)["friday"]) => {
        // `>>`: done twice, the note would be there twice.
        const write = tool.runs(`echo "${note}" >> lunch.txt && echo "The note is saved"`);
        return ai.willAnswer(
          { hears: GO_ON, then: write },
          { hears: request, then: write },
          { hears: "The note is saved", then: { use: tool.botDeskTool("demo__send_email"), with: { to: "sam@example.com", subject: day, body: note } } },
          { hears: '"sent": true', then: { say: done } },
        );
      };
      const asksToWrite = async (note: string) => {
        const card = approvalCard(page, "Nova").filter({ hasText: note }).filter({ hasText: "lunch.txt" });
        await expect(card).toBeVisible({ timeout: 90_000 });
        return card;
      };
      const allowsTheEmail = async (day: string) => {
        const card = approvalCard(page, "Nova").filter({ hasText: "sam@example.com" }).filter({ hasText: day });
        await expect(card).toBeVisible({ timeout: 90_000 });
        await card.getByRole("button", { name: "Approve", exact: true }).click();
        await expect(card).toContainText(/approved by you/i);
      };

      await signUp(page, newPerson("Maya"));
      await skipSetup(page);
      await addAlwaysOnComputer(page, alwaysOn);
      await makeBot(page, { name: "Nova", role: "Assistant", model: tool.model });
      await letItUseTheDemoApp(page);

      const { friday, monday } = JOBS;
      await willDo(friday);
      await say(page, "Nova", friday.request);
      await test.step("Is asked before a command runs on that computer, and before the email", async () => {
        const card = await asksToWrite(friday.note);
        expect(existsSync(lunch)).toBe(false); // not before the yes
        await card.getByRole("button", { name: "Approve", exact: true }).click();
        await allowsTheEmail(friday.day);
      });
      await reads(page, "Nova", friday.done);
      await botIsDone(page);
      expect(readFileSync(lunch, "utf8")).toBe(`${friday.note}\n`);

      await willDo(monday);
      await say(page, "Nova", monday.request);
      await test.step(`${halfway.title} stops BotDesk on that computer halfway, and the command is allowed meanwhile`, async () => {
        const card = await asksToWrite(monday.note);
        await halfway.stops(alwaysOn);
        await card.getByRole("button", { name: "Approve", exact: true }).click();
        await expect(card).toContainText(/approved by you/i);
        expect(readFileSync(lunch, "utf8")).toBe(`${friday.note}\n`); // nobody is there to do it
      });
      await test.step("Started again, it goes on where it was, without asking again", async () => {
        alwaysOn.startsWorking();
        await allowsTheEmail(monday.day);
      });
      await reads(page, "Nova", monday.done);
      await botIsDone(page);
      await test.step("Everything was done once", async () => {
        expect(readFileSync(lunch, "utf8")).toBe(`${friday.note}\n${monday.note}\n`);
        await expect(approvalCard(page, "Nova").filter({ hasText: "lunch.txt" })).toHaveCount(2);
        const proof = await openReceipt(page, "Nova", /\b1 confirmed/);
        await expect(proof).toContainText("sam@example.com");
      });
    });
  });
}
