import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { actions, getStoreSnapshot } from "@/data/store";
import { renderUI } from "@/test/render";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { ApprovalCard } from "./approval-card";

/* Always allow (ADR 0026) on an approval card: offered only when a rule may cover the call, saying exactly what it allows. */

const api = withFakeApi();
const DECIDE = "POST /api/v1/orgs/o1/approvals/a1/decide";

const approval = (patch: Record<string, unknown> = {}) => ({
  id: "a1", runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "computer.run",
  title: "Run a command", summary: "Run `npm test -- --watch=false` on the bot's computer", riskClass: "write-external",
  reason: "level=Ask before acting · risk=write-external · tainted=no → ask", tainted: false,
  args: { command: "npm test -- --watch=false", cwd: "", timeout: 120 }, finalArgs: null, argsSchema: null,
  preview: [{ label: "Command", value: "npm test -- --watch=false" }], status: "pending",
  requestedAt: "2026-12-01T09:00:00Z", expiresAt: "2099-12-04T09:00:00Z", decidedAt: null, decidedBy: null,
  alwaysAllow: { commandPrefix: "npm test", stillAsksWhenTainted: true },
  ...patch,
});

async function showCard(patch: Record<string, unknown> = {}) {
  api.routes["GET /api/v1/orgs/o1/approvals?status=all&limit=30"] = { status: 200, body: [approval(patch)] };
  await signInOnApi();
  await actions.loadApprovals();
  return renderUI(<ApprovalCard approvalId="a1" />);
}

const sentDecision = () => api.sent.find((r) => r.key === DECIDE)?.body;

