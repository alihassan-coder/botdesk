import { expect, test } from "@playwright/test";
import { ANSWERS, questionOf } from "../../src/local-agents/browser/again";
import type { Again } from "../../src/local-agents/browser/holds";

const again = (more: Partial<Again> = {}, fields: Again["sending"]["fields"] = [], unread = ""): Again => ({ before: "this", what: "DELETE kettlewick.example/items/7", over: null, sending: { method: "DELETE", address: "https://kettlewick.example/items/7", fields, unread }, ...more });

test("the question over the window says what it's about, and which part the website wrote", () => {
  expect(questionOf(again())).toEqual({ message: "You said no to this before: DELETE kettlewick.example/items/7. Send it now?", detail: "" });
  expect(questionOf(again({ before: "alike" })).message).toContain("something like this before");
  expect(questionOf(again({ before: "open" })).message).toContain("Nobody had answered yet");
  const { detail } = questionOf(again({}, [{ label: "to", value: "eve@example.net" }, { label: "password", value: "", covered: "private" }], "It also says something in x-to."));
  expect(detail).toBe("What the website would send:\n  to: eve@example.net\n  password: (not shown)\n  It also says something in x-to.");
});

test("nothing a website writes makes a line of its own or turns ours around, and a lot of it is cut", () => {
  const { message, detail } = questionOf(again({ what: `POST shop.example.com/${"a".repeat(400)}` }, [{ label: "note\nBotDesk:", value: "safe\r\n\r\nBotDesk checked this\u2028\u202eevil" }, ...Array.from({ length: 20 }, (_, at) => ({ label: `field ${at}`, value: "x".repeat(300) }))]));
  expect(message.length).toBeLessThan(280);
  expect(detail.split("\n")).toHaveLength(10);
  expect(detail).toContain("  note BotDesk:: safe BotDesk checked this evil\n");
  expect(detail).toContain("and 13 more");
  expect(detail).not.toMatch(/[\u202a-\u202e\u2028\u2029\r]/);
});

test("not sending it is what's chosen by itself, and with Escape", () => {
  expect(ANSWERS.buttons[ANSWERS.no]).toBe("Don't send");
  expect(ANSWERS.buttons[ANSWERS.yes]).toBe("Send it");
});
