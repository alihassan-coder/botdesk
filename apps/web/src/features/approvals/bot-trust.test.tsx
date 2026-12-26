import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { getStoreSnapshot } from "@/data/store";
import { renderUI } from "@/test/render";
import { apiMe, signInOnApi, withFakeApi } from "@/test/fake-api";
import { BotDetails } from "@/features/threads/bot-details";

/* A bot's record as an employee (ADR 0041) in its details: what it does by itself, and Ask me again (once "Always allowed"). */

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), back: vi.fn(), replace: vi.fn() }) }));

const TITLE = "What it does by itself";
const showBot = (id: string) => renderUI(<BotDetails bot={getStoreSnapshot().bots.find((b) => b.id === id)!} />);
const rows = async () => within(await screen.findByRole("list", { name: TITLE })).getAllByRole("listitem");

describe("the demo's Inbox Manager", () => {
  it("reads in one glance: its question, what it does, what it's earning, what always asks", async () => {
    showBot("b_inbox");

    const [question, labels, drafts, archive, send, limits] = await rows();
    expect(screen.getByText("It does one thing by itself, and asks before everything else that leaves BotDesk.")).toBeInTheDocument();
    expect(question).toHaveTextContent("May I draft an email on ali@acme.dev without asking, also after I've read an email or a web page?");
    expect(labels).toHaveTextContent(/Add email labels.*you said yes.*By itself since Nov 3/);
    expect(drafts).toHaveTextContent(/Draft an email.*team@acme.dev.*3 of 5 approved/);
    expect(archive).toHaveTextContent("It can't earn this. You can choose Always allow when it asks");
    expect(send).toHaveTextContent("It has read outside text first each time");
    expect(send).toHaveTextContent("Always asks");
    expect(limits).toHaveTextContent("Always asks: spending money, deleting for good, sign-ins and access, clicking and typing on websites, and sending after it has read outside text.");
  });

  it("Yes: one sentence takes the question's place, and it's listed", async () => {
    const { user } = showBot("b_inbox");
    await user.click(await screen.findByRole("button", { name: "Yes" }));

    const [answered, ...kinds] = await rows();
    expect(within(answered).getByText(/^Inbox Manager can draft an email on ali@acme.dev without asking now/)).toHaveFocus();
    expect(kinds.find((row) => row.textContent?.includes("Draft an email"))).toHaveTextContent("By itself since today");
    expect(getStoreSnapshot().approvals.find((a) => a.id === "a_5")?.promotion?.status).toBe("accepted");
  });

  it("Never can be let go of", async () => {
    const { user } = showBot("b_inbox");
    await user.click(await screen.findByRole("button", { name: "Never" }));
    const drafts = (await rows()).find((row) => row.textContent?.includes("You said never"))!;

    await user.click(within(drafts).getByRole("button", { name: "Let it ask again" }));

    expect(await screen.findByText("0 of 5 approved")).toBeInTheDocument();
  });

  it("Ask me again takes it back, and it can be given back", async () => {
    const { user } = showBot("b_inbox");
    await user.click(await screen.findByRole("button", { name: "Change: Add email labels" }));
    await user.click(await screen.findByRole("menuitem", { name: "Ask me again" }));

    const labels = (await rows()).find((row) => row.textContent?.includes("Add email labels"))!;
    expect(labels).toHaveTextContent("Asks again, since you asked it to today");
    await user.click(within(labels).getByRole("button", { name: "Give it back" }));
    await waitFor(() => expect(labels).toHaveTextContent("By itself since today"));
  });

  it("a new bot says so", async () => {
    showBot("b_chief");
    expect(await screen.findByText("New. It asks before everything that leaves BotDesk.")).toBeInTheDocument();
  });

  it("a read-only bot has nothing to earn", async () => {
    showBot("b_talent");
    expect(await screen.findByText("Read-only: it changes and sends nothing.")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: TITLE })).not.toBeInTheDocument();
  });
});

