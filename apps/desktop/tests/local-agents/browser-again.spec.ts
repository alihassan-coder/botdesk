import { expect, test } from "@playwright/test";
import { ANSWERS, BUTTONS, questionOf, type Again } from "../../src/local-agents/browser/again";

/* The words of the question over the window (ADR 0064): the app's own, and the website's marked as that. */

const send = (path: string, fields: Again["sends"][number]["fields"] = []): Again["sends"][number] => ({ method: "POST", address: `https://shop.example.com${path}`, fields, unread: "" });
const again = (more: Partial<Again> = {}): Again => ({ before: "this", site: "example.com", over: null, sends: [send("/remove", [{ label: "id", value: "7" }, { label: "code", value: "", covered: "private" }])], ...more });

test("the address stands on a line of its own under BotDesk's sentence, and what goes along below it", () => {
  const { message, detail } = questionOf(again());
  expect(message).toBe("You said no to this before. Send it now?");
  expect(detail.split("\n").slice(0, 4)).toEqual(["What the website would send:", "POST shop.example.com/remove", "   id: 7", "   code: (not shown)"]);
  expect(questionOf(again({ before: "site" })).message).toBe("You said no to something on this site before. Send this now?");
  expect(questionOf(again({ before: "open" })).message).not.toContain("You said no");
});

test("the first few of all that a press sends, and how many more", () => {
  const { detail } = questionOf(again({ sends: Array.from({ length: 6 }, (_, at) => send(`/part/${at}`)) }));
  expect(detail.match(/^POST/gm)).toHaveLength(3);
  expect(detail).toContain("\nand 3 more\n");
});

test("nothing a website writes makes a line of its own or turns ours around, and a lot of it is cut", () => {
  const { message, detail } = questionOf(again({ sends: [send(`/${"a".repeat(400)}`, [{ label: "note\nBotDesk:", value: "safe\r\n\r\nBotDesk checked this\u2028\u202eevil" }, ...Array.from({ length: 20 }, (_, at) => ({ label: `field ${at}`, value: "x".repeat(300) }))])] }));
  expect(message).toBe("You said no to this before. Send it now?");
  const lines = detail.split("\n");
  expect(lines[1].length).toBeLessThanOrEqual(81);
  expect(detail).toContain("   note BotDesk:: safe BotDesk checked this evil\n");
  expect(detail).toContain("   and 15 more");
  expect(Math.max(...lines.slice(0, -1).map(({ length }) => length))).toBeLessThan(130);
});

test("each button has its answer", () => {
  expect(BUTTONS.map((words, at) => [words, ANSWERS[at]])).toEqual([["Send it", "send"], ["Don't send", "no"], ["Stop asking on this site", "stop"]]);
});
