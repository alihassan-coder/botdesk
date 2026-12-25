import { describe, expect, it } from "vitest";
import type { ApiApproval, ApiDesktop, ApiLocalAgent, ApiLocalTurn } from "./types";
import { asUtc, toApiBot, toApproval, toDesktop, toLocalTurn, toBot, toCloudComputer, toComputerProvider, toMemoryKey, toMessage, toOrg, toThread, toUsage, toUser } from "./map";

describe("API → web shapes", () => {
  it("a user gets the role they hold in the org and shows as online", () => {
    expect(toUser({ id: "u1", name: "Zara", email: "zara@example.com", handle: "zara" }, "admin")).toEqual({
      id: "u1", name: "Zara", email: "zara@example.com", handle: "zara", role: "admin", presence: "online",
    });
  });

  it("an org drops the viewer's role, which belongs to the user, and keeps its default for new bots and its ceiling", () => {
    const apiOrg = { id: "o1", name: "Acme", slug: "acme", role: "owner", defaultSecurityLevel: "read-only", maxSecurityLevel: "ask-before-acting" } as const;
    expect(toOrg(apiOrg)).toEqual({
      id: "o1", name: "Acme", slug: "acme", defaultSecurityLevel: "read-only", maxSecurityLevel: "ask-before-acting",
      // Sent without the chat history settings: summaries on, messages kept forever.
      historySummaries: true, historyRetentionDays: null, defaultModelId: null, checkersAnswered: true,
    });
    expect(toOrg({ ...apiOrg, historySummaries: false, historyRetentionDays: 90 })).toMatchObject({ historySummaries: false, historyRetentionDays: 90 });
  });

  it("a memory key keeps only its provider, last 4 and check time; none means the server's", () => {
    expect(toMemoryKey({ provider: "gemini", keyHint: "abcd", checkedAt: "2026-11-26T08:00:00" })).toEqual({
      provider: "gemini", keyHint: "abcd", checkedAt: "2026-11-26T08:00:00Z",
    });
    expect(toMemoryKey({ provider: null, keyHint: null, checkedAt: null })).toEqual({});
  });

  const apiBot = {
    id: "b1", name: "Scout", handle: "scout", role: "Research", description: "Finds things.", instructions: "Be brief.",
    avatarColor: "sky", modelId: "openai:gpt-5.5", securityLevel: "read-only", monthlyBudgetUsd: 30, memoryEnabled: false, status: "idle",
    createdAt: "2026-11-12T08:00:00Z",
  } as const;

  it("a bot gets safe defaults for what the API doesn't have yet, and keeps its model id", () => {
    expect(toBot(apiBot)).toEqual({
      id: "b1", name: "Scout", handle: "scout", role: "Research", description: "Finds things.", instructions: "Be brief.",
      avatarColor: "sky", modelId: "openai:gpt-5.5", securityLevel: "read-only", monthlyBudgetUsd: 30, memoryEnabled: false, status: "idle",
      createdAt: "2026-11-12T08:00:00Z", computer: "browser", computerMode: "none", connectionIds: [], spentThisMonthUsd: 0,
    });
    // ADR 0020: a newer API says which computer the bot works on.
    expect(toBot({ ...apiBot, computer: "cloud" }).computer).toBe("cloud");
  });

  it("an empty or unknown model id passes through, so the screen can say 'Default model'", () => {
    expect(toBot({ ...apiBot, modelId: "" }).modelId).toBe("");
    expect(toBot({ ...apiBot, modelId: "custom-1:llama3.2:latest" }).modelId).toBe("custom-1:llama3.2:latest");
  });

  it("sending a bot keeps only the fields the API takes, with whole-dollar budgets", () => {
    expect(toApiBot({ name: "Scout", modelId: "anthropic:claude-opus-5-5", monthlyBudgetUsd: 12.6, memoryEnabled: false, computerMode: "own" })).toEqual({
      name: "Scout", modelId: "anthropic:claude-opus-5-5", monthlyBudgetUsd: 13, memoryEnabled: false,
    });
    expect(toApiBot({ computer: "cloud" })).toEqual({ computer: "cloud" });
  });

  it("a chat starts read, and only DMs have a bot", () => {
    const participants = [{ type: "user" as const, id: "u1" }];
    const group = { id: "t1", kind: "group" as const, title: "Launch", botId: null, leadBotId: null, createdBy: null, participants, lastMessageAt: "2026-11-12T08:00:00Z", lastMessagePreview: "Hi" };
    expect(toThread(group)).toEqual({ id: "t1", kind: "group", title: "Launch", participants, lastMessageAt: "2026-11-12T08:00:00Z", lastMessagePreview: "Hi", unread: 0 });
  });

  it("a group keeps its lead and who made it", () => {
    const group = {
      id: "t1", kind: "group" as const, title: "Launch", botId: null, leadBotId: "b1", createdBy: "u1",
      participants: [], lastMessageAt: "2026-11-12T08:00:00Z", lastMessagePreview: "",
    };
    expect(toThread(group)).toMatchObject({ leadBotId: "b1", createdBy: "u1" });
  });

  it("a chat's unread count comes from the API, and reads as 0 when it isn't sent", () => {
    const dm = {
      id: "t1", kind: "dm" as const, title: "Scout", botId: "b1", leadBotId: null, createdBy: "u1",
      participants: [], lastMessageAt: "2026-11-12T08:00:00Z", lastMessagePreview: "Found 3.",
    };
    expect(toThread({ ...dm, unread: 3 }).unread).toBe(3);
    expect(toThread(dm).unread).toBe(0);
  });

  it("a message keeps the parts the web app can show, and system messages have no author id", () => {
    const message = toMessage({
      id: "m1", threadId: "t1", author: { type: "system", id: null }, status: "complete", createdAt: "2026-11-12T08:00:00Z",
      parts: [{ type: "text", text: "Hi" }, { type: "hologram", frames: 3 }],
    });
    expect(message).toEqual({
      id: "m1", threadId: "t1", author: { type: "system", id: "system" }, status: "complete", createdAt: "2026-11-12T08:00:00Z",
      parts: [{ type: "text", text: "Hi" }],
    });
  });

  it("a saved reply keeps its tool lines, so a reloaded chat still says what the bot used", () => {
    const line = { type: "tool-call", toolExecutionId: "x1", tool: "demo.send_email", status: "succeeded" };
    const message = toMessage({
      id: "m1", threadId: "t1", author: { type: "bot", id: "b1" }, status: "complete", createdAt: "2026-11-12T08:00:00Z",
      parts: [{ type: "approval", approvalId: "a1" }, line, { type: "text", text: "Sent." }],
    });
    expect(message.parts).toEqual([{ type: "approval", approvalId: "a1" }, line, { type: "text", text: "Sent." }]);
  });

  it("a reply that stopped at its limit is whole, and knows the run Continue goes on with", () => {
    const text = "This run reached its limit of 50 model steps.";
    const message = toMessage({
      id: "m1", threadId: "t1", author: { type: "bot", id: "b1" }, status: "complete", createdAt: "2026-11-12T08:00:00Z",
      parts: [{ type: "text", text: "Two of three done." }, { type: "limit-stop", runId: "r1", text }],
    });
    expect(message).toMatchObject({
      status: "complete", parts: [{ type: "text", text: "Two of three done." }], errorCode: "limit", error: text, stoppedRunId: "r1",
    });
  });

  it("a reply that can't be continued any more says why", () => {
    const stop = { type: "limit-stop", runId: "r1", text: "It reached its limit.", cantContinue: "Something was undone." };
    const message = toMessage({
      id: "m1", threadId: "t1", author: { type: "bot", id: "b1" }, status: "complete", createdAt: "2026-11-12T08:00:00Z", parts: [stop],
    });
    expect(message).toMatchObject({ stoppedRunId: "r1", cantContinue: "Something was undone." });
  });

  it("an attached file in the shared folder has no botId (the API's null)", () => {
    const file = { type: "file", fileId: "f1", botId: null, path: "chat/brief.pdf", contentType: "application/pdf", sizeBytes: 2048 };
    const message = toMessage({
      id: "m1", threadId: "t1", author: { type: "user", id: "u1" }, status: "complete", createdAt: "2026-11-12T08:00:00Z",
      parts: [file, { ...file, fileId: "f2", botId: "b1" }],
    });
    expect(message.parts).toEqual([
      { type: "file", fileId: "f1", path: "chat/brief.pdf", contentType: "application/pdf", sizeBytes: 2048 },
      { type: "file", fileId: "f2", botId: "b1", path: "chat/brief.pdf", contentType: "application/pdf", sizeBytes: 2048 },
    ]);
  });

  it("times without a zone (SQLite) are read as UTC; ones with a zone are kept", () => {
    expect(asUtc("2026-11-12T11:36:54.520126")).toBe("2026-11-12T11:36:54.520126Z");
    expect(asUtc("2026-11-12T11:36:54Z")).toBe("2026-11-12T11:36:54Z");
    expect(asUtc("2026-11-12T11:36:54+05:00")).toBe("2026-11-12T11:36:54+05:00");
  });
});

