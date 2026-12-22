import { describe, expect, it } from "vitest";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { actions, getStoreSnapshot as state } from "./store";

/* Always allow (ADR 0026) on the API: saved while approving, a bot's list with who saved each, removing one. */

const api = withFakeApi();

const approval = (patch: Record<string, unknown> = {}) => ({
  id: "a1", runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "computer.run",
  title: "Run a command", summary: "Run `npm test` on the bot's computer", riskClass: "write-external",
  reason: "level=Ask before acting · risk=write-external · tainted=no → ask", tainted: false,
  args: { command: "npm test", cwd: "", timeout: 120 }, finalArgs: null, argsSchema: null,
  preview: [{ label: "Command", value: "npm test" }], status: "pending",
  requestedAt: "2026-12-01T09:00:01Z", expiresAt: "2026-12-04T09:00:01Z", decidedAt: null, decidedBy: null,
  alwaysAllow: { commandPrefix: "npm test", stillAsksWhenTainted: true },
  ...patch,
});

const apiRule = {
  id: "rule1", botId: "b1", tool: "computer.run", title: "Run a command", commandPrefix: "npm test",
  connectionId: null, accountLabel: null, createdBy: { id: "u1", name: "Zara" }, createdAt: "2026-12-01T09:05:00Z",
};
const RULES = "GET /api/v1/orgs/o1/bots/b1/approval-rules";

describe("always allow, on the API", () => {
  it("a card knows what Always allow would save", async () => {
    api.routes["GET /api/v1/orgs/o1/approvals?status=pending"] = { status: 200, body: [approval(), approval({ id: "a2", alwaysAllow: null })] };
    api.routes["GET /api/v1/orgs/o1/approvals?status=all&limit=30"] = { status: 200, body: [] };
    await signInOnApi();
    await actions.loadApprovals();

    const byId = Object.fromEntries(state().approvals.map((a) => [a.id, a]));
    expect(byId.a1.alwaysAllow).toEqual({ commandPrefix: "npm test", stillAsksWhenTainted: true });
    expect(byId.a2.alwaysAllow).toBeUndefined();
  });

  it("loadApprovalRules keeps a bot's rules, with who saved each", async () => {
    api.routes[RULES] = { status: 200, body: [apiRule] };
    await signInOnApi();

    await expect(actions.loadApprovalRules("b1")).resolves.toEqual({ ok: true });

    expect(state().approvalRules.b1).toEqual({
      loading: false,
      items: [{ id: "rule1", botId: "b1", tool: "computer.run", title: "Run a command", commandPrefix: "npm test", createdBy: "u1", createdByName: "Zara", createdAt: "2026-12-01T09:05:00Z" }],
    });
  });

  it("approving with Always allow sends the rule, and the bot's list shows it", async () => {
    api.routes[RULES] = { status: 200, body: [] };
    await signInOnApi();
    await actions.loadApprovalRules("b1");
    api.routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 200, body: approval({ status: "approved", decidedBy: { id: "u1", name: "Zara" } }) };
    api.routes[RULES] = { status: 200, body: [apiRule] };

    await expect(actions.decideApproval("a1", "approve", undefined, { commandPrefix: "npm test" })).resolves.toEqual({ ok: true });

    expect(api.sent.find((r) => r.key === "POST /api/v1/orgs/o1/approvals/a1/decide")?.body).toEqual({
      decision: "approve", remember: { commandPrefix: "npm test" },
    });
    await expect.poll(() => state().approvalRules.b1?.items.map((r) => r.id)).toEqual(["rule1"]);
  });

  it("a rule that can't be saved says why, and nothing is decided", async () => {
    await signInOnApi();
    const detail = "This command doesn't start with “npm run”.";
    api.routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 400, body: { detail } };

    await expect(actions.decideApproval("a1", "approve", undefined, { commandPrefix: "npm run" })).resolves.toEqual({
      ok: false, error: detail, reason: "invalid",
    });
  });

  it("removeApprovalRule takes it off the list; one someone else removed first goes too", async () => {
    api.routes[RULES] = { status: 200, body: [apiRule, { ...apiRule, id: "rule2", commandPrefix: "git status" }] };
    await signInOnApi();
    await actions.loadApprovalRules("b1");
    api.routes["DELETE /api/v1/orgs/o1/bots/b1/approval-rules/rule1"] = { status: 204 };
    api.routes["DELETE /api/v1/orgs/o1/bots/b1/approval-rules/rule2"] = { status: 404, body: { detail: "This rule doesn't exist any more." } };

    await expect(actions.removeApprovalRule("b1", "rule1")).resolves.toEqual({ ok: true });
    await expect(actions.removeApprovalRule("b1", "rule2")).resolves.toEqual({ ok: true });

    expect(state().approvalRules.b1?.items).toEqual([]);
  });

  it("a rule you may not remove stays, with why", async () => {
    api.routes[RULES] = { status: 200, body: [apiRule] };
    await signInOnApi();
    await actions.loadApprovalRules("b1");
    const detail = "Only owners, admins and whoever saved this rule can remove it.";
    api.routes["DELETE /api/v1/orgs/o1/bots/b1/approval-rules/rule1"] = { status: 403, body: { detail } };

    await expect(actions.removeApprovalRule("b1", "rule1")).resolves.toEqual({ ok: false, error: detail });
    expect(state().approvalRules.b1?.items.map((r) => r.id)).toEqual(["rule1"]);
  });
});
