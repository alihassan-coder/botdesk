import { describe, expect, it } from "vitest";
import type { SlashCommand, Thread } from "@/data/types";
import { activeSlashCommand, appCommandPath, chatBotId, insertSlashCommand, parseSlashCommand, rankSlashCommands, runsWhenPicked } from "./slash-commands";

const commands: SlashCommand[] = [
  { name: "help", title: "Help", description: "See every slash command.", kind: "app", argsHint: "" },
  { name: "stop", title: "Stop", description: "Stop the bot's reply now.", kind: "app", argsHint: "" },
  { name: "summarize", title: "Summarize", description: "Decisions and next steps.", kind: "task", argsHint: "focus on dates" },
];

describe("activeSlashCommand", () => {
  it("opens the menu while the first word is a slash and letters", () => {
    expect(activeSlashCommand("/", 1)).toEqual({ query: "" });
    expect(activeSlashCommand("/su", 3)).toEqual({ query: "su" });
  });

  it("stays closed once the name is done, or anywhere but the start", () => {
    expect(activeSlashCommand("/summarize ", 11)).toBeNull();
    expect(activeSlashCommand("hi /su", 6)).toBeNull();
    expect(activeSlashCommand(" /su", 4)).toBeNull();
    expect(activeSlashCommand("/etc/hosts", 10)).toBeNull();
    expect(activeSlashCommand("", 0)).toBeNull();
  });

  it("follows the caret, not the end of the text", () => {
    expect(activeSlashCommand("/su and more", 3)).toEqual({ query: "su" });
  });
});

describe("rankSlashCommands", () => {
  it("lists everything for a bare slash, in the API's order", () => {
    expect(rankSlashCommands("", commands).map((c) => c.name)).toEqual(["help", "stop", "summarize"]);
  });

  it("puts names that start with the letters first, then titles and descriptions that contain them", () => {
    expect(rankSlashCommands("s", commands).map((c) => c.name)).toEqual(["stop", "summarize", "help"]);
    expect(rankSlashCommands("next", commands).map((c) => c.name)).toEqual(["summarize"]);
    expect(rankSlashCommands("STO", commands).map((c) => c.name)).toEqual(["stop"]);
  });

  it("finds nothing for letters no command has", () => {
    expect(rankSlashCommands("zzz", commands)).toEqual([]);
  });
});

describe("parseSlashCommand", () => {
  it("knows a command and the words after it, whatever the capitals", () => {
    expect(parseSlashCommand("/summarize focus on dates", commands)).toEqual({ command: commands[2], args: "focus on dates" });
    expect(parseSlashCommand("  /Stop ", commands)).toEqual({ command: commands[1], args: "" });
  });

  it("leaves ordinary text alone", () => {
    expect(parseSlashCommand("/etc/hosts is broken", commands)).toBeNull();
    expect(parseSlashCommand("/summarized it", commands)).toBeNull();
    expect(parseSlashCommand("say /stop", commands)).toBeNull();
    expect(parseSlashCommand("//stop", commands)).toBeNull();
  });
});

describe("insertSlashCommand", () => {
  it("writes the name and a space, keeping words already typed after it", () => {
    expect(insertSlashCommand("/su", 3, "summarize")).toEqual({ text: "/summarize ", caret: 11 });
    expect(insertSlashCommand("/su the dates", 3, "summarize")).toEqual({ text: "/summarize the dates", caret: 11 });
  });
});

describe("runsWhenPicked", () => {
  it("does an app command with no words at once, and waits for words otherwise", () => {
    expect(runsWhenPicked(commands[0])).toBe(true);
    expect(runsWhenPicked({ ...commands[0], name: "forget", argsHint: "my old address" })).toBe(false);
    expect(runsWhenPicked(commands[2])).toBe(false);
  });
});

describe("chatBotId", () => {
  const chat = (fields: Partial<Thread>): Thread => ({
    id: "t", kind: "group", title: "T", participants: [], lastMessageAt: "", lastMessagePreview: "", unread: 0, ...fields,
  });

  it("is a DM's bot, or a group's lead, else its first bot", () => {
    expect(chatBotId(chat({ kind: "dm", botId: "b_dm" }))).toBe("b_dm");
    expect(chatBotId(chat({ leadBotId: "b_lead", participants: [{ type: "bot", id: "b_other" }] }))).toBe("b_lead");
    expect(chatBotId(chat({ participants: [{ type: "user", id: "u" }, { type: "bot", id: "b_first" }] }))).toBe("b_first");
    expect(chatBotId(chat({ participants: [{ type: "user", id: "u" }] }))).toBeUndefined();
  });
});

describe("appCommandPath", () => {
  it("opens Approvals", () => {
    expect(appCommandPath("approvals", "", "b1")).toBe("/approvals");
  });

  it("starts a routine for the bot with the words as what to do", () => {
    expect(appCommandPath("routine", "check my inbox & reply", "b1")).toBe("/routines/new?botId=b1&instructions=check+my+inbox+%26+reply");
    expect(appCommandPath("routine", "", undefined)).toBe("/routines/new");
  });

  it("searches what the bot remembers", () => {
    expect(appCommandPath("forget", "my old address", "b1")).toBe("/settings/memory?botId=b1&q=my+old+address");
    expect(appCommandPath("forget", "", "b1")).toBe("/settings/memory?botId=b1");
  });

  it("is null for a command that opens no page", () => {
    expect(appCommandPath("help", "", "b1")).toBeNull();
    expect(appCommandPath("stop", "", "b1")).toBeNull();
  });
});
