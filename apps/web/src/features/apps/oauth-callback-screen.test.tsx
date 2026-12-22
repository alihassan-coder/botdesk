import { act, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions } from "@/data/store";
import { rememberOAuthReturn } from "@/lib/connections";
import { renderUI } from "@/test/render";
import { apiScout, signInOnApi, withFakeApi } from "@/test/fake-api";
import { OAuthCallbackScreen, RETURN_AFTER_MS } from "./oauth-callback-screen";

const router = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));

beforeEach(() => router.replace.mockClear());

describe("The OAuth callback page", () => {
  it("says the account is connected, with a way back to Connect apps", () => {
    renderUI(<OAuthCallbackScreen result="connected" code={null} connector="gmail" />);
    expect(screen.getByText("Connected", { selector: "[data-slot=alert-title]" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Connect apps" })).toHaveAttribute("href", "/apps");
  });

  it("goes back to where Connect was pressed after a moment", () => {
    vi.useFakeTimers();
    rememberOAuthReturn("/chat/t1");
    renderUI(<OAuthCallbackScreen result="connected" code={null} connector="gmail" />);

    expect(screen.getByRole("link", { name: "Back to the chat" })).toHaveAttribute("href", "/chat/t1");
    act(() => vi.advanceTimersByTime(RETURN_AFTER_MS - 1));
    expect(router.replace).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(1));
    expect(router.replace).toHaveBeenCalledWith("/chat/t1");
  });

  it("never goes back to another site, whatever was remembered", () => {
    vi.useFakeTimers();
    rememberOAuthReturn("//evil.com/phish");
    renderUI(<OAuthCallbackScreen result="connected" code={null} connector="gmail" />);

    expect(screen.getByRole("link", { name: "Back to Connect apps" })).toHaveAttribute("href", "/apps");
    act(() => vi.advanceTimersByTime(RETURN_AFTER_MS));
    expect(router.replace).toHaveBeenCalledWith("/apps");
  });

  it("stays when connecting failed, so the reason can be read, with the way back", () => {
    vi.useFakeTimers();
    rememberOAuthReturn("/chat/t1");
    renderUI(<OAuthCallbackScreen result="error" code="denied" connector={null} />);

    expect(screen.getByRole("link", { name: "Back to the chat" })).toHaveAttribute("href", "/chat/t1");
    act(() => vi.advanceTimersByTime(RETURN_AFTER_MS * 2));
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("says why nothing was connected when the person cancelled", () => {
    renderUI(<OAuthCallbackScreen result="error" code="denied" connector={null} />);
    expect(screen.getByText("Not connected")).toBeInTheDocument();
    expect(screen.getByText("You cancelled signing in, so nothing was connected.")).toBeInTheDocument();
  });

  it("explains an expired or reused sign-in", () => {
    renderUI(<OAuthCallbackScreen result="error" code="expired" connector={null} />);
    expect(screen.getByText(/took too long or was already used/)).toBeInTheDocument();
  });

  it("shows the generic message for a code it doesn't know, never the code itself", () => {
    renderUI(<OAuthCallbackScreen result="error" code="provider_said_<b>no</b>" connector={null} />);
    expect(screen.getByText("Couldn't finish connecting the app. Try again.")).toBeInTheDocument();
    expect(screen.queryByText(/provider_said/)).not.toBeInTheDocument();
  });
});

describe("Which bots may use it, right after connecting", () => {
  const api = withFakeApi();
  const account = {
    id: "c2", connectorId: "gmail", ownerKind: "member", ownerUserId: "u1", ownerBotId: null, authType: "oauth2", accountLabel: "zara@example.com",
    scopes: [], status: "active", statusReason: null, createdAt: "2026-12-20T08:00:00Z", lastUsedAt: null, createdBy: "u1",
  };
  const gmail = { id: "gmail", name: "Gmail", description: "Your mail.", version: "1", authType: "oauth2", setup: "ready", accessLevels: [], defaultAccess: null, tools: [] };
  const plugin = (patch: object) => ({ pluginId: "gmail", name: "Gmail", description: "", authType: "oauth2", enabled: false, connectionId: null, connection: null, tools: [], ...patch });
  const inbox = { ...apiScout, id: "b2", name: "Inbox Zero", handle: "inbox-zero" };

  beforeEach(() => {
    api.routes["GET /api/v1/orgs/o1/bots"] = { status: 200, body: [apiScout, inbox] };
    api.routes["GET /api/v1/orgs/o1/connectors"] = { status: 200, body: [gmail] };
    api.routes["GET /api/v1/orgs/o1/connections"] = { status: 200, body: [{ ...account, id: "c1", createdAt: "2026-11-01T08:00:00Z", accountLabel: "old@example.com" }, account] };
    api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [plugin({})] } };
    api.routes["GET /api/v1/orgs/o1/bots/b2/tools"] = { status: 200, body: { plugins: [plugin({ enabled: true })] } }; // hired, waiting for an account
  });

  it("asks there, with the bot that was waiting for it ticked, and saves the new account", async () => {
    rememberOAuthReturn("/chat/t1");
    api.routes["PUT /api/v1/orgs/o1/bots/b2/tools"] = { status: 200, body: { plugins: [plugin({ enabled: true, connectionId: "c2" })] } };
    await signInOnApi();
    const { user } = renderUI(<OAuthCallbackScreen result="connected" code={null} connector="gmail" />);

    const ask = await screen.findByRole("region", { name: "Which bots may use Gmail?" });
    expect(screen.getByText("zara@example.com")).toBeInTheDocument();
    expect(within(ask).getByRole("checkbox", { name: /Inbox Zero/ })).toBeChecked();
    expect(within(ask).getByRole("checkbox", { name: /Scout/ })).not.toBeChecked();
    expect(router.replace).not.toHaveBeenCalled(); // it waits for the answer

    await user.click(within(ask).getByRole("button", { name: "Let 1 bot use it" }));
    await vi.waitFor(() => expect(router.replace).toHaveBeenCalledWith("/chat/t1"));
    expect(api.sent.filter((r) => r.key.startsWith("PUT "))).toEqual([
      { key: "PUT /api/v1/orgs/o1/bots/b2/tools", body: { plugins: [{ pluginId: "gmail", enabled: true, connectionId: "c2" }] } },
    ]);
  });

  it("stays and says why when a bot couldn't be given it", async () => {
    api.routes["PUT /api/v1/orgs/o1/bots/b2/tools"] = { status: 403, body: { detail: "Only its maker can change this bot." } };
    await signInOnApi();
    const { user } = renderUI(<OAuthCallbackScreen result="connected" code={null} connector="gmail" />);
    await user.click(await screen.findByRole("button", { name: "Let 1 bot use it" }));
    expect(await screen.findByText("Only its maker can change this bot.")).toHaveAttribute("role", "alert");
    expect(screen.getByRole("checkbox", { name: /Inbox Zero/ })).toBeChecked(); // ready to try again
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("Not now goes back and changes nothing", async () => {
    await signInOnApi();
    const { user } = renderUI(<OAuthCallbackScreen result="connected" code={null} connector="gmail" />);
    await user.click(await screen.findByRole("button", { name: "Not now" }));
    expect(router.replace).toHaveBeenCalled();
    expect(api.sent.some((r) => r.key.startsWith("PUT "))).toBe(false);
  });

  it("doesn't ask again when you only signed in again: a bot uses that account already", async () => {
    api.routes["GET /api/v1/orgs/o1/bots/b2/tools"] = { status: 200, body: { plugins: [plugin({ enabled: true, connectionId: "c2" })] } };
    await signInOnApi();
    renderUI(<OAuthCallbackScreen result="connected" code={null} connector="gmail" />);
    expect(await screen.findByText(/Taking you back to/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /Which bots/ })).not.toBeInTheDocument();
  });

  it("waits while the session is still being restored, instead of leaving before it could ask", () => {
    vi.useFakeTimers();
    act(() => void actions.signOut());
    renderUI(<OAuthCallbackScreen result="connected" code={null} connector="gmail" />);
    act(() => vi.advanceTimersByTime(RETURN_AFTER_MS * 3));
    expect(router.replace).not.toHaveBeenCalled();
    expect(screen.getByText("Looking up your bots…")).toBeInTheDocument();
  });
});

describe("The OAuth callback page after an MCP server's sign-in", () => {
  const api = withFakeApi();

  it("says it's signed in and leads to Review tools, since nothing is offered before that", async () => {
    api.routes["GET /api/v1/orgs/o1/mcp-servers"] = {
      status: 200,
      body: [{
        id: "m1", pluginId: "mcp-1a2b3c4d", name: "Tracker", url: "https://mcp.example.com/mcp", authKind: "oauth", authHeader: null,
        status: "active", statusReason: null, lastCheckedAt: null, createdAt: "2026-11-18T08:00:00Z", createdBy: "u1", toolsHash: "h", toolsChanged: 1,
        tools: [{ name: "mcp-1a2b3c4d.echo", serverName: "echo", title: null, description: "Echoes.", annotations: {}, inputSchema: { type: "object" },
          outputSchema: null, state: "pending", enabled: false, risk: "external-send", previous: null }],
      }],
    };
    await signInOnApi();
    renderUI(<OAuthCallbackScreen result="connected" code={null} connector="mcp-1a2b3c4d" />);

    expect(await screen.findByText("Signed in to Tracker")).toBeInTheDocument();
    expect(screen.getByText(/1 tool to review\. No bot gets this MCP server's tools until an owner or admin has reviewed them/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review tools" })).toHaveAttribute("href", "/apps/mcp/m1");
    expect(screen.getByRole("link", { name: "Back to Connect apps" })).toHaveAttribute("href", "/apps");
    expect(router.replace).not.toHaveBeenCalled(); // the review comes first: it doesn't leave by itself
  });
});
