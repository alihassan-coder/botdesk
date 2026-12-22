import { screen } from "@testing-library/react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { loadDraft } from "@/lib/drafts";
import { renderUI } from "@/test/render";
import { apiScout, apiTemplates, signInOnApi, withFakeApi } from "@/test/fake-api";
import { MarketplaceScreen } from "./marketplace-screen";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
beforeEach(() => push.mockClear());

describe("Marketplace in the demo", () => {
  it("shows a few bots, each with something to ask it", () => {
    renderUI(<MarketplaceScreen />);
    expect(screen.getAllByRole("button", { name: /^Hire / })).toHaveLength(4);
    expect(screen.getByRole("article", { name: "Chief" })).toHaveTextContent("tell me in a few lines what you could take off my hands");
  });

  it("says when a template's bot starts stricter than the organization's default", () => {
    renderUI(<MarketplaceScreen />);
    expect(screen.getAllByText("Starts at Read only")).toHaveLength(1); // Researcher
  });

  it("opens the hired bot's chat with a first message ready to send", async () => {
    const { user } = renderUI(<MarketplaceScreen />);
    await user.click(screen.getByRole("button", { name: "Hire Researcher" }));
    await vi.waitFor(() => expect(push).toHaveBeenCalled());
    const threadId = String(push.mock.calls[0][0]).split("/").at(-1)!;
    expect(loadDraft(threadId)).toMatch(/^Find the three best invoicing apps/);
  });
});

