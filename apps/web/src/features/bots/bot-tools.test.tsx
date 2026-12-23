import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { getStoreSnapshot } from "@/data/store";
import { renderUI } from "@/test/render";
import { apiMe, apiOrg, signInOnApi, withFakeApi } from "@/test/fake-api";
import { BotTools } from "./bot-tools";

describe("A bot's Tools tab in the demo", () => {
  it("shows the demo's plugins, and a switch turns one on", async () => {
    const bot = getStoreSnapshot().bots[0];
    const { user } = renderUI(<BotTools bot={bot} />);

    const demo = await screen.findByRole("switch", { name: "Use Demo" });
    expect(demo).toBeChecked();
    const gmail = screen.getByRole("switch", { name: "Use Gmail" });
    expect(gmail).not.toBeChecked();
    await user.click(gmail);
    expect(gmail).toBeChecked();
    await user.click(screen.getByRole("combobox", { name: "Account" }));
    expect(screen.getByRole("option", { name: "ali@acme.dev (yours)" })).toBeInTheDocument();
  });
});

describe("A bot's Tools tab on the API", () => {
  const api = withFakeApi();
  const plugin = (patch: object) => ({
    pluginId: "demo", name: "Demo", description: "Tools to try approvals with.", authType: null, enabled: true, connectionId: null,
    tools: [{ name: "demo.send_email", title: "Send email", description: "Sends an email.", risk: "external-send" }],
    ...patch,
  });
  const gmail = plugin({ pluginId: "gmail", name: "Gmail", description: "Your mail.", authType: "oauth2", enabled: false, tools: [] });
  const account = (patch: object) => ({
    id: "c1", connectorId: "gmail", ownerKind: "member", ownerUserId: "u1", ownerBotId: null, authType: "oauth2", accountLabel: "zara@example.com",
    scopes: [], status: "active", statusReason: null, createdAt: "2026-11-15T08:00:00Z", lastUsedAt: null, createdBy: "u1", ...patch,
  });

  async function open() {
    await signInOnApi();
    const bot = getStoreSnapshot().bots.find((b) => b.id === "b1")!;
    return renderUI(<BotTools bot={bot} />);
  }

  it("lists the bot's plugins and the accounts it may use, never another member's", async () => {
    api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [plugin({}), gmail] } };
    api.routes["GET /api/v1/orgs/o1/connections"] = {
      status: 200,
      body: [account({}), account({ id: "c2", ownerUserId: "u2", accountLabel: "sara@example.com" }), account({ id: "c3", ownerKind: "org", ownerUserId: null, accountLabel: "team@example.com" })],
    };
    const { user } = await open();

    expect(await screen.findByRole("switch", { name: "Use Demo" })).toBeChecked();
    const card = screen.getByRole("article", { name: "Gmail" });
    await user.click(within(card).getByRole("combobox", { name: "Account" }));
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual([
      "No account", "zara@example.com (yours)", "team@example.com (organization)",
    ]);
  });

  describe("for a member, when the organization has an account", () => {
    const orgs = account({ id: "c3", ownerKind: "org", ownerUserId: null, accountLabel: "team@example.com" });
    async function openAsMember(connectionId: string | null) {
      api.routes["POST /api/v1/auth/sign-in"] = { status: 200, body: { ...apiMe, organizations: [{ ...apiOrg, role: "member" }] } };
      api.routes["GET /api/v1/orgs/o1/members"] = { status: 200, body: [{ ...apiMe.user, role: "member" }] };
      api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [{ ...gmail, connectionId }] } };
      api.routes["GET /api/v1/orgs/o1/connections"] = { status: 200, body: [orgs] };
      const { user } = await open();
      return { user, card: within(await screen.findByRole("article", { name: "Gmail" })) };
    }

    it("doesn't offer it, says who can give it, and offers their own instead", async () => {
      const { user, card } = await openAsMember(null);
      expect(card.getByText("Only an owner or admin can let Scout use the organization's account (team@example.com).")).toBeInTheDocument();
      expect(card.getByRole("link", { name: "Connect yours" })).toHaveAttribute("href", "/apps");
      await user.click(card.getByRole("combobox", { name: "Account" }));
      expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(["No account"]);
    });

    it("names it when the bot uses it, and says who can change that", async () => {
      const { card } = await openAsMember("c3");
      expect(card.getByRole("combobox", { name: "Account" })).toHaveTextContent("team@example.com (organization)");
      expect(card.getByRole("combobox", { name: "Account" })).toBeDisabled();
      expect(card.getByText("This is the organization's account, so only an owner or admin can change it.")).toBeInTheDocument();
      expect(card.queryByRole("link")).not.toBeInTheDocument();
    });
  });

  it("turning a plugin on, or picking its account, saves only that plugin", async () => {
    api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [plugin({}), gmail] } };
    api.routes["GET /api/v1/orgs/o1/connections"] = { status: 200, body: [account({})] };
    api.routes["PUT /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [plugin({}), { ...gmail, enabled: true }] } };
    const { user } = await open();

    await user.click(await screen.findByRole("switch", { name: "Use Gmail" }));
    await vi.waitFor(() => expect(screen.getByRole("switch", { name: "Use Gmail" })).toBeChecked());
    expect(api.sent.at(-1)).toEqual({
      key: "PUT /api/v1/orgs/o1/bots/b1/tools",
      body: { plugins: [{ pluginId: "gmail", enabled: true, connectionId: null }] },
    });

    api.routes["PUT /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [plugin({}), { ...gmail, enabled: true, connectionId: "c1" }] } };
    await user.click(screen.getByRole("combobox", { name: "Account" }));
    await user.click(screen.getByRole("option", { name: "zara@example.com (yours)" }));
    await vi.waitFor(() => expect(api.sent.at(-1)?.body).toEqual({ plugins: [{ pluginId: "gmail", enabled: true, connectionId: "c1" }] }));
    expect(screen.getByRole("combobox", { name: "Account" })).toHaveTextContent("zara@example.com (yours)");
  });

  it("'React to new email' shows under a connected Gmail and switching it saves only the trigger", async () => {
    const trigger = { name: "new_email", title: "React to new email", description: "When a new email arrives…", enabled: false, subscriberId: null, problem: null };
    const connected = { ...gmail, enabled: true, connectionId: "c1", triggers: [trigger] };
    api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [plugin({}), connected] } };
    api.routes["GET /api/v1/orgs/o1/connections"] = { status: 200, body: [account({})] };
    api.routes["PUT /api/v1/orgs/o1/bots/b1/tools/gmail/triggers/new_email"] = {
      status: 200,
      body: { plugins: [plugin({}), { ...connected, triggers: [{ ...trigger, enabled: true, subscriberId: "u1" }] }] },
    };
    const { user } = await open();

    const toggle = await screen.findByRole("switch", { name: "React to new email" });
    expect(toggle).not.toBeChecked();
    await user.click(toggle);
    await vi.waitFor(() => expect(screen.getByRole("switch", { name: "React to new email" })).toBeChecked());
    expect(api.sent.at(-1)).toEqual({ key: "PUT /api/v1/orgs/o1/bots/b1/tools/gmail/triggers/new_email", body: { enabled: true } });
    expect(screen.getByText(/comes to your chat with/)).toBeInTheDocument();
  });

  it("hides the trigger until Gmail has an account, and shows why a trigger is paused", async () => {
    const trigger = { name: "new_email", title: "React to new email", description: "", enabled: true, subscriberId: "u2", problem: "Paused: zara@example.com needs reconnecting first (Connect apps)." };
    api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = {
      status: 200,
      body: { plugins: [{ ...gmail, triggers: [trigger] }, { ...gmail, pluginId: "gmail2", name: "Mail two", enabled: true, connectionId: "c1", triggers: [trigger] }] },
    };
    api.routes["GET /api/v1/orgs/o1/connections"] = { status: 200, body: [account({})] };
    await open();

    expect(within(await screen.findByRole("article", { name: "Gmail" })).queryByRole("switch", { name: "React to new email" })).toBeNull();
    const two = screen.getByRole("article", { name: "Mail two" });
    expect(within(two).getByRole("switch", { name: "React to new email" })).toBeChecked();
    expect(within(two).getByText(/needs reconnecting/)).toBeInTheDocument();
    expect(within(two).getByText(/Switched on by another member/)).toBeInTheDocument();
  });

  it("a bot with more tools than fit in a message says which ones it looks up when needed", async () => {
    const tools = (prefix: string, count: number) =>
      Array.from({ length: count }, (_, i) => ({ name: `${prefix}.t${i}`, title: "T", description: "", risk: "read" }));
    api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = {
      status: 200,
      body: {
        plugins: [
          plugin({ pluginId: "files", name: "Files", tools: tools("files", 4), promptTokens: 900 }),
          plugin({ pluginId: "notion", name: "Notion", tools: tools("notion", 90), promptTokens: 52_000, onDemand: true }),
          plugin({ pluginId: "github", name: "GitHub", tools: tools("github", 46), promptTokens: 31_000, onDemand: true }),
          gmail,
        ],
      },
    };
    await open();

    const note = await screen.findByRole("alert");
    expect(note).toHaveTextContent("Scout has 140 tools, so it looks most of them up when it needs them");
    expect(note).toHaveTextContent("The rest of Notion and GitHub come when Scout looks them up");
    expect(note).not.toHaveTextContent("fail");
    const notion = screen.getByRole("article", { name: "Notion" });
    expect(within(notion).getByText("Looked up when needed, so most of its tools don't go with every message.")).toBeInTheDocument();
    const files = screen.getByRole("article", { name: "Files" });
    expect(within(files).getByText("Adds about 900 tokens to every message.")).toBeInTheDocument();
  });

  it("shows the API's refusal", async () => {
    api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [gmail] } };
    api.routes["GET /api/v1/orgs/o1/connections"] = { status: 200, body: [account({})] };
    api.routes["PUT /api/v1/orgs/o1/bots/b1/tools"] = { status: 403, body: { detail: "Only that member can turn on their own account for a bot." } };
    const { user } = await open();

    await user.click(await screen.findByRole("combobox", { name: "Account" }));
    await user.click(screen.getByRole("option", { name: "zara@example.com (yours)" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Only that member can turn on their own account for a bot.");
  });

  it("says so, with Try again, when the tools can't be loaded", async () => {
    api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = { status: 500, body: { detail: "Oops" } };
    await open();
    expect(await screen.findByText("Couldn't load Scout's tools.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
  it("an MCP server says how many tools wait for a review, and a member can't switch one with the organization's sign-in", async () => {
    api.routes["POST /api/v1/auth/sign-in"] = { status: 200, body: { ...apiMe, organizations: [{ ...apiOrg, role: "member" }] } };
    api.routes["GET /api/v1/orgs/o1/members"] = { status: 200, body: [{ ...apiMe.user, role: "member" }] };
    const tracker = plugin({
      pluginId: "mcp-1a2b3c4d", name: "Tracker", description: "Tools from the MCP server at https://mcp.example.com/mcp.", enabled: false, tools: [],
      mcp: { toolsWaiting: 2, problem: "Needs signing in again: an owner or admin can reconnect it on Connect apps.", orgAccount: true },
    });
    api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [plugin({}), tracker] } };
    api.routes["GET /api/v1/orgs/o1/connections"] = { status: 200, body: [] };
    await open();

    const card = await screen.findByRole("article", { name: "Tracker" });
    expect(within(card).getByText("2 tools to review")).toBeInTheDocument();
    expect(within(card).getByText(/until an owner or admin reviews them/)).toBeInTheDocument();
    expect(within(card).getByRole("status")).toHaveTextContent("Needs signing in again");
    expect(within(card).getByRole("switch", { name: "Use Tracker" })).toBeDisabled();
    expect(within(card).getByText(/only owners and admins switch it on or off/)).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Use Demo" })).toBeEnabled(); // other plugins as before
  });
});