describe("Always allow on an approval card", () => {
  it("offers the commands that start with the same words, and approving saves them", async () => {
    const { user } = await showCard();
    api.routes[DECIDE] = { status: 200, body: approval({ status: "approved", decidedBy: { id: "u1", name: "Zara" } }) };

    await user.click(screen.getByRole("checkbox", { name: /Always allow/ }));
    const words = screen.getByRole("textbox", { name: "Commands starting with" });
    expect(words).toHaveValue("npm test");
    expect(screen.getByText(/Still asks once Scout has read outside content/)).toBeInTheDocument();
    await user.clear(words);
    await user.type(words, "npm");
    await user.click(screen.getByRole("button", { name: "Approve and always allow" }));

    expect(sentDecision()).toEqual({ decision: "approve", remember: { commandPrefix: "npm" } });
    expect(await screen.findByText(/Approved by you/)).toBeInTheDocument();
  });

  it("left unticked, Approve approves this one only", async () => {
    const { user } = await showCard();
    api.routes[DECIDE] = { status: 200, body: approval({ status: "approved", decidedBy: { id: "u1", name: "Zara" } }) };

    expect(screen.queryByRole("textbox", { name: "Commands starting with" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve" }));

    expect(sentDecision()).toEqual({ decision: "approve" });
  });

  it("for any other tool, it allows the whole action, with any details", async () => {
    const { user } = await showCard({
      tool: "gmail.add_label", title: "Label an email", riskClass: "write-external", args: { id: "m1", label: "Receipts" },
      alwaysAllow: { commandPrefix: null, stillAsksWhenTainted: false },
    });
    api.routes[DECIDE] = { status: 200, body: approval({ status: "approved", decidedBy: { id: "u1", name: "Zara" } }) };

    await user.click(screen.getByRole("checkbox", { name: "Always allow Scout to label an email" }));
    expect(screen.getByText("With any details, from now on, without asking.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve and always allow" }));

    expect(sentDecision()).toEqual({ decision: "approve", remember: {} });
  });

  const onAlisPc = {
    tool: "local.claude-code.Bash", riskClass: "destructive", summary: "npm test src/cart.test.ts", args: { command: "npm test src/cart.test.ts" },
    desktop: { id: "d1", name: "Ali's PC", agent: "claude-code", agentName: "Claude Code" },
  };

  it("on your own computer, a project's script is allowed there on any files, and can't be widened", async () => {
    const { user } = await showCard({ ...onAlisPc, alwaysAllow: { commandPrefix: "npm test", stillAsksWhenTainted: true, exact: false } });
    api.routes[DECIDE] = { status: 200, body: approval({ status: "approved", decidedBy: { id: "u1", name: "Zara" } }) };

    await user.click(screen.getByRole("checkbox", { name: "Always allow Scout to run npm test on Ali's PC" }));
    expect(screen.getByText(/On any files of the project.*Still asks once Scout has read outside content in that run \(an email, a web page\)/)).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve and always allow" }));

    expect(sentDecision()).toEqual({ decision: "approve", remember: { commandPrefix: "npm test" } });
  });

  it("on your own computer, any other command is allowed word for word, and a refusal is said next to it", async () => {
    const { user } = await showCard({ ...onAlisPc, args: { command: "pytest -q" }, alwaysAllow: { commandPrefix: "pytest -q", stillAsksWhenTainted: true, exact: true } });
    api.routes[DECIDE] = { status: 400, body: { detail: "This can't be always allowed on your computer. Approve each one." } };

    await user.click(screen.getByRole("checkbox", { name: "Always allow Scout to run exactly this command on Ali's PC" }));
    expect(screen.getByText(/Word for word the same/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve and always allow" }));

    expect(await screen.findByText(/This can't be always allowed on your computer/)).toBeInTheDocument();
  });

  it("in a bot's browser on your computer, the site is allowed, and it says what still asks", async () => {
    const { user } = await showCard({
      ...onAlisPc, tool: "local.claude-code.browser.use", riskClass: "write-external", title: "Type into \"Name\"", summary: "On shop.example.com",
      args: { site: "shop.example.com" }, alwaysAllow: { commandPrefix: null, stillAsksWhenTainted: false, exact: false, site: "shop.example.com" },
    });
    api.routes[DECIDE] = { status: 200, body: approval({ status: "approved", decidedBy: { id: "u1", name: "Zara" } }) };

    await user.click(screen.getByRole("checkbox", { name: "Always allow Scout to use shop.example.com on Ali's PC" }));
    expect(screen.getByText(/You're still asked before a page there sends anything that changes something\.$/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve and always allow" }));

    expect(sentDecision()).toEqual({ decision: "approve", remember: {} });
  });

  it("one address pages send to can be let through, and it says what still asks", async () => {
    const sends = "POST shop.example.com/api/cart (op: read)";
    const { user } = await showCard({
      ...onAlisPc, tool: "local.claude-code.browser.send", title: "Click the \"Show more\" button", args: {}, preview: [],
      sends: [{ method: "POST", address: "https://shop.example.com/api/cart", fields: [{ label: "op", value: "read", covered: null }], unread: "" }],
      alwaysAllow: { commandPrefix: null, stillAsksWhenTainted: false, exact: false, site: null, sends },
    });
    api.routes[DECIDE] = { status: 200, body: approval({ status: "approved", decidedBy: { id: "u1", name: "Zara" } }) };

    await user.click(screen.getByRole("checkbox", { name: `Always let ${sends} through on Ali's PC` }));
    expect(screen.getByText(/still asked when an amount, a recipient or words Scout wrote go along/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve and always allow" }));

    expect(sentDecision()).toEqual({ decision: "approve", remember: {} });
  });

  it("a form in its browser shows all that's filled in, whole", async () => {
    const message = `Dear Omar,\n\n${"We can't take the order. ".repeat(80)}\nAli`;
    await showCard({
      ...onAlisPc, tool: "local.claude-code.browser.use", title: "Fill in 3 fields", summary: "On mail.example.com", args: { site: "mail.example.com" },
      preview: [{ label: "Address", value: "https://mail.example.com/new" }], alwaysAllow: null,
      filled: [{ label: "To", value: "omar@example.com" }, { label: "Message", value: message }, { label: "Message", value: "A second one with the same name" }],
    });

    const filled = screen.getByRole("group", { name: "What it fills in" });
    expect(within(filled).getAllByRole("term").map((term) => term.textContent)).toEqual(["To", "Message", "Message"]);
    expect(within(filled).getAllByRole("definition").map((value) => value.textContent)).toEqual(["omar@example.com", message, "A second one with the same name"]);
    expect(screen.queryByRole("checkbox", { name: /Always allow/ })).not.toBeInTheDocument();
  });

  it("isn't offered when no rule may cover the action", async () => {
    await showCard({ args: { command: "npm test && rm -rf ~" }, alwaysAllow: null });
    expect(screen.queryByRole("checkbox", { name: /Always allow/ })).not.toBeInTheDocument();
  });

  it("a rule that can't be saved says why next to the words, and the card still waits", async () => {
    const { user } = await showCard();
    const detail = "This command doesn't start with “pnpm test”.";
    api.routes[DECIDE] = { status: 400, body: { detail } };

    await user.click(screen.getByRole("checkbox", { name: /Always allow/ }));
    const words = screen.getByRole("textbox", { name: "Commands starting with" });
    await user.clear(words);
    await user.type(words, "pnpm test");
    await user.click(screen.getByRole("button", { name: "Approve and always allow" }));

    expect(await screen.findByText(detail)).toBeInTheDocument();
    expect(words).toHaveAttribute("aria-invalid", "true");
    expect(getStoreSnapshot().approvals.find((a) => a.id === "a1")?.status).toBe("pending");
  });
});

describe("an approval from a tool on a member's computer (ADR 0033)", () => {
  it("says which computer and tool asks, and offers only Approve or Deny when no rule may cover it: never Edit", async () => {
    await showCard({
      tool: "local.bash", title: "Run a command", desktop: { id: "d1", name: "Ali's PC", agent: "claude-code", agentName: "Claude Code" },
      alwaysAllow: null,
    });
    expect(screen.getByText("On Ali's PC · Claude Code")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Deny" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Always allow/i)).not.toBeInTheDocument();
  });
});