describe("Marketplace on the API", () => {
  const api = withFakeApi();
  const gmail = { id: "gmail", name: "Gmail", description: "Email", version: "1", authType: "oauth2", setup: "ready", accessLevels: [], defaultAccess: null, tools: [] };
  const account = {
    id: "c1", connectorId: "gmail", ownerKind: "member", ownerUserId: "u1", ownerBotId: null, authType: "oauth2", accountLabel: "ali@acme.dev",
    scopes: [], status: "active", statusReason: null, createdAt: "2026-12-01T08:00:00Z", lastUsedAt: null,
  };
  const model = { id: "openai:gpt", provider: "openai", name: "GPT" };

  /** What this member has: models, the server's Gmail, and their connected accounts. */
  function around({ models = [model], accounts = [] as unknown[], connectors = [gmail] }: { models?: unknown[]; accounts?: unknown[]; connectors?: unknown[] }) {
    api.routes["GET /api/v1/orgs/o1/models"] = { status: 200, body: { models, errors: [] } };
    api.routes["GET /api/v1/orgs/o1/connectors"] = { status: 200, body: connectors };
    api.routes["GET /api/v1/orgs/o1/connections"] = { status: 200, body: accounts };
  }
  const card = (name: string) => screen.getByRole("article", { name });

  it("lists the API's templates, and says which can start now and what the others need", async () => {
    around({});
    await signInOnApi();
    renderUI(<MarketplaceScreen />);
    await vi.waitFor(() => expect(card("Chief")).toHaveTextContent("Ready to go"));
    expect(card("Inbox Zero")).toHaveTextContent("Needs: Gmail.");
    expect(screen.queryByRole("article", { name: "Researcher" })).not.toBeInTheDocument();
  });

  it("connects a bot's app right there", async () => {
    around({});
    await signInOnApi();
    const { user } = renderUI(<MarketplaceScreen />);
    await user.click(await screen.findByRole("button", { name: "Connect Gmail" }));
    expect(screen.getByRole("dialog", { name: "Connect Gmail" })).toBeInTheDocument();
  });

  it("says so when this server can't connect the app", async () => {
    around({ connectors: [{ ...gmail, setup: "not-configured" }] });
    await signInOnApi();
    renderUI(<MarketplaceScreen />);
    await vi.waitFor(() => expect(card("Inbox Zero")).toHaveTextContent("Gmail, which isn't set up on this server yet"));
  });

  it("says so when there's no AI model yet", async () => {
    around({ models: [] });
    await signInOnApi();
    renderUI(<MarketplaceScreen />);
    await vi.waitFor(() => expect(card("Chief")).toHaveTextContent("Needs: an AI model."));
    expect(screen.getAllByRole("link", { name: "Add a key" })[0]).toHaveAttribute("href", "/settings/models");
  });

  it("gives a hired bot the account you already connected, so it can start at once", async () => {
    around({ accounts: [account] });
    api.routes["POST /api/v1/orgs/o1/templates/inbox-zero/hire"] = { status: 201, body: { ...apiScout, id: "b9", name: "Inbox Zero" } };
    api.routes["POST /api/v1/orgs/o1/threads/dm"] = { status: 200, body: { id: "t9", kind: "dm", title: "Inbox Zero", botId: "b9", participants: [], lastMessageAt: "2026-11-18T08:00:00Z", lastMessagePreview: "" } };
    api.routes["PUT /api/v1/orgs/o1/bots/b9/tools"] = { status: 200, body: { plugins: [] } };
    await signInOnApi();
    const { user } = renderUI(<MarketplaceScreen />);
    await vi.waitFor(() => expect(card("Inbox Zero")).toHaveTextContent("Ready to go"));
    await user.click(screen.getByRole("button", { name: "Hire Inbox Zero" }));
    await vi.waitFor(() => expect(push).toHaveBeenCalledWith("/chat/t9"));
    expect(api.sent.find((r) => r.key === "PUT /api/v1/orgs/o1/bots/b9/tools")?.body).toEqual({ plugins: [{ pluginId: "gmail", enabled: true, connectionId: "c1" }] });
    expect(loadDraft("t9")).toBe("Go through my email.");
    expect(toast.success).toHaveBeenLastCalledWith("Inbox Zero joined your team. Uses ali@acme.dev. Send the first message, or write your own.");
  });

  it("says why when the bot couldn't be given the account", async () => {
    around({ accounts: [account] });
    api.routes["POST /api/v1/orgs/o1/templates/inbox-zero/hire"] = { status: 201, body: { ...apiScout, id: "b9", name: "Inbox Zero" } };
    api.routes["POST /api/v1/orgs/o1/threads/dm"] = { status: 200, body: { id: "t9", kind: "dm", title: "Inbox Zero", botId: "b9", participants: [], lastMessageAt: "2026-11-18T08:00:00Z", lastMessagePreview: "" } };
    api.routes["PUT /api/v1/orgs/o1/bots/b9/tools"] = { status: 403, body: { detail: "This account can't be given." } };
    await signInOnApi();
    const { user } = renderUI(<MarketplaceScreen />);
    await vi.waitFor(() => expect(card("Inbox Zero")).toHaveTextContent("Ready to go"));
    await user.click(screen.getByRole("button", { name: "Hire Inbox Zero" }));
    await vi.waitFor(() => expect(push).toHaveBeenCalledWith("/chat/t9")); // it's on the team either way
    expect(toast.warning).toHaveBeenCalledWith("Inbox Zero joined your team, but not everything is set up", { description: "This account can't be given." });
  });

  it("hires once however often you click, then opens the bot's chat", async () => {
    let answer = () => {};
    const slow = new Promise<void>((resolve) => (answer = resolve));
    const fetchFake = vi.mocked(fetch);
    const real = fetchFake.getMockImplementation()!;
    fetchFake.mockImplementation(async (url, init) => {
      if (String(url).endsWith("/templates/chief/hire")) await slow;
      return real(url, init);
    });
    api.routes["POST /api/v1/orgs/o1/templates/chief/hire"] = { status: 201, body: { ...apiScout, id: "b9", name: "Chief" } };
    api.routes["POST /api/v1/orgs/o1/threads/dm"] = { status: 200, body: { id: "t9", kind: "dm", title: "Chief", botId: "b9", participants: [], lastMessageAt: "2026-11-18T08:00:00Z", lastMessagePreview: "" } };
    await signInOnApi();
    const { user } = renderUI(<MarketplaceScreen />);
    await user.click(screen.getByRole("button", { name: "Hire Chief" }));
    expect(screen.getByRole("button", { name: "Hire Chief" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Hire Inbox Zero" })).toBeDisabled();
    answer();
    await vi.waitFor(() => expect(push).toHaveBeenCalledWith("/chat/t9"));
    expect(api.sent.filter((r) => r.key === "POST /api/v1/orgs/o1/templates/chief/hire")).toHaveLength(1);
  });

  it("says when the marketplace didn't load, with Try again", async () => {
    api.routes["GET /api/v1/templates"] = { status: 503, body: { detail: "Down" } };
    await signInOnApi();
    const { user } = renderUI(<MarketplaceScreen />);
    expect(screen.getByRole("alert")).toHaveTextContent("The marketplace didn't load.");
    api.routes["GET /api/v1/templates"] = { status: 200, body: apiTemplates };
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: "Hire Chief" })).toBeInTheDocument();
  });
});
