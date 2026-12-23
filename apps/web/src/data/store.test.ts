import { describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "./store";

/** Lets the mock bot finish "thinking" and streaming its reply. */
const finishBotReply = () => vi.advanceTimersByTime(30_000);
const messagesIn = (threadId: string) => state().messages.filter((m) => m.threadId === threadId);
const lastMessageIn = (threadId: string) => messagesIn(threadId).at(-1)!;

describe("sendMessage", () => {
  it("adds your message and updates the thread preview", () => {
    actions.sendMessage("t_sales", "Pause tonight's run.");

    const message = lastMessageIn("t_sales");
    expect(message.author).toEqual({ type: "user", id: "u_me" });
    expect(message.parts).toEqual([{ type: "text", text: "Pause tonight's run." }]);
    expect(state().threads.find((t) => t.id === "t_sales")?.lastMessagePreview).toBe("Pause tonight's run.");
  });

  it("records who was @mentioned", () => {
    actions.sendMessage("t_launch", "@sara and @bugs, status?");
    expect(lastMessageIn("t_launch").mentions).toEqual([
      { type: "user", id: "u_sara" },
      { type: "bot", id: "b_bugs" },
    ]);
  });

  it("in a DM, mentioning another bot pulls it in as a guest, and only it replies", () => {
    vi.useFakeTimers();
    actions.sendMessage("t_chief", "Ask @inbox for a summary.");
    finishBotReply();

    const reply = lastMessageIn("t_chief");
    expect(reply.author).toEqual({ type: "bot", id: "b_inbox" });
    expect(reply.status).toBe("complete");
    expect(messagesIn("t_chief").at(-2)?.author).toEqual({ type: "user", id: "u_me" }); // Chief stays quiet
    expect(state().threads.find((t) => t.id === "t_chief")?.title).toBe("Chief");
  });

  it("in a DM, a message with no mention goes to the DM's bot", () => {
    vi.useFakeTimers();
    actions.sendMessage("t_chief", "Morning!");
    finishBotReply();

    expect(lastMessageIn("t_chief").author).toEqual({ type: "bot", id: "b_chief" });
  });

  it("in a group, the mentioned bots reply one at a time, in mention order", () => {
    vi.useFakeTimers();
    actions.sendMessage("t_launch", "@sales hold the emails, @bugs check signup.");
    finishBotReply();

    const replies = messagesIn("t_launch").slice(-2);
    expect(replies.map((m) => m.author)).toEqual([
      { type: "bot", id: "b_sales" },
      { type: "bot", id: "b_bugs" },
    ]);
  });

  it.each(["t_chief", "t_launch"])("/new starts a new conversation in %s: it's kept, and no bot replies", (threadId) => {
    vi.useFakeTimers();
    actions.sendMessage(threadId, "/new");
    finishBotReply();

    const message = lastMessageIn(threadId);
    expect(message.author).toEqual({ type: "user", id: "u_me" });
    expect(message.parts).toEqual([
      { type: "text", text: "/new" },
      { type: "slash-command", name: "new", args: "" },
    ]);
  });

  it("in a group, a message that mentions no bot goes to the lead", () => {
    vi.useFakeTimers();
    actions.sendMessage("t_launch", "Where are we?");
    finishBotReply();

    expect(lastMessageIn("t_launch").author).toEqual({ type: "bot", id: "b_chief" });
  });

  it("a bot reply that mentions another bot starts its reply, until the hop limit stops the chain", () => {
    vi.useFakeTimers();
    actions.sendMessage("t_launch", "relay the launch plan");
    finishBotReply();

    const since = messagesIn("t_launch").slice(-5);
    expect(since.map((m) => m.author.id)).toEqual(["b_chief", "b_sales", "b_bugs", "b_chief", "system"]);
    expect(since[0].parts.find((p) => p.type === "text")).toMatchObject({ text: expect.stringContaining("@sales") });
    expect(since[4].parts).toEqual([{ type: "text", text: "Stopped a chain of bot replies after 3 hops." }]);
  });
});

describe("the Chief demo: handoffs (mock, ADR 0014)", () => {
  const handoffCards = () =>
    messagesIn("t_chief").flatMap((m) => m.parts.flatMap((p) => (p.type === "handoff" && p.taskId.startsWith("mock-task-") ? [p] : [])));
  const chiefRun = () => state().runs.find((r) => r.botId === "b_chief");
  const chief = () => state().bots.find((b) => b.id === "b_chief")!;

  it("Chief hands two tasks off, waits, each teammate works and replies in turn, then Chief answers", () => {
    vi.useFakeTimers();
    actions.sendMessage("t_chief", "Plan the launch for next week");
    expect(chiefRun()).toMatchObject({ threadId: "t_chief" });
    expect(chief()).toMatchObject({ status: "working", statusText: "Thinking…" });

    vi.advanceTimersByTime(700);
    const handoff = lastMessageIn("t_chief");
    expect(handoff.author.id).toBe("b_chief");
    expect(handoff.parts[0]).toMatchObject({ type: "text", text: expect.not.stringContaining("@") });
    expect(handoffCards().map((p) => [p.toBotId, p.status])).toEqual([["b_sales", "queued"], ["b_inbox", "queued"]]);
    expect(chiefRun()).toMatchObject({ status: "waiting_handoff", taskIds: handoffCards().map((p) => p.taskId) });
    expect(chief().statusText).toBe("Waiting on teammates");

    vi.advanceTimersByTime(700);
    expect(handoffCards().map((p) => p.status)).toEqual(["working", "queued"]);

    vi.advanceTimersByTime(4_000);
    const [sales] = handoffCards();
    expect(sales).toMatchObject({ status: "done", resultPreview: expect.stringMatching(/^Three launch emails/) });
    expect(messagesIn("t_chief").find((m) => m.id === sales.resultMessageId)?.author.id).toBe("b_sales");

    finishBotReply();
    expect(handoffCards().map((p) => p.status)).toEqual(["done", "done"]);
    const order = messagesIn("t_chief").slice(-5).map((m) => m.author.id);
    expect(order).toEqual(["u_me", "b_chief", "b_sales", "b_inbox", "b_chief"]);
    expect(lastMessageIn("t_chief")).toMatchObject({ status: "complete", parts: expect.arrayContaining([expect.objectContaining({ text: expect.stringMatching(/^Here's the launch plan/) })]) });
    expect(chiefRun()).toBeUndefined();
    expect(chief().status).toBe("idle");
  });

  it("works in a group too, where Chief leads", () => {
    vi.useFakeTimers();
    actions.sendMessage("t_launch", "Can you plan the launch?");
    finishBotReply();
    expect(messagesIn("t_launch").slice(-4).map((m) => m.author.id)).toEqual(["b_chief", "b_sales", "b_inbox", "b_chief"]);
  });

  it("Stop while Chief waits cancels the open tasks, and nothing more is written", async () => {
    vi.useFakeTimers();
    actions.sendMessage("t_chief", "Plan the launch");
    vi.advanceTimersByTime(1_500); // Sales is working
    await expect(actions.stopReplies("t_chief")).resolves.toEqual({ ok: true });

    expect(chiefRun()).toBeUndefined();
    expect(handoffCards()).toEqual([
      expect.objectContaining({ status: "cancelled", error: "Cancelled: Chief stopped before it finished." }),
      expect.objectContaining({ status: "cancelled" }),
    ]);
    const count = messagesIn("t_chief").length;
    finishBotReply();
    expect(messagesIn("t_chief")).toHaveLength(count);
    expect(messagesIn("t_chief").some((m) => m.status === "streaming")).toBe(false);
  });

  it("other requests to Chief get the ordinary reply", () => {
    vi.useFakeTimers();
    actions.sendMessage("t_chief", "Morning!");
    finishBotReply();
    expect(handoffCards()).toEqual([]);
    expect(chiefRun()).toBeUndefined();
  });
});

describe("the helpers demo (mock)", () => {
  const helpers = () => lastMessageIn("t_expense").parts.flatMap((p) => (p.type === "helpers" ? p.helpers : []));

  it("asked to compare things, a bot reads with four helpers, then writes one answer", () => {
    vi.useFakeTimers();
    actions.sendMessage("t_expense", "Compare the four tools for ten of us");
    expect(helpers().map((h) => h.status)).toEqual(["working", "working", "working", "working"]);

    finishBotReply();
    expect(helpers().map((h) => h.status)).toEqual(["done", "done", "done", "failed"]);
    expect(lastMessageIn("t_expense")).toMatchObject({ status: "complete", parts: [{ type: "helpers" }, { type: "text", text: expect.stringMatching(/Take Ledgerly/) }] });
    expect(state().runs.filter((run) => run.threadId === "t_expense")).toEqual([]);
  });

  it("Stop ends them all, and no answer is written", async () => {
    vi.useFakeTimers();
    actions.sendMessage("t_expense", "Compare the four tools");
    vi.advanceTimersByTime(2_000);
    await actions.stopReplies("t_expense");
    finishBotReply();
    expect(new Set(helpers().map((h) => h.status))).toEqual(new Set(["failed"]));
    expect(lastMessageIn("t_expense")).toMatchObject({ status: "complete", parts: [{ type: "helpers" }, { type: "text", text: "" }] });
  });
});

describe("group leads (mock)", () => {
  it("a new group is led by the first bot picked, or the one you choose", async () => {
    const first = await actions.createGroup({ title: "Ops", botIds: ["b_sales", "b_bugs"], userIds: [] });
    const chosen = await actions.createGroup({ title: "QA", botIds: ["b_sales", "b_bugs"], userIds: [], leadBotId: "b_bugs" });

    expect(state().threads.find((t) => t.id === first.threadId)?.leadBotId).toBe("b_sales");
    expect(state().threads.find((t) => t.id === chosen.threadId)?.leadBotId).toBe("b_bugs");
  });

  it("changing the lead changes who answers; with no lead nobody does", async () => {
    vi.useFakeTimers();
    await actions.setGroupLead("t_launch", "b_bugs");
    actions.sendMessage("t_launch", "Anything new?");
    finishBotReply();
    expect(lastMessageIn("t_launch").author).toEqual({ type: "bot", id: "b_bugs" });

    await actions.setGroupLead("t_launch", null);
    actions.sendMessage("t_launch", "Hello?");
    finishBotReply();
    expect(lastMessageIn("t_launch").author).toEqual({ type: "user", id: "u_me" });
  });

  it("shows the bot working while it replies, then idle", () => {
    vi.useFakeTimers();
    actions.sendMessage("t_sales", "Hi");
    expect(state().bots.find((b) => b.id === "b_sales")?.status).toBe("working");

    finishBotReply();
    expect(state().bots.find((b) => b.id === "b_sales")?.status).toBe("idle");
  });
});

describe("decideApproval (mock)", () => {
  it("records the decision and who made it", async () => {
    await expect(actions.decideApproval("a_1", "approve")).resolves.toEqual({ ok: true });
    const approval = state().approvals.find((a) => a.id === "a_1");
    expect(approval?.status).toBe("approved");
    expect(approval?.decidedBy).toBe("u_me");
    expect(approval?.finalArgs).toEqual(approval?.args);
  });

  it("keeps the bot's status in step with what's still waiting", async () => {
    await actions.decideApproval("a_1", "approve");
    expect(state().bots.find((b) => b.id === "b_inbox")?.statusText).toBe("1 waiting for you");

    await actions.decideApproval("a_2", "deny");
    const inbox = state().bots.find((b) => b.id === "b_inbox");
    expect(inbox?.status).toBe("idle");
    expect(inbox?.statusText).toBe("All caught up");
  });

  it("has the bot confirm in the thread", async () => {
    vi.useFakeTimers();
    await actions.decideApproval("a_2", "deny");
    vi.advanceTimersByTime(1_000);
    expect(lastMessageIn("t_inbox").parts[0]).toEqual({
      type: "text",
      text: "Okay, I won't go ahead with “Decline vendor demo (Initech)”.",
    });
  });

  it("approving changed arguments marks it edited and shows your version", async () => {
    const edited = { to: "vicky@globex.com", subject: "Re: Thursday call", body: "Thursday works. Best, Ali" };
    await actions.decideApproval("a_1", "approve", edited);
    const approval = state().approvals.find((a) => a.id === "a_1");
    expect(approval).toMatchObject({ status: "edited", finalArgs: edited });
    expect(approval?.preview).toContainEqual({ label: "Body", value: "Thursday works. Best, Ali" });
  });

  it("approving the same arguments is a plain approval", async () => {
    const args = state().approvals.find((a) => a.id === "a_2")!.args!;
    await actions.decideApproval("a_2", "approve", { ...args });
    expect(state().approvals.find((a) => a.id === "a_2")?.status).toBe("approved");
  });

  it("a decided approval can't be decided again", async () => {
    await actions.decideApproval("a_4", "deny");
    expect(state().approvals.find((a) => a.id === "a_4")?.status).toBe("approved");
  });
});

describe("createGroup", () => {
  it("starts a group with you, the people and the bots you picked, at the top of your chats", async () => {
    const result = await actions.createGroup({ title: "  Hiring  ", botIds: ["b_talent", "b_chief"], userIds: ["u_sara"] });
    expect(result).toEqual({ ok: true, threadId: expect.any(String) });

    const { threadId } = result as { threadId: string };
    expect(state().threads[0]).toMatchObject({
      id: threadId, kind: "group", title: "Hiring", unread: 0,
      participants: [
        { type: "user", id: "u_me" },
        { type: "user", id: "u_sara" },
        { type: "bot", id: "b_talent" },
        { type: "bot", id: "b_chief" },
      ],
    });
  });

  it("adds you once, even if you're picked too", async () => {
    const { threadId } = (await actions.createGroup({ title: "Solo", botIds: ["b_chief"], userIds: ["u_me"] })) as { threadId: string };
    const people = state().threads.find((t) => t.id === threadId)!.participants.filter((p) => p.type === "user");
    expect(people).toEqual([{ type: "user", id: "u_me" }]);
  });

  it("needs a name and at least one bot", async () => {
    const before = state().threads.length;
    await expect(actions.createGroup({ title: " ", botIds: ["b_chief"], userIds: [] })).resolves.toEqual({ ok: false, error: "Give the group a name." });
    await expect(actions.createGroup({ title: "No bots", botIds: [], userIds: ["u_sara"] })).resolves.toEqual({ ok: false, error: "Pick at least one bot." });
    expect(state().threads).toHaveLength(before);
  });

  it("in the new group, the bot you @mention replies", async () => {
    vi.useFakeTimers();
    const { threadId } = (await actions.createGroup({ title: "Ops", botIds: ["b_chief", "b_bugs"], userIds: [] })) as { threadId: string };
    actions.sendMessage(threadId, "@bugs is staging up?");
    finishBotReply();
    expect(lastMessageIn(threadId).author).toEqual({ type: "bot", id: "b_bugs" });
  });
});

describe("leaveGroup (mock)", () => {
  it("the group leaves your chat list", async () => {
    await expect(actions.leaveGroup("t_launch")).resolves.toEqual({ ok: true });
    expect(state().threads.some((t) => t.id === "t_launch")).toBe(false);
  });
});

describe("smaller actions", () => {
  it("answerQuestion stores the chosen option", () => {
    actions.answerQuestion("m13", "No");
    const part = state().messages.find((m) => m.id === "m13")?.parts[0];
    expect(part).toMatchObject({ type: "question", answered: "No" });
  });

  it("resolveRun answers a run that needs attention at once, with nothing to send", async () => {
    await expect(actions.resolveRun("mock-run-1", "done")).resolves.toEqual({ ok: true });
    expect(state().runs.some((r) => r.id === "mock-run-1")).toBe(false);
  });

  it("markRead clears the unread count", () => {
    actions.markRead("t_inbox");
    expect(state().threads.find((t) => t.id === "t_inbox")?.unread).toBe(0);
  });

  it("toggleRoutine switches a routine on and off", () => {
    void actions.toggleRoutine("r_1");
    expect(state().routines.find((r) => r.id === "r_1")?.enabled).toBe(false);
    void actions.toggleRoutine("r_1");
    expect(state().routines.find((r) => r.id === "r_1")?.enabled).toBe(true);
  });

  it("loadMemories lists a bot's memories newest first, and searches them", async () => {
    await actions.loadMemories("b_chief");
    expect(state().memoryLists.b_chief.items.map((m) => m.id)).toEqual(["mem_5", "mem_3"]);
    await actions.loadMemories("b_chief", "thursdays");
    expect(state().memoryLists.b_chief).toMatchObject({ status: "ready", query: "thursdays", items: [{ id: "mem_3" }] });
  });

  it("forgetMemory and correctMemory change the memory and the open list", async () => {
    await actions.loadMemories("b_chief");
    await expect(actions.correctMemory("b_chief", "mem_3", "Thursday afternoons are for calls.")).resolves.toEqual({ ok: true });
    expect(state().memoryLists.b_chief.items.find((m) => m.id === "mem_3")).toMatchObject({ text: "Thursday afternoons are for calls." });
    await actions.forgetMemory("b_chief", "mem_3");
    expect(state().memories.some((m) => m.id === "mem_3")).toBe(false);
    expect(state().memoryLists.b_chief.items.map((m) => m.id)).toEqual(["mem_5"]);
  });

  it("forgetAllMemories empties one bot's memory and leaves the others", async () => {
    await actions.forgetAllMemories("b_chief");
    expect(state().memories.some((m) => m.botId === "b_chief")).toBe(false);
    expect(state().memories.some((m) => m.botId === "b_sales")).toBe(true);
  });

  it("createBotFromTemplate hires the bot and opens a chat where it speaks first", async () => {
    const { threadId } = (await actions.createBotFromTemplate("inbox-zero")) as { threadId: string };
    const thread = state().threads.find((t) => t.id === threadId);

    expect(thread?.kind).toBe("dm");
    const bot = state().bots.find((b) => b.id === thread?.botId);
    expect(bot).toMatchObject({ name: "Inbox Zero", securityLevel: "ask-before-acting", monthlyBudgetUsd: 20 });
    expect(bot?.instructions).toMatch(/^You keep the owner's inbox under control/);
    expect(messagesIn(threadId!)[0].author.type).toBe("bot");
  });

  it("a hired template starts at its own level or the org's default, whichever is stricter", async () => {
    const level = async (templateId: string) => {
      const { threadId } = (await actions.createBotFromTemplate(templateId)) as { threadId: string };
      return state().bots.find((b) => b.id === state().threads.find((t) => t.id === threadId)?.botId)?.securityLevel;
    };
    expect(await level("researcher")).toBe("read-only"); // the template is stricter
    await actions.setDefaultSecurityLevel("read-only");
    expect(await level("chief")).toBe("read-only"); // the organization is stricter
  });

  it("createBot builds a bot from your choices, with a unique handle", async () => {
    const { threadId } = (await actions.createBot({
      name: "Chief", role: "Second chief", description: "", avatarColor: "rose", instructions: "Be brief.",
      modelId: "m_gpt", securityLevel: "read-only", computerMode: "none", monthlyBudgetUsd: 10,
    })) as { threadId: string };
    const bot = state().bots.find((b) => b.id === state().threads.find((t) => t.id === threadId)?.botId);

    expect(bot).toMatchObject({ handle: "chief-2", modelId: "m_gpt", securityLevel: "read-only", spentThisMonthUsd: 0, status: "idle" });
    expect(messagesIn(threadId)[0].parts[0]).toMatchObject({ type: "text", text: expect.stringContaining("Second chief") });
  });

  it("editBot changes a bot; removeBot takes it, its chat and its approvals away", async () => {
    await expect(actions.editBot("b_inbox", { name: "Inbox Pro" })).resolves.toEqual({ ok: true });
    expect(state().bots.find((b) => b.id === "b_inbox")?.name).toBe("Inbox Pro");

    await expect(actions.removeBot("b_inbox")).resolves.toEqual({ ok: true });
    expect(state().bots.some((b) => b.id === "b_inbox")).toBe(false);
    expect(state().threads.some((t) => t.botId === "b_inbox")).toBe(false);
    expect(state().approvals.some((a) => a.botId === "b_inbox")).toBe(false);
  });

  it("createRoutine saves it and the bot confirms in its chat", async () => {
    const saved = await actions.createRoutine({
      botId: "b_expense", name: "Friday report", description: "", schedule: "Every Friday at 5 PM", steps: ["Find receipts", "File"], enabled: true,
    });
    const routineId = saved.ok ? saved.routineId : "";
    expect(state().routines.find((r) => r.id === routineId)).toMatchObject({ name: "Friday report", source: "edit", enabled: true });

    const confirmation = lastMessageIn("t_expense");
    expect(confirmation.parts[0]).toEqual({ type: "routine-created", routineId, name: "Friday report" });
    expect(confirmation.parts[1]).toMatchObject({ text: "Got it. I'll run “Friday report” every Friday at 5 PM." });
  });

  it("updateOrg renames the organization", () => {
    actions.updateOrg({ name: "Acme Inc", slug: "acme-inc" });
    expect(state().org).toMatchObject({ name: "Acme Inc", slug: "acme-inc" });
  });

  it("updateCurrentUser renames you", () => {
    actions.updateCurrentUser({ name: "Ali H.", handle: "alih" });
    expect(state().users.find((u) => u.id === "u_me")).toMatchObject({ name: "Ali H.", handle: "alih" });
  });

  it("inviteMember adds a person with a name from their email", () => {
    actions.inviteMember("zara.ahmed@acme.dev", "admin");
    expect(state().users.at(-1)).toMatchObject({ name: "Zara Ahmed", handle: "zara-ahmed", role: "admin" });
  });

  it("changeMemberRole updates a member's role", () => {
    actions.changeMemberRole("u_omar", "admin");
    expect(state().users.find((u) => u.id === "u_omar")?.role).toBe("admin");
  });

  it("connectApp and disconnectApp manage connections", () => {
    actions.connectApp("mcp", "https://mcp.acme.dev/sse");
    const connection = state().connections.at(-1)!;
    expect(connection).toMatchObject({ connectorId: "mcp", account: "https://mcp.acme.dev/sse", status: "connected" });

    actions.disconnectApp(connection.id);
    expect(state().connections.some((c) => c.id === connection.id)).toBe(false);
  });

  it("reset cancels a bot reply that's still on its way", () => {
    vi.useFakeTimers();
    actions.sendMessage("t_sales", "Hi");
    actions.reset();
    const before = messagesIn("t_sales").length;

    finishBotReply();
    expect(messagesIn("t_sales")).toHaveLength(before);
  });

  it("reset brings back the original mock data", async () => {
    await actions.forgetMemory("b_inbox", "mem_1");
    actions.reset();
    expect(state().memories.some((m) => m.id === "mem_1")).toBe(true);
  });
});