describe("toApproval", () => {
  const api = {
    id: "a1", runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "demo.send_email",
    title: "Send an email", summary: "To sara", riskClass: "external-send" as const,
    reason: "level=Ask before acting · risk=external-send · tainted=yes → ask", tainted: true,
    args: { to: "sara@acme.dev" }, finalArgs: { to: "omar@acme.dev" }, argsSchema: { type: "object", properties: {} },
    preview: [{ label: "To", value: "omar@acme.dev" }], status: "edited" as const,
    requestedAt: "2026-11-12T09:00:00", expiresAt: "2026-11-15T09:00:00", decidedAt: "2026-11-12T09:01:00", decidedBy: { id: "u1", name: "Ali" },
  };

  it("keeps what the card needs, reads times as UTC, and splits the decider into id and name", () => {
    expect(toApproval(api)).toEqual({
      id: "a1", botId: "b1", threadId: "t1", runId: "r1", tool: "demo.send_email", riskClass: "external-send", title: "Send an email", summary: "To sara",
      reason: api.reason, tainted: true, preview: api.preview, args: api.args, finalArgs: api.finalArgs, argsSchema: api.argsSchema,
      status: "edited", requestedAt: "2026-11-12T09:00:00Z", expiresAt: "2026-11-15T09:00:00Z",
      decidedAt: "2026-11-12T09:01:00Z", decidedBy: "u1", decidedByName: "Ali",
    });
  });

  it("keeps what a bot filled in on a page, and nothing where it filled in nothing", () => {
    const filled = [{ label: "Message", value: "See you at 9.\nAli" }];
    expect(toApproval({ ...api, filled })).toMatchObject({ filled });
    expect(toApproval({ ...api, filled: [] })).not.toHaveProperty("filled");
  });

  it("a waiting approval has no decision fields", () => {
    const pending = toApproval({ ...api, status: "pending", decidedAt: null, decidedBy: null, finalArgs: null });
    expect(pending).not.toHaveProperty("decidedBy");
    expect(pending).not.toHaveProperty("decidedAt");
  });
});

