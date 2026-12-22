import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FakeEventSource } from "@/test/fake-event-source";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { actions, getStoreSnapshot as state } from "./store";

/* Always allow (ADR 0026) and earned trust (ADR 0041) on the API: a bot's record, what it asks, and your answer. */

const api = withFakeApi();
const TRUST = "/api/v1/orgs/o1/bots/b1/trust";
const RULE = "DELETE /api/v1/orgs/o1/bots/b1/approval-rules/rule1";
const CARD = "GET /api/v1/orgs/o1/approvals/a1";

const approval = (patch: Record<string, unknown> = {}) => ({
  id: "a1", runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "gmail.draft_email",
  title: "Draft an email", summary: "Draft to sara@acme.dev", riskClass: "write-external",
  reason: "level=Ask before acting · risk=write-external · tainted=no → ask", tainted: false,
  args: { to: "sara@acme.dev" }, finalArgs: null, argsSchema: null, preview: [], status: "pending",
  requestedAt: "2026-12-01T09:00:01Z", expiresAt: "2026-12-04T09:00:01Z", decidedAt: null, decidedBy: null,
  alwaysAllow: { commandPrefix: null, stillAsksWhenTainted: false },
  ...patch,
});
const zara = { id: "u1", name: "Zara" };
const approved = (patch: Record<string, unknown> = {}) => approval({ status: "approved", decidedBy: zara, decidedAt: "2026-12-01T09:01:00Z", ...patch });
const question = (patch: Record<string, unknown> = {}) => ({
  id: "p1", botId: "b1", status: "offered", tool: "gmail.draft_email", title: "Draft an email", commandPrefix: null, accountLabel: null,
  approvals: 5, approvedByYou: true, asksAgainAfter: 5, stillAsksWhenTainted: false, reason: null, detail: null,
  settledBy: null, settledAt: null, createdAt: "2026-12-01T09:01:00Z", canAnswer: true, ...patch,
});
const kind = (patch: Record<string, unknown> = {}) => ({
  key: "gmail.draft_email||", state: "by-itself", tool: "gmail.draft_email", title: "Draft an email", commandPrefix: null, accountLabel: null,
  since: "2026-12-01T09:05:00Z", ruleId: "rule1", savedBy: zara, canRemove: true, stillAsksWhenTainted: false,
  approvedInARow: 0, approvalsNeeded: 0, days: 0, daysNeeded: 0, why: null, counts: { approved: 5, edited: 0, denied: 0, expired: 0 }, promotion: null, ...patch,
});
const record = (patch: Record<string, unknown> = {}) => ({
  level: "ask-before-acting", question: null, kinds: [], limits: ["spend"], counts: { approved: 5, edited: 0, denied: 0, expired: 0 }, latest: [], ...patch,
});
const sent = (key: string) => api.sent.filter((r) => r.key === key);

async function withCard(patch: Record<string, unknown>) {
  api.routes["GET /api/v1/orgs/o1/approvals?status=pending"] = { status: 200, body: [] };
  api.routes["GET /api/v1/orgs/o1/approvals?status=all&limit=30"] = { status: 200, body: [approval(patch)] };
  await signInOnApi();
  await actions.loadApprovals();
}

describe("an approval on the API", () => {
  it("a card knows what Always allow would save, and the record behind it", async () => {
    await withCard({ record: { approvedInARow: 4, approvedByYou: true, last: { status: "approved", note: null, decidedBy: zara, decidedAt: "2026-11-30T09:00:00Z" } } });

    expect(state().approvals[0]).toMatchObject({
      alwaysAllow: { stillAsksWhenTainted: false },
      record: { approvedInARow: 4, approvedByYou: true, last: { status: "approved", by: zara } },
    });
  });

  it("approving with Always allow sends the rule, and a record that's showing is loaded again", async () => {
    api.routes[`GET ${TRUST}`] = { status: 200, body: record() };
    await signInOnApi();
    await actions.loadBotTrust("b1");
    api.routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 200, body: approved() };
    api.routes[`GET ${TRUST}`] = { status: 200, body: record({ kinds: [kind()] }) };

    await expect(actions.decideApproval("a1", "approve", undefined, { commandPrefix: "npm test" })).resolves.toEqual({ ok: true });

    expect(sent("POST /api/v1/orgs/o1/approvals/a1/decide")[0]?.body).toEqual({ decision: "approve", remember: { commandPrefix: "npm test" } });
    await expect.poll(() => state().botTrust.b1?.record?.kinds.map((k) => k.ruleId)).toEqual(["rule1"]);
  });

  it("a rule that can't be saved says why, and nothing is decided", async () => {
    await signInOnApi();
    const detail = "This command doesn't start with “npm run”.";
    api.routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 400, body: { detail } };

    await expect(actions.decideApproval("a1", "approve", undefined, { commandPrefix: "npm run" })).resolves.toEqual({
      ok: false, error: detail, reason: "invalid",
    });
  });

  it("denying says what was wrong", async () => {
    await withCard({});
    api.routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 200, body: approved({ status: "denied", note: "Wrong attachment" }) };

    await actions.decideApproval("a1", "deny", undefined, undefined, "Wrong attachment");

    expect(sent("POST /api/v1/orgs/o1/approvals/a1/decide")[0]?.body).toEqual({ decision: "deny", note: "Wrong attachment" });
    expect(state().approvals[0].note).toBe("Wrong attachment");
  });
});

