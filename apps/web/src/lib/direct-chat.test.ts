import { describe, expect, it } from "vitest";
import { directChat } from "./direct-chat";

describe("directChat", () => {
  it("is the chat with that bot here, never one that began in Slack", () => {
    const fromSlack = { id: "t1", kind: "dm" as const, botId: "b1", beganIn: "slack" };
    const here = { id: "t2", kind: "dm" as const, botId: "b1", beganIn: null };
    const group = { id: "t3", kind: "group" as const };
    expect(directChat([fromSlack, group, here], "b1")).toBe(here);
    expect(directChat([fromSlack, group], "b1")).toBeUndefined();
  });
});
