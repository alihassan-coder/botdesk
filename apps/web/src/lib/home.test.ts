import { describe, expect, it } from "vitest";
import type { Bot, Routine, Thread } from "@/data/types";
import { botsWithChats, firstName, greeting, statusWord, upcomingRoutines } from "./home";

describe("home", () => {
  it("greets by the time of day, by first name", () => {
    expect(greeting(8)).toBe("Good morning");
    expect(greeting(14)).toBe("Good afternoon");
    expect(greeting(21)).toBe("Good evening");
    expect(firstName("  Ali Hassan ")).toBe("Ali");
  });

  it("says what a bot is doing in a word or two", () => {
    expect(statusWord("working")).toBe("Working");
    expect(statusWord("waiting-approval")).toBe("Waiting for approval");
    expect(statusWord("idle")).toBe("Ready");
  });

  it("lists the next routines that are on, soonest first", () => {
    const routine = (id: string, nextRunAt: string | undefined, enabled = true) => ({ id, enabled, nextRunAt }) as Routine;
    const list = [routine("late", "2026-12-04T12:00:00Z"), routine("off", "2026-12-01T09:00:00Z", false), routine("soon", "2026-12-01T04:00:00Z"), routine("none", undefined)];
    expect(upcomingRoutines(list).map((r) => r.id)).toEqual(["soon", "late"]);
  });

  it("puts bots that need you or are working first, then unread, then recent", () => {
    const bot = (id: string, status: Bot["status"]) => ({ id, status }) as Bot;
    const dm = (botId: string, unread: number, lastMessageAt: string) => ({ id: `t-${botId}`, kind: "dm", botId, unread, lastMessageAt }) as Thread;
    const bots = [bot("idle-old", "idle"), bot("busy", "working"), bot("idle-unread", "idle"), bot("asks", "waiting-approval")];
    const threads = [dm("idle-old", 0, "2026-11-20T00:00:00Z"), dm("busy", 0, "2026-11-29T00:00:00Z"), dm("idle-unread", 2, "2026-11-21T00:00:00Z"), dm("asks", 0, "2026-11-01T00:00:00Z")];
    const ordered = botsWithChats(bots, threads);
    expect(ordered.map((x) => x.bot.id)).toEqual(["asks", "busy", "idle-unread", "idle-old"]);
    expect(ordered[0].chat?.id).toBe("t-asks");
  });
});