describe("a bot's record on the API", () => {
  it("keeps the record while a newer one loads, and says why it couldn't", async () => {
    api.routes[`GET ${TRUST}`] = { status: 200, body: record({ kinds: [kind()] }) };
    await signInOnApi();
    await actions.loadBotTrust("b1");
    expect(state().botTrust.b1?.record?.kinds[0]).toEqual({
      key: "gmail.draft_email||", state: "by-itself", title: "Draft an email", since: "2026-12-01T09:05:00Z", ruleId: "rule1", savedBy: zara,
      canRemove: true, stillAsksWhenTainted: false, approvedInARow: 0, approvalsNeeded: 0, days: 0, daysNeeded: 0,
    });

    api.routes[`GET ${TRUST}`] = { status: 500, body: { detail: "Down for a moment." } };
    await actions.loadBotTrust("b1");

    expect(state().botTrust.b1).toMatchObject({ loading: false, error: "Down for a moment.", record: { kinds: [{ ruleId: "rule1" }] } });
  });

  it("an answer brings the new record, and the card it was asked under says what became of it", async () => {
    await withCard(approved({ promotion: question() }));
    api.routes[`POST ${TRUST}/p1`] = { status: 200, body: record({ kinds: [kind()] }) };
    api.routes[CARD] = { status: 200, body: approved({ promotion: question({ status: "accepted" }) }) };

    await expect(actions.answerPromotion("b1", "p1", "yes")).resolves.toEqual({ ok: true });

    expect(sent(`POST ${TRUST}/p1`)[0]?.body).toEqual({ answer: "yes" });
    expect(state().botTrust.b1?.record?.kinds[0]?.state).toBe("by-itself");
    expect(state().approvals[0].promotion?.status).toBe("accepted");
  });

  it("a question that closed meanwhile says so, and leaves the card", async () => {
    await withCard(approved({ promotion: question() }));
    const detail = "One of these was changed or denied since, so it keeps asking.";
    api.routes[`POST ${TRUST}/p1`] = { status: 409, body: { detail } };
    api.routes[CARD] = { status: 200, body: approved({ promotion: null }) };

    await expect(actions.answerPromotion("b1", "p1", "yes")).resolves.toEqual({ ok: false, error: detail });

    await expect.poll(() => state().approvals[0].promotion).toBeUndefined();
  });

  it("asking again removes the rule; one someone else removed first is gone too", async () => {
    api.routes[`GET ${TRUST}`] = { status: 200, body: record({ kinds: [kind()] }) };
    await signInOnApi();
    await actions.loadBotTrust("b1");
    api.routes[RULE] = { status: 404, body: { detail: "This rule doesn't exist any more." } };
    api.routes[`GET ${TRUST}`] = { status: 200, body: record() };

    await expect(actions.removeApprovalRule("b1", "rule1")).resolves.toEqual({ ok: true });

    expect(state().botTrust.b1?.record?.kinds).toEqual([]);
  });

  it("a rule you may not remove stays, with why", async () => {
    api.routes[`GET ${TRUST}`] = { status: 200, body: record({ kinds: [kind()] }) };
    await signInOnApi();
    await actions.loadBotTrust("b1");
    const detail = "Only owners, admins and whoever saved this rule can remove it.";
    api.routes[RULE] = { status: 403, body: { detail } };

    await expect(actions.removeApprovalRule("b1", "rule1")).resolves.toEqual({ ok: false, error: detail });
    expect(state().botTrust.b1?.record?.kinds.map((k) => k.ruleId)).toEqual(["rule1"]);
  });
});

describe("what a chat's events say about trust", () => {
  beforeEach(() => vi.stubGlobal("EventSource", FakeEventSource));
  afterEach(() => vi.unstubAllGlobals());

  async function openChat() {
    api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [] };
    api.routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [], lastEventId: 0, replayFrom: 0 } };
    api.routes["GET /api/v1/orgs/o1/approvals?status=all&threadId=t1"] = { status: 200, body: [approval()] };
    api.routes["GET /api/v1/orgs/o1/approvals?status=pending"] = { status: 200, body: [] };
    await signInOnApi();
    const close = actions.openThread("t1");
    await vi.waitFor(() => expect(state().approvals).toHaveLength(1));
    return close;
  }

  it("a decision's event keeps your question on the card, and trust_updated brings a new one", async () => {
    await openChat();
    api.routes[CARD] = { status: 200, body: approved({ promotion: question() }) };

    FakeEventSource.last?.emit("approval_decided", { data: { approval: approved() } });
    FakeEventSource.last?.emit("trust_updated", { data: { botId: "b1", approvalId: "a1" } });
    await vi.waitFor(() => expect(state().approvals[0].promotion?.id).toBe("p1"));

    FakeEventSource.last?.emit("approval_decided", { data: { approval: approved() } }); // heard again: it says nothing about the question
    expect(state().approvals[0].promotion?.id).toBe("p1");
  });
});
