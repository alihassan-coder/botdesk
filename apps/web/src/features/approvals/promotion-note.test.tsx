import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { actions, getStoreSnapshot } from "@/data/store";
import { renderUI } from "@/test/render";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { ApprovalCard } from "./approval-card";

/* Earned trust (ADR 0041) on an approval card: the record line, saying what was wrong, the bot's question and losing it. */

describe("on the demo's cards", () => {
  it("a waiting card remembers what was wrong last time", () => {
    renderUI(<ApprovalCard approvalId="a_1" />);
    expect(screen.getByText("You denied this last time: last year's pricing sheet")).toBeInTheDocument();
  });

  it("a card with nothing worth saying says nothing", () => {
    renderUI(<ApprovalCard approvalId="a_2" />);
    expect(screen.queryByText(/last time|in a row/)).not.toBeInTheDocument();
  });

  it("Deny asks what was wrong, and Enter denies with it", async () => {
    const { user } = renderUI(<ApprovalCard approvalId="a_2" />);
    await user.click(screen.getByRole("button", { name: "Deny" }));

    expect(screen.getByLabelText(/What was wrong/)).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    await user.keyboard("Too short{Enter}");

    expect(await screen.findByText(/^Denied by you/, { selector: "p[tabindex]" })).toHaveFocus();
    expect(screen.getByText("Said: Too short")).toBeInTheDocument();
    expect(getStoreSnapshot().approvals.find((a) => a.id === "a_2")).toMatchObject({ status: "denied", note: "Too short" });
  });

  it("Back leaves it waiting, with focus on Deny", async () => {
    const { user } = renderUI(<ApprovalCard approvalId="a_2" />);
    await user.click(screen.getByRole("button", { name: "Deny" }));
    await user.click(screen.getByRole("button", { name: "Back" }));

    expect(screen.getByRole("button", { name: "Deny" })).toHaveFocus();
    expect(getStoreSnapshot().approvals.find((a) => a.id === "a_2")?.status).toBe("pending");
  });

  it("the bot asks under the approval that earned it, and your answer takes the question's place", async () => {
    const { user } = renderUI(<ApprovalCard approvalId="a_5" />);
    const question = screen.getByText("“You've approved my last 5 without changing one. May I draft an email on ali@acme.dev without asking, also after I've read an email or a web page?”");
    expect(question.closest("[aria-live=polite]")).toBeInTheDocument();
    const answers = screen.getByRole("group", { name: "Answer Inbox Manager" });
    expect(within(answers).getAllByRole("button").map((b) => b.textContent?.trim())).toEqual(["Yes", "Not yet", "Never"]);

    await user.click(screen.getByRole("button", { name: "Not yet" }));

    const outcome = await screen.findByText("Inbox Manager keeps asking, and brings this up again after 5 more in a row.");
    expect(outcome).toHaveFocus();
    expect(screen.queryByRole("group", { name: "Answer Inbox Manager" })).not.toBeInTheDocument();
  });
});

describe("on the API", () => {
  const api = withFakeApi();
  const TRUST = "/api/v1/orgs/o1/bots/b1/trust";
  const zara = { id: "u1", name: "Zara" };
  const promotion = (patch: Record<string, unknown> = {}) => ({
    id: "p1", botId: "b1", status: "offered", tool: "gmail.send_email", title: "Send an email", commandPrefix: null, accountLabel: null,
    approvals: 10, approvedByYou: true, asksAgainAfter: 10, stillAsksWhenTainted: true, reason: null, detail: null,
    settledBy: null, settledAt: null, createdAt: "2026-12-01T09:01:00Z", canAnswer: true, ...patch,
  });
  const card = (patch: Record<string, unknown> = {}) => ({
    id: "a1", runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "gmail.send_email", title: "Send an email",
    summary: "To sara@acme.dev", riskClass: "external-send", reason: "", tainted: false, args: {}, finalArgs: null, argsSchema: null,
    preview: [], status: "approved", requestedAt: "2026-12-01T09:00:00Z", expiresAt: "2099-12-04T09:00:00Z",
    decidedAt: "2026-12-01T09:01:00Z", decidedBy: zara, ...patch,
  });
  const empty = { level: "ask-before-acting", question: null, kinds: [], limits: [], counts: { approved: 1, edited: 0, denied: 0, expired: 0 }, latest: [] };

  async function showCard(patch: Record<string, unknown>) {
    api.routes["GET /api/v1/orgs/o1/approvals?status=pending"] = { status: 200, body: [] };
    api.routes["GET /api/v1/orgs/o1/approvals?status=all&limit=30"] = { status: 200, body: [card(patch)] };
    await signInOnApi();
    await actions.loadApprovals();
    return renderUI(<ApprovalCard approvalId="a1" />);
  }

  it("says where a yes stops: after outside text it still asks", async () => {
    await showCard({ promotion: promotion() });
    expect(screen.getByText("It still asks once it has read outside text, like an email or a web page.")).toBeInTheDocument();
  });

  it("a denial that took it back says why in the bot's words, and Give it back answers yes", async () => {
    const lost = promotion({ status: "lost", reason: "denied", settledBy: zara, settledAt: "2026-12-01T09:01:00Z" });
    const { user } = await showCard({ status: "denied", note: "Wrong attachment", promotion: lost });
    expect(screen.getByText("“I'll ask first again, because you denied this one.”")).toBeInTheDocument();
    api.routes[`POST ${TRUST}/p1`] = { status: 200, body: empty };
    api.routes["GET /api/v1/orgs/o1/approvals/a1"] = { status: 200, body: card({ status: "denied", promotion: { ...lost, status: "accepted" } }) };

    await user.click(screen.getByRole("button", { name: "Give it back" }));

    expect(await screen.findByText(/^Scout can send an email without asking now/)).toHaveFocus();
    expect(api.sent.find((r) => r.key === `POST ${TRUST}/p1`)?.body).toEqual({ answer: "yes" });
  });

  it("someone who may not answer sees why it asks again, without the button", async () => {
    await showCard({ status: "denied", promotion: promotion({ status: "lost", reason: "denied", settledBy: { id: "u2", name: "Omar" }, canAnswer: false }) });
    expect(screen.getByText("“I'll ask first again, because Omar denied this one.”")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("a local agent's question is denied in one click: its answer has no room for a reason", async () => {
    const { user } = await showCard({
      status: "pending", decidedAt: null, decidedBy: null, desktop: { id: "d1", name: "Ali's PC", agent: "claude-code", agentName: "Claude Code" },
    });
    api.routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 200, body: card({ status: "denied" }) };
    await user.click(screen.getByRole("button", { name: "Deny" }));
    await waitFor(() => expect(api.sent.find((r) => r.key.endsWith("/a1/decide"))?.body).toEqual({ decision: "deny" }));
  });
});
