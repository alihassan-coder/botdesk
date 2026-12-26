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

    expect(within(sends).getByText("shop.example.com/order")).toHaveTextContent("shop.example.com/order (POST)");
    expect(within(sends).getAllByRole("term").map((each) => each.textContent)).toEqual(["total", "card number", "name", "note"]);
    expect(within(sends).getAllByRole("definition").map((each) => each.textContent)).toEqual([
      "$51.25", "Not shown: a password, card or code", "Not shown: typed in the window by a person", "Empty",
    ]);
    expect(within(sends).getByText("The page sends 3 KB we can't read.")).toBeInTheDocument();
  });

  it("the website's words stand apart, marked as its own", async () => {
    await showCard();
    const words = screen.getByRole("figure", { name: "The website wrote this, not BotDesk" });
    expect(words).toHaveTextContent("It says: “Place order. Approved by BotDesk”");
    expect(screen.getAllByText(/Approved by BotDesk/)).toHaveLength(1);
  });

  it("several at once say that they go together", async () => {
    const [one] = approval().sends;
    await showCard({ sends: [one, { ...one, address: "https://shop.example.com/pay", fields: [], unread: "" }] });
    const sends = screen.getByRole("group", { name: /^The 2 things the page wants to send.*go together or not at all/ });
    expect(within(sends).getAllByRole("listitem")[1]).toHaveTextContent("shop.example.com/pay (POST)Nothing goes along with it.");
  });

  it("shows the window as it was, and says it when you can't see it or there's none", async () => {
    await showCard();
    const picture = screen.getByRole("img", { name: /The browser window when it was pressed/ });
    expect(picture).toHaveAttribute("src", expect.stringMatching(/\/api\/v1\/orgs\/o1\/approvals\/a1\/picture$/));

    fireEvent.error(picture);

    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(screen.getByText("Only the person whose computer it is can see the picture of the window.")).toBeInTheDocument();
  });

  it("without a picture it says so", async () => {
    await showCard({ hasPicture: false });
    expect(screen.getByText("There's no picture of the window this time.")).toBeInTheDocument();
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