describe("toUsage", () => {
  const report = {
    days: [{ date: "2026-11-13", modelsUsd: 1.5, computersUsd: 0, inputTokens: 10, outputTokens: 2, unpricedTokens: 0 }],
    monthStart: "2026-11-01", monthToDateUsd: 1.5, orgBudgetUsd: null, unpricedTokens: 7, pricesChecked: "2026-11-13",
    bots: [{ botId: "b1", name: "Scout", spentUsd: 1.5, budgetUsd: null, inputTokens: 10, outputTokens: 2, unpricedTokens: 0 }],
  };

  it("keeps daily model spend as the chart's tokens series, and each bot's spend by id", () => {
    expect(toUsage(report)).toEqual({
      summary: {
        days: [{ date: "2026-11-13", tokensUsd: 1.5, computerUsd: 0, inputTokens: 10, outputTokens: 2, unpricedTokens: 0 }],
        monthToDateUsd: 1.5, unpricedTokens: 7,
      },
      spentByBot: { b1: 1.5 },
    });
  });

  it("an org budget of null is no limit; a number is kept", () => {
    expect(toUsage(report).summary.orgBudgetUsd).toBeUndefined();
    expect(toUsage({ ...report, orgBudgetUsd: 200 }).summary.orgBudgetUsd).toBe(200);
  });
});

describe("cloud computers (ADR 0020)", () => {
  it("a provider keeps its key's last 4, when it was checked and whether Orgo refused it; none is empty", () => {
    expect(toComputerProvider({ provider: "orgo", keyHint: "abcd", checkedAt: "2026-11-27T08:00:00", status: "key_refused" })).toEqual({
      provider: "orgo", keyHint: "abcd", checkedAt: "2026-11-27T08:00:00Z", status: "key_refused",
    });
    expect(toComputerProvider({ provider: null, keyHint: null, checkedAt: null, status: null })).toEqual({});
  });

  it("a computer drops what isn't known, and reads times as UTC", () => {
    expect(toCloudComputer({
      status: "running", name: "botdesk-scout", remoteId: "c1", cpu: 2, ram: 8, region: null, startedAt: "2026-11-27T09:00:00",
      lastUsedAt: null, idleStopsAt: "2026-11-27T09:20:00Z", error: null, orgoUrl: null, apps: [], previews: [],
    })).toEqual({
      status: "running", name: "botdesk-scout", cpu: 2, ram: 8, startedAt: "2026-11-27T09:00:00Z", idleStopsAt: "2026-11-27T09:20:00Z", apps: [], previews: [],
    });
  });
});