describe("on the API", () => {
  const api = withFakeApi();
  const TRUST = "GET /api/v1/orgs/o1/bots/b1/trust";
  const kind = (patch: Record<string, unknown> = {}) => ({
    key: "run", state: "by-itself", tool: "computer.run", title: "Run a command", commandPrefix: "npm test", accountLabel: null,
    since: "2026-12-01T09:05:00Z", ruleId: "rule1", savedBy: { id: "u1", name: "Zara" }, canRemove: true, stillAsksWhenTainted: true,
    approvedInARow: 0, approvalsNeeded: 0, days: 0, daysNeeded: 0, why: null, counts: { approved: 9, edited: 0, denied: 0, expired: 0 }, promotion: null, ...patch,
  });
  const record = (patch: Record<string, unknown> = {}) => ({
    level: "ask-before-acting", question: null, kinds: [], limits: [], counts: { approved: 9, edited: 1, denied: 0, expired: 0 }, latest: [], ...patch,
  });

  async function show(body: unknown) {
    api.routes[TRUST] = { status: 200, body };
    api.routes["GET /api/v1/orgs/o1/members"] = { status: 200, body: [{ ...apiMe.user, role: "member" }] };
    await signInOnApi();
    return showBot("b1");
  }

  it("lists exactly what a rule covers, who said yes, and Ask me again only for who may", async () => {
    const omars = kind({ key: "label", title: "Label an email", commandPrefix: null, accountLabel: "omar@acme.dev", savedBy: { id: "u2", name: "Omar" }, canRemove: false, stillAsksWhenTainted: false });
    await show(record({ kinds: [kind(), omars] }));

    const [command, label] = await rows();
    expect(within(command).getByText("npm test")).toHaveClass("font-mono");
    expect(command).toHaveTextContent("Commands starting with npm test");
    expect(command).toHaveTextContent("Still asks after reading outside text");
    expect(within(command).getByRole("button", { name: "Change: Run a command, npm test" })).toBeInTheDocument();
    expect(label).toHaveTextContent("omar@acme.dev, Omar said yes");
    expect(within(label).queryByRole("button")).not.toBeInTheDocument();
  });

  it("with enough approvals but too few days, says the days", async () => {
    await show(record({ kinds: [kind({ state: "on-its-way", ruleId: null, since: null, savedBy: null, canRemove: false, approvedInARow: 12, approvalsNeeded: 10, days: 1, daysNeeded: 3 })] }));
    expect(await screen.findByText("10 of 10 approved, on 1 of 3 days")).toBeInTheDocument();
  });

  it("a kind it can't earn shows no progress, says why, and waits behind Show more with the rest", async () => {
    const cant = Array.from({ length: 7 }, (_, i) => kind({ key: `k${i}`, commandPrefix: `git push ${i}`, state: "always-asks", ruleId: null, savedBy: null, why: "not-earned" }));
    const never = kind({ key: "never", title: "Send an email", commandPrefix: null, state: "always-asks", ruleId: null, savedBy: null, why: "never" });
    await show(record({ kinds: [...cant, never] }));

    const shown = await rows();
    expect(shown).toHaveLength(6); // your own "never" doesn't wait
    expect(shown[0]).toHaveTextContent("It can't earn this. You can choose Always allow when it asks");
    expect(shown[0]).not.toHaveTextContent("approved");
    expect(screen.getByRole("button", { name: "Show 2 more" })).toBeInTheDocument();
    expect(screen.queryByText(/Once enough in a row are approved/)).not.toBeInTheDocument();
  });

  it("shows five on their way, then the rest when asked", async () => {
    const many = Array.from({ length: 8 }, (_, i) => kind({ key: `k${i}`, title: `Action ${i}`, state: "on-its-way", ruleId: null, commandPrefix: null, approvalsNeeded: 10 }));
    const { user } = await show(record({ kinds: many }));
    expect(await rows()).toHaveLength(5);
    await user.click(screen.getByRole("button", { name: "Show 3 more" }));
    expect(await rows()).toHaveLength(8);
  });

  it("shows the totals and the latest decisions, each a link to its chat", async () => {
    const latest = [{ approvalId: "a1", threadId: "t1", title: "Send an email", summary: "To sara@acme.dev", status: "denied", note: "Too early", decidedBy: { id: "u1", name: "Zara" }, decidedAt: "2026-12-01T09:05:00Z" }];
    await show(record({ latest }));

    expect(await screen.findByText("So far: 9 approved, 1 changed first")).toBeInTheDocument();
    const link = within(screen.getByRole("list", { name: "Latest decisions" })).getByRole("link");
    expect(link).toHaveAttribute("href", "/chat/t1");
    expect(link).toHaveTextContent("To sara@acme.devYou said: Too early");
  });

  it("a record that couldn't load says why", async () => {
    await signInOnApi();
    api.routes[TRUST] = { status: 500, body: { detail: "Down for a moment." } };
    showBot("b1");
    expect(await screen.findByText("Down for a moment.")).toBeInTheDocument();
  });
});
