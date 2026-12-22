import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state, queuedRunOf } from "@/data/store";
import { waitOf } from "@/lib/local-waits";

/* The demo plays every wait of a local turn (ADR 0040): Talent Scout from the start, the others on request. */

const runIn = (threadId: string) => state().runs.find((r) => r.threadId === threadId && !r.queued);
const waits = (threadId = "t_chief") => waitOf(runIn(threadId)?.localTurn);
const lastIn = (threadId: string) => state().messages.filter((m) => m.threadId === threadId).at(-1)!;
const bot = (id: string) => state().bots.find((b) => b.id === id)!;

beforeEach(() => {
  vi.useFakeTimers();
  actions.updateBot("b_chief", { modelId: "desktop:claude-code/sonnet" });
});

describe("waiting in the demo", () => {
  it("Talent Scout waits from the start; opened, it has a reset time, carries on then, and says it waited", () => {
    expect(bot("b_talent")).toMatchObject({ status: "sleeping", statusText: "Waiting for your Claude limit" });
    actions.openThread("t_talent");
    const resumeAt = Date.parse(runIn("t_talent")!.localTurn!.resumeAt!);
    expect(new Date(resumeAt).getMinutes()).toBe(1); // on the hour, and the API's minute after it
    actions.openThread("t_talent"); // opened again: still the one wait
    expect(runIn("t_talent")!.localTurn!.resumeAt).toBe(new Date(resumeAt).toISOString());

    vi.advanceTimersByTime(resumeAt - Date.now() + 30_000);
    expect(runIn("t_talent")).toBeUndefined();
    expect(lastIn("t_talent")).toMatchObject({ status: "complete", waited: { waits: [{ reason: "limit" }] } });
    expect(bot("b_talent").status).toBe("idle");
  });

  it.each([
    ["Tidy the notes until you meet a limit", "limit"],
    ["Tidy the notes offline", "offline"],
    ["Tidy the notes until it goes quiet", "lost"],
  ])("%s", (text, reason) => {
    actions.sendMessage("t_chief", text);
    vi.advanceTimersByTime(6_000);
    expect(waits()).toBe(reason);
    vi.advanceTimersByTime(150_000);
    expect(runIn("t_chief")).toBeUndefined();
    expect(lastIn("t_chief").waited?.waits[0].reason).toBe(reason);
  });

  it("a third limit asks first: nothing happens until Carry on", async () => {
    actions.sendMessage("t_chief", "Tidy the notes to the third limit");
    vi.advanceTimersByTime(600_000);
    expect(waits()).toBe("ask");
    await actions.carryOnLocalTurn(runIn("t_chief")!.id);
    vi.advanceTimersByTime(30_000);
    expect(runIn("t_chief")).toBeUndefined();
  });

  it("an approval parks the turn until you decide, and it carries on with the card in its answer", () => {
    actions.sendMessage("t_chief", "Tidy the notes and ask me first");
    vi.advanceTimersByTime(600_000);
    expect(waits()).toBe("approval");
    expect(bot("b_chief").status).toBe("waiting-approval");
    const approval = state().approvals.find((a) => a.runId === runIn("t_chief")!.id)!;
    void actions.decideApproval(approval.id, "approve");
    vi.advanceTimersByTime(30_000);
    expect(lastIn("t_chief").parts).toContainEqual({ type: "approval", approvalId: approval.id });
    expect(lastIn("t_chief").waited).toBeUndefined();
  });

  it("a teammate's work parks it too, until that's done", () => {
    actions.sendMessage("t_chief", "Tidy the notes with a teammate");
    vi.advanceTimersByTime(6_000);
    expect(waits()).toBe("teammate");
    expect(bot("b_chief").statusText).toBe("Waiting on teammates");
    vi.advanceTimersByTime(60_000);
    expect(lastIn("t_chief").parts).toContainEqual(expect.objectContaining({ type: "handoff", status: "done" }));
  });

  it("handed to Codex or to a provider's model, it goes on at once; the first agent's reset changes nothing any more", async () => {
    actions.openThread("t_talent");
    const { id } = runIn("t_talent")!;
    await actions.switchLocalTurn(id, "desktop:codex/default");
    vi.advanceTimersByTime(2_000);
    expect(runIn("t_talent")!.localTurn).toMatchObject({ state: "working", agentName: "Codex" });
    vi.advanceTimersByTime(30_000);
    const count = state().messages.length;
    vi.advanceTimersByTime(3 * 3_600_000);
    expect(state().messages).toHaveLength(count);
  });

  it("messages written while it waits are answered together, by one reply", () => {
    actions.sendMessage("t_chief", "Tidy the notes until you meet a limit");
    vi.advanceTimersByTime(6_000);
    actions.sendMessage("t_chief", "Also the drafts");
    actions.sendMessage("t_chief", "And the archive");
    const [first, second] = state().messages.filter((m) => m.threadId === "t_chief" && m.author.type === "user").slice(-2);
    expect(queuedRunOf(state(), first.id)?.afterTurn).toBe(true);
    expect(queuedRunOf(state(), second.id)?.afterTurn).toBe(true);
    expect(bot("b_chief").status).toBe("sleeping");

    vi.advanceTimersByTime(200_000);
    expect(state().runs.some((r) => r.threadId === "t_chief")).toBe(false);
    const replies = state().messages.filter((m) => m.threadId === "t_chief" && m.author.type === "bot").slice(-2);
    expect(replies.map((m) => m.parts.map((p) => (p.type === "text" ? p.text : "")).join("")).filter((t) => t.includes("archive"))).toHaveLength(1);
    expect(replies.some((m) => m.parts.some((p) => p.type === "text" && p.text.includes("drafts")))).toBe(false);
  });

  it("Stop ends the wait for good, and keeps what was done", async () => {
    actions.openThread("t_talent");
    await actions.stopRun(runIn("t_talent")!.id);
    expect(runIn("t_talent")).toBeUndefined();
    expect(state().messages.find((m) => m.id === "m42")).toMatchObject({ status: "complete", parts: [{ type: "work-log" }] });
    vi.advanceTimersByTime(3 * 3_600_000);
    actions.openThread("t_talent");
    expect(runIn("t_talent")).toBeUndefined();
    expect(bot("b_talent").status).toBe("idle");
  });
});