describe("local agents (ADR 0033)", () => {
  const claude: ApiLocalAgent = {
    id: "claude-code", name: "Claude Code", version: "2.1.347", status: "ready", detail: "Signed in with your Claude plan",
    signInCommand: "claude", usesApiKey: false, models: [{ id: "sonnet", name: "Sonnet" }],
  };

  it("a desktop reads its times as UTC, leaves out a time it doesn't have, and drops tools the web app doesn't know", () => {
    const desktop = toDesktop({
      id: "d1", name: "Ali's PC", platform: "win32", appVersion: "0.2.0", online: true, lastSeenAt: null, createdAt: "2026-12-18T09:58:00",
      tokenHint: "x9Qa", agents: [claude, { ...claude, id: "a-tool-from-later", name: "Later" }],
    });
    expect(desktop).toEqual({
      id: "d1", name: "Ali's PC", platform: "win32", appVersion: "0.2.0", alwaysOn: false, online: true, createdAt: "2026-12-18T09:58:00Z", tokenHint: "x9Qa",
      agents: [{ ...claude, models: [{ id: "sonnet", name: "Sonnet" }] }],
    });
    expect(toDesktop({ ...desktopOut, alwaysOn: true }).alwaysOn).toBe(true);
    expect(toDesktop({ ...desktopOut, lastSeenAt: "2026-12-18T10:00:00Z" }).lastSeenAt).toBe("2026-12-18T10:00:00Z");
  });

  it("a local turn's clock: the server's start time, or the moment we saw it go from queued to working, never a guess", () => {
    const queued: ApiLocalTurn = { id: "lt1", state: "queued", desktopId: "d1", desktopName: "Ali's PC", agent: "claude-code", agentName: "Claude Code", model: "sonnet", detail: null };
    const waiting = toLocalTurn(queued, undefined, "2026-12-18T10:00:00");
    expect(waiting).toEqual({
      id: "lt1", state: "queued", desktopId: "d1", desktopName: "Ali's PC", agent: "claude-code", agentName: "Claude Code", model: "sonnet",
      waitingSince: "2026-12-18T10:00:00Z",
    });
    // Seen going from queued to working: the clock starts at that event.
    const working = toLocalTurn({ ...queued, state: "working", detail: "Reading files…" }, waiting, "2026-12-18T10:00:05");
    expect(working).toMatchObject({ state: "working", detail: "Reading files…", startedAt: "2026-12-18T10:00:05Z" });
    expect(working.waitingSince).toBeUndefined();
    // A later status keeps the time it started.
    expect(toLocalTurn({ ...queued, state: "working", detail: "Running npm test" }, working, "2026-12-18T10:01:00Z").startedAt).toBe("2026-12-18T10:00:05Z");
    // The server's own time wins.
    expect(toLocalTurn({ ...queued, state: "working", startedAt: "2026-12-18T09:59:59Z" }, waiting, "2026-12-18T10:01:00Z").startedAt).toBe("2026-12-18T09:59:59Z");
    // Joined mid-turn (a reload, a status update) with no start time from the server: no clock rather than a wrong one.
    expect(toLocalTurn({ ...queued, state: "working" }, undefined, "2026-12-18T10:01:00Z").startedAt).toBeUndefined();
  });

  describe("a turn that waits (ADR 0040)", () => {
    const working: ApiLocalTurn = { id: "lt1", state: "working", desktopId: "d1", desktopName: "Ali's PC", agent: "claude-code", agentName: "Claude Code", model: "sonnet", detail: "Reading files" };
    const limited: ApiLocalTurn = { ...working, state: "waiting_limit", waitingReason: "limit", resumeAt: "2026-12-22T14:01:00" };

    it("takes the reason, the time it carries on and the plan, in either of the plan's shapes", () => {
      const plan = [{ text: "Read", status: "completed" }, { step: "Write", status: "in_progress" }, { status: "done" }];
      expect(toLocalTurn({ ...limited, plan }, undefined, "2026-12-22T11:00:00Z")).toMatchObject({
        state: "waiting_limit", waitingReason: "limit", resumeAt: "2026-12-22T14:01:00Z", waitingSince: "2026-12-22T11:00:00Z",
        plan: [{ step: "Read", done: true }, { step: "Write", done: false }],
      });
    });

    it("an older server sends none of it, and a newer one may send a reason this page doesn't know", () => {
      expect(toLocalTurn(working, undefined, undefined)).toEqual({
        id: "lt1", state: "working", desktopId: "d1", desktopName: "Ali's PC", agent: "claude-code", agentName: "Claude Code", model: "sonnet", detail: "Reading files",
      });
      expect(toLocalTurn({ ...limited, waitingReason: "weather", resumeAt: null, plan: null }, undefined, undefined)).not.toHaveProperty("waitingReason");
    });

    it("the wait's clock runs from when it began: kept through updates of the same wait, unknown when nobody saw it start", () => {
      const waiting = toLocalTurn(limited, toLocalTurn(working, undefined, undefined), "2026-12-22T11:00:00Z");
      expect(toLocalTurn({ ...limited, resumeAt: "2026-12-22T15:01:00Z" }, waiting, "2026-12-22T14:01:30Z").waitingSince).toBe("2026-12-22T11:00:00Z");
      expect(toLocalTurn(limited, undefined, undefined).waitingSince).toBeUndefined();
      expect(toLocalTurn({ ...limited, waitingSince: "2026-12-22T10:59:00" }, waiting, undefined).waitingSince).toBe("2026-12-22T10:59:00Z");
      // Back in the queue, a new wait begins, and the reset time is over.
      const again = toLocalTurn({ ...working, state: "queued", resumeAt: "2026-12-22T14:01:00Z" }, waiting, "2026-12-22T14:01:00Z");
      expect(again.waitingSince).toBe("2026-12-22T14:01:00Z");
      expect(again.resumeAt).toBeUndefined();
    });

    it("handed to another agent, it keeps the plan's progress but not the first agent's clock or status", () => {
      const before = toLocalTurn({ ...limited, plan: [{ step: "Read", status: "done" }] }, undefined, "2026-12-22T11:00:00Z");
      const handed = toLocalTurn({ ...working, agent: "codex", agentName: "Codex", state: "queued", detail: null }, before, "2026-12-22T11:30:00Z");
      expect(handed).toMatchObject({ agentName: "Codex", waitingSince: "2026-12-22T11:30:00Z", plan: [{ step: "Read", done: true }] });
      expect(handed.detail).toBeUndefined();
    });

    it("a saved reply may say what it waited for", () => {
      const message = { id: "m1", threadId: "t1", author: { type: "bot" as const, id: "b1" }, parts: [], status: "complete" as const, createdAt: "2026-12-22T14:05:00Z" };
      const wait = { agent: "claude-code", agentName: "Claude Code", desktopName: "Ali's PC" };
      const waited = { type: "waited", waits: [{ reason: "limit", ...wait }, { reason: "weather", ...wait }], seconds: 7800, requesterId: "u1" };
      const said = toMessage({ ...message, parts: [waited, { type: "text", text: "Done." }] });
      expect(said.waited).toEqual({ waits: [{ reason: "limit", ...wait }], ms: 7_800_000, requesterId: "u1" });
      expect(said.parts).toEqual([{ type: "text", text: "Done." }]);
      expect(toMessage(message)).not.toHaveProperty("waited");
    });
  });

  it("an approval from a local agent says which desktop and tool asked; others have none", () => {
    const desktop = { id: "d1", name: "Ali's PC", agent: "claude-code", agentName: "Claude Code" };
    expect(toApproval({ ...apiApproval, desktop }).desktop).toEqual(desktop);
    expect(toApproval({ ...apiApproval, desktop: null })).not.toHaveProperty("desktop");
    expect(toApproval(apiApproval)).not.toHaveProperty("desktop");
  });
});

const desktopOut: ApiDesktop = {
  id: "d1", name: "Ali's PC", platform: "win32", appVersion: "0.2.0", online: false, lastSeenAt: null, createdAt: "2026-12-18T09:58:00Z",
  tokenHint: "x9Qa", agents: [],
};

const apiApproval: ApiApproval = {
  id: "a1", runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "local.claude-code.Bash", title: "Run a command",
  summary: "npm test", riskClass: "destructive", reason: "", tainted: false, args: {}, finalArgs: null, argsSchema: null, preview: [],
  status: "pending", requestedAt: "2026-12-18T10:00:00Z", expiresAt: "2026-12-19T10:00:00Z", decidedAt: null, decidedBy: null,
};
