import { describe, expect, it } from "vitest";
import { REPLY_ERROR_CODES, type Message } from "@/data/types";
import { hasMovedOn, replyProblem } from "./reply-problem";

const message = (id: string, author: Message["author"]): Message => ({ id, threadId: "t1", author, parts: [], createdAt: "2026-12-01T10:00:00Z" });
const me = { type: "user" as const, id: "u1" };
const scout = { type: "bot" as const, id: "b1" };

describe("what to do about a reply that didn't finish", () => {
  it("always has a way on, with trying again among them", () => {
    for (const errorCode of [...REPLY_ERROR_CODES, undefined]) {
      expect(replyProblem({ errorCode }, "Scout").ways).toContain("try-again");
    }
  });

  it("puts the thing that fixes it first", () => {
    expect(replyProblem({ errorCode: "no_model" }).ways[0]).toBe("add-key");
    expect(replyProblem({ errorCode: "provider_key_invalid" }).ways[0]).toBe("check-key");
    expect(replyProblem({ errorCode: "model_unavailable" }).ways[0]).toBe("change-model");
    expect(replyProblem({ errorCode: "provider_rate_limited" }).ways[0]).toBe("try-again");
    expect(replyProblem({ errorCode: "local_agent_unavailable" }).ways[0]).toBe("local-agents");
  });

  it("names the bot when it doesn't know more", () => {
    expect(replyProblem({}, "Scout")).toEqual({ title: "Scout couldn't finish this reply", ways: ["try-again"] });
  });
});

describe("whether the chat moved on", () => {
  it("does once something is asked after it, or its bot answers", () => {
    const failed = message("f", scout);
    expect(hasMovedOn([message("q", me), failed], 1)).toBe(false);
    expect(hasMovedOn([failed, message("q", me)], 0)).toBe(true);
    expect(hasMovedOn([failed, message("a", scout)], 0)).toBe(true);
    expect(hasMovedOn([failed, message("a", { type: "bot", id: "b2" })], 0)).toBe(false); // another bot answered its own part
  });
});
