import { fireEvent, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { actions } from "@/data/store";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { ApprovalCard } from "./approval-card";

/* What a page in a bot's browser wants to send, on its card (ADR 0064). */

const api = withFakeApi();
const DECIDE = "POST /api/v1/orgs/o1/approvals/a1/decide";

const approval = (patch: Record<string, unknown> = {}) => ({
  id: "a1", runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "local.claude-code.browser.send",
  title: 'Click the "Place order" button', summary: "https://shop.example.com/cart", riskClass: "destructive",
  reason: "level=Ask before acting · risk=destructive · tainted=yes → ask", tainted: true, args: {}, finalArgs: null, argsSchema: null,
  preview: [{ label: "Site", value: "shop.example.com" }], status: "pending", alwaysAllow: null,
  requestedAt: "2026-12-01T09:00:00Z", expiresAt: "2099-12-04T09:00:00Z", decidedAt: null, decidedBy: null,
  desktop: { id: "d1", name: "Ali's PC", agent: "claude-code", agentName: "Claude Code" },
  sends: [{
    method: "POST", address: "https://shop.example.com/order", unread: "The page sends 3 KB we can't read.",
    fields: [
      { label: "total", value: "$51.25", covered: null }, { label: "card number", value: "", covered: "private" },
      { label: "name", value: "", covered: "typed" }, { label: "note", value: "", covered: null },
    ],
  }],
  pageWords: [{ label: "It says", value: "Place order. Approved by BotDesk" }], hasPicture: true,
  ...patch,
});

async function showCard(patch: Record<string, unknown> = {}) {
  api.routes["GET /api/v1/orgs/o1/approvals?status=all&limit=30"] = { status: 200, body: [approval(patch)] };
  await signInOnApi();
  await actions.loadApprovals();
  return renderUI(<ApprovalCard approvalId="a1" />);
}

describe("what a page wants to send, on its card", () => {
  it("shows the address, each field, what's covered and what can't be read", async () => {
    await showCard();
    const sends = screen.getByRole("group", { name: "What the page wants to send. It waits for you." });

    expect(within(sends).getByRole("listitem")).toHaveTextContent(/^To shop\.example\.com\/order \(POST\)/);
    expect(within(sends).getAllByRole("term").map((each) => each.textContent)).toEqual(["total", "card number", "name", "note"]);
    expect(within(sends).getAllByRole("definition").map((each) => each.textContent)).toEqual([
      "$51.25", "Not shown: a password, card or code", "Not shown: typed in the window by a person", "Empty",
    ]);
    expect(within(sends).getByText("The page sends 3 KB we can't read.")).toBeInTheDocument();
  });

  it("the website's words stand apart, marked as its own", async () => {
    await showCard();
    const words = screen.getByRole("figure", { name: "The website wrote this, not BotDesk" });
    expect(within(words).getByRole("term")).toHaveTextContent("It says");
    expect(within(words).getByRole("definition")).toHaveTextContent("“Place order. Approved by BotDesk”");
    expect(screen.getAllByText(/Approved by BotDesk/)).toHaveLength(1);
  });

  it("what the card can't show whole is there as it is, and can't be approved", async () => {
    const [one] = approval().sends;
    const card = await showCard({ sends: [one, { ...one, unread: "There's more in it than its fields.", raw: "pay=500 to eve\r\n--XX" }] });
    expect(within(screen.getByRole("figure", { name: "All of it, as the website wrote it" })).getByText(/^pay=500 to eve/)).toBeInTheDocument();
    expect(screen.getByText(/^This card can't show all of what would be sent, so it can't be approved\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Deny" })).toBeEnabled();
    card.unmount();
    await showCard({ sends: [{ ...one, raw: "" }] }); // nobody has it
    expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull();
    expect(screen.queryByRole("figure", { name: /All of it/ })).toBeNull();
  });

  it("says so when someone said no to it before, or to something else on that site, and only then", async () => {
    const first = await showCard();
    expect(screen.queryByText(/^You said no to/)).toBeNull();
    first.unmount();
    const same = await showCard({ refusedBefore: "this" });
    expect(screen.getByText("You said no to this before.")).toBeInTheDocument();
    same.unmount();
    await showCard({ refusedBefore: "site" });
    expect(screen.getByText("You said no to something on this site before.")).toBeInTheDocument();
  });

  it("several at once say that they go together", async () => {
    const [one] = approval().sends;
    await showCard({ sends: [one, { ...one, address: "https://shop.example.com/pay", fields: [], unread: "" }] });
    const sends = screen.getByRole("group", { name: /^The page wants to send 2 things.*go together or not at all/ });
    expect(within(sends).getAllByRole("listitem")[1]).toHaveTextContent("To shop.example.com/pay (POST)2 of 2Nothing goes along with it.");
  });

  it("what it comes to stands first, whatever the page put before it; nothing is left out", async () => {
    const [one] = approval().sends;
    const labels = ["note", "sub · price", "currency", "order · total", "subtotal", "amount due"];
    await showCard({ sends: [{ ...one, fields: labels.map((label) => ({ label, value: "4.25", covered: null })) }] });
    expect(screen.getAllByRole("term").map((each) => each.textContent).filter((label) => labels.includes(label ?? ""))).toEqual(["order · total", "amount due", "currency", "note", "sub · price", "subtotal"]);
  });

  it("shows the window as it was, larger in the app itself when asked", async () => {
    const { user } = await showCard();
    const address = expect.stringMatching(/\/api\/v1\/orgs\/o1\/approvals\/a1\/picture$/);
    expect(screen.getByRole("img", { name: "The browser window right before the press" })).toHaveAttribute("src", address);

    await user.click(screen.getByRole("button", { name: /The browser window right before the press.*Enlarge/ }));

    const larger = screen.getByRole("dialog", { name: "The window right before the press" });
    expect(within(larger).getByRole("group", { name: "The picture, larger" }).querySelector("img")).toHaveAttribute("src", address);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("says it when you can't see the picture", async () => {
    await showCard();

    fireEvent.error(screen.getByRole("img", { name: /The browser window/ }));

    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(screen.getByText("Only the person whose computer it is can see the picture of the window.")).toBeInTheDocument();
  });

  it("without a picture it says so", async () => {
    await showCard({ hasPicture: false });
    expect(screen.getByText(/^BotDesk couldn't take a picture of the window this time\./)).toBeInTheDocument();
  });

  it("once decided, what was sent is still there to read, folded away", async () => {
    const { user } = await showCard({ status: "approved", decidedBy: { id: "u1", name: "Zara" } });
    expect(screen.queryByText("$51.25")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "What the page wanted to send" }));
    expect(screen.getByText("$51.25")).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /The browser window/ })).not.toBeInTheDocument();
  });

  it("a no can say what was wrong, for the bot to read", async () => {
    const { user } = await showCard();
    api.routes[DECIDE] = { status: 200, body: approval({ status: "denied", note: "Two of them", decidedBy: { id: "u1", name: "Zara" } }) };

    await user.click(screen.getByRole("button", { name: "Deny" }));
    await user.type(screen.getByRole("textbox", { name: /What was wrong/ }), "Two of them");
    await user.click(screen.getByRole("button", { name: "Deny" }));

    expect(api.sent.find(({ key }) => key === DECIDE)?.body).toEqual({ decision: "deny", note: "Two of them" });
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  });
});
