import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot } from "@/data/store";
import { readOAuthReturn } from "@/lib/connections";
import { browser } from "@/lib/navigate";
import { renderUI } from "@/test/render";
import { claudeCode, codex, unlinkedComputer, useFakeDesktopApp } from "@/test/desktop-app";
import { apiOrg, apiScout, signInOnApi, withFakeApi } from "@/test/fake-api";
import { BotStep } from "./bot-step";
import { GmailStep } from "./gmail-step";
import { KeyStep } from "./key-step";
import { OrgStep } from "./org-step";

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn(), push: vi.fn() }) }));

/* A brand-new organization on the API: Zara owns it, and it has no bots or chats yet. */
const notConnected = { connected: false, source: null, keyHint: null, status: null, lastVerifiedAt: null, baseUrl: null };
const openai = { id: "openai", kind: "openai", name: "OpenAI", hint: "GPT models.", keysPage: "platform.openai.com/api-keys", ...notConnected };
const connectedOpenai = { ...openai, connected: true, source: "org", keyHint: "abcd", status: "ok", lastVerifiedAt: "2026-11-17T10:00:00Z" };
/** Zara's computer, as `/desktops` sends it. */
const apiDesktop = {
  id: "dk1", name: "ALI-PC", platform: "win32", appVersion: "0.2.0", online: true, lastSeenAt: "2026-12-22T10:00:00Z", createdAt: "2026-12-22T09:00:00Z", agents: [],
};
const gmail = { id: "gmail", name: "Gmail", version: "0.1.0", description: "Your mail.", authType: "oauth2", setup: "ready", accessLevels: ["read", "full"], defaultAccess: "full", tools: [] };
const chief = { ...apiScout, id: "b2", name: "Chief", handle: "chief", role: "Chief of staff" };
const chiefDm = { id: "t2", kind: "dm", title: "Chief", botId: "b2", participants: [{ type: "user", id: "u1" }, { type: "bot", id: "b2" }], lastMessageAt: "2026-11-17T10:00:00Z", lastMessagePreview: "" };

const api = withFakeApi();
beforeEach(() => {
  Object.assign(api.routes, {
    "GET /api/v1/orgs/o1/bots": { status: 200, body: [] },
    "GET /api/v1/orgs/o1/threads": { status: 200, body: [] },
    "GET /api/v1/orgs/o1/providers": { status: 200, body: [openai] },
    "GET /api/v1/orgs/o1/models": { status: 200, body: { models: [], errors: [] } },
  });
});

describe("Step 1: name your organization", () => {
  it("is prefilled, saves a new name and moves on", async () => {
    api.routes["PATCH /api/v1/orgs/o1"] = { status: 200, body: { ...apiOrg, name: "Zara Labs" } };
    await signInOnApi();
    const onNext = vi.fn();
    const { user } = renderUI(<OrgStep onNext={onNext} />);

    const name = screen.getByLabelText("Organization name");
    expect(name).toHaveValue("Zara's team");
    await user.clear(name);
    await user.type(name, "Zara Labs");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    await vi.waitFor(() => expect(onNext).toHaveBeenCalled());
    expect(api.sent.find((r) => r.key === "PATCH /api/v1/orgs/o1")?.body).toEqual({ name: "Zara Labs" });
    expect(getStoreSnapshot().org.name).toBe("Zara Labs");
  });

  it("shows the API's reason and stays when saving fails", async () => {
    api.routes["PATCH /api/v1/orgs/o1"] = { status: 400, body: { detail: "That name is too long." } };
    await signInOnApi();
    const onNext = vi.fn();
    const { user } = renderUI(<OrgStep onNext={onNext} />);

    await user.type(screen.getByLabelText("Organization name"), "!");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    expect(await screen.findByText("That name is too long.")).toBeInTheDocument();
    expect(onNext).not.toHaveBeenCalled();
  });

  it("Skip moves on without saving", async () => {
    await signInOnApi();
    const onNext = vi.fn();
    const { user } = renderUI(<OrgStep onNext={onNext} />);
    await user.click(screen.getByRole("button", { name: "Skip" }));
    expect(onNext).toHaveBeenCalled();
    expect(api.sent.some((r) => r.key.startsWith("PATCH"))).toBe(false);
  });
});

/** The API's model list: `ready` is what a bot without a model of its own uses today. */
const modelList = (ready: { id: string; name: string; source: string } | null) => ({ status: 200, body: { models: [], errors: [], default: ready } });

describe("Step 2: connect an AI with an API key", () => {
  it("adds a key with the Models & keys dialog, says what bots answer with, then Continue unlocks", async () => {
    api.routes["PUT /api/v1/orgs/o1/providers/openai"] = { status: 200, body: connectedOpenai };
    await signInOnApi();
    const onNext = vi.fn();
    const { user } = renderUI(<KeyStep onNext={onNext} />);

    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: /Paste an API key/ }));
    expect(screen.getByText(/Google Gemini and Groq have a free tier/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add key for OpenAI" }));
    expect(screen.getByRole("link", { name: "platform.openai.com/api-keys" })).toHaveAttribute("href", "https://platform.openai.com/api-keys");
    await user.type(screen.getByLabelText("API key"), "test-openai-key-not-real-1234");
    // After saving, the store reads the catalogue again, which now has the key.
    api.routes["GET /api/v1/orgs/o1/providers"] = { status: 200, body: [connectedOpenai] };
    api.routes["GET /api/v1/orgs/o1/models"] = modelList({ id: "openai:gpt-6.2-sol", name: "GPT-6.2 Sol", source: "picked" });
    await user.click(screen.getByRole("button", { name: "Check and save" }));

    const providers = screen.getByRole("list", { name: "Providers" });
    expect(await within(providers).findByText("Connected")).toBeInTheDocument();
    expect(await screen.findByText("Ready. Your bots answer with GPT-6.2 Sol.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(onNext).toHaveBeenCalled();
  }, 15_000);

  it("shows why a key didn't work, in the dialog, and stays locked", async () => {
    const reason = "That key didn't work: OpenAI doesn't accept it. Copy the whole key again.";
    api.routes["PUT /api/v1/orgs/o1/providers/openai"] = { status: 400, body: { detail: reason } };
    await signInOnApi();
    const { user } = renderUI(<KeyStep onNext={vi.fn()} />);

    await user.click(screen.getByRole("radio", { name: /Paste an API key/ }));
    await user.click(screen.getByRole("button", { name: "Add key for OpenAI" }));
    await user.type(screen.getByLabelText("API key"), "test-wrong");
    await user.click(screen.getByRole("button", { name: "Check and save" }));
    expect(await screen.findByText(reason)).toBeInTheDocument();
  }, 15_000);

  it("can be skipped, and the next step says that bots can't answer yet", async () => {
    await signInOnApi();
    const onNext = vi.fn();
    const { user, unmount } = renderUI(<KeyStep onNext={onNext} />);
    await user.click(screen.getByRole("button", { name: "Skip for now" }));
    expect(onNext).toHaveBeenCalled();
    unmount();

    renderUI(<BotStep onNext={vi.fn()} onHired={vi.fn()} onLeave={vi.fn()} />);
    expect(await screen.findByText(/Your bot can't answer until you connect an AI/)).toBeInTheDocument();
  });
});

describe("When the models don't load", () => {
  it("offers Try again instead of saying that there's no model", async () => {
    api.routes["GET /api/v1/orgs/o1/models"] = { status: 503, body: { detail: "Down for a moment." } };
    await signInOnApi();
    const { user, unmount } = renderUI(<BotStep onNext={vi.fn()} onHired={vi.fn()} onLeave={vi.fn()} />);
    await waitFor(() => expect(getStoreSnapshot().modelProblems).toHaveLength(1));
    expect(screen.queryByText(/Your bot can't answer until you connect an AI/)).not.toBeInTheDocument();
    unmount();

    renderUI(<KeyStep onNext={vi.fn()} />);
    api.routes["GET /api/v1/orgs/o1/models?refresh=true"] = modelList({ id: "openai:gpt-6.2-sol", name: "GPT-6.2 Sol", source: "picked" });
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Ready. Your bots answer with GPT-6.2 Sol.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });
});

describe("Step 2: connect an AI with a plan you have", () => {
  const app = useFakeDesktopApp();
  const yourPlan = { id: "desktop:claude-code/default", name: "Claude Code", source: "your_plan" };

  it("in a browser, offers both ways equally and points to the desktop app", async () => {
    await signInOnApi();
    const { user } = renderUI(<KeyStep onNext={vi.fn()} />);
    const ways = screen.getByRole("radiogroup", { name: "Where the AI comes from" });
    expect(within(ways).getAllByRole("radio").map((way) => way.getAttribute("aria-checked"))).toEqual(["false", "false"]);

    await user.click(within(ways).getByRole("radio", { name: /Use a plan you already have/ }));
    expect(screen.getByRole("link", { name: "Get the desktop app" })).toHaveAttribute("href", "/downloads");
    expect(screen.getByRole("link", { name: "OpenCode" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
  });

  it("in the desktop app, links this computer in place, and Continue unlocks once the API knows its tool", async () => {
    app.install();
    api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops: [] } };
    api.routes["POST /api/v1/desktops"] = { status: 201, body: { desktop: apiDesktop, token: "bdd_test-not-real" } };
    await signInOnApi();
    const { user } = renderUI(<KeyStep onNext={vi.fn()} />);

    await user.click(await screen.findByRole("button", { name: "Use this computer" }));
    api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops: [apiDesktop] } };
    api.routes["GET /api/v1/orgs/o1/models"] = modelList(yourPlan);
    expect(await screen.findByText(/Ready\. Your bots answer you with Claude Code/, undefined, { timeout: 5_000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue" })).toBeEnabled();
    expect(screen.queryByLabelText("Your bots use")).not.toBeInTheDocument(); // one tool: nothing to pick
  }, 15_000);

  it("with more than one tool ready, picking one makes it the organization's default", async () => {
    const codexReady = { ...codex, status: "ready" as const, models: [{ id: "default", name: "Default" }] };
    app.install({ state: { ...unlinkedComputer, linked: true, desktopId: apiDesktop.id, connection: "online", agents: [claudeCode, codexReady] } });
    api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops: [apiDesktop] } };
    api.routes["GET /api/v1/orgs/o1/models"] = modelList(yourPlan);
    api.routes["PATCH /api/v1/orgs/o1"] = { status: 200, body: { ...apiOrg, defaultModelId: "desktop:codex/default" } };
    await signInOnApi();
    const { user } = renderUI(<KeyStep onNext={vi.fn()} />);

    const pick = await screen.findByRole("combobox", { name: "Your bots use" });
    expect(pick).toHaveTextContent("Claude Code");
    api.routes["GET /api/v1/orgs/o1/models"] = modelList({ id: "desktop:codex/default", name: "Codex", source: "organization" });
    await user.click(pick);
    await user.click(screen.getByRole("option", { name: "Codex" }));

    expect(await screen.findByText(/Your bots answer you with Codex/)).toBeInTheDocument();
    expect(api.sent.find((r) => r.key === "PATCH /api/v1/orgs/o1")?.body).toEqual({ defaultModelId: "desktop:codex/default" });
  }, 15_000);
});

describe("Step 3: hire your first bot", () => {
  it("recommends Chief plus one more, and hiring gives back the bot's DM", async () => {
    api.routes["POST /api/v1/orgs/o1/templates/chief/hire"] = { status: 201, body: chief };
    api.routes["POST /api/v1/orgs/o1/threads/dm"] = { status: 200, body: chiefDm };
    await signInOnApi();
    const onHired = vi.fn();
    const onNext = vi.fn();
    const { user } = renderUI(<BotStep onNext={onNext} onHired={onHired} onLeave={vi.fn()} />);

    expect(screen.getByText("Recommended")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Hire Inbox Zero" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Hire Chief" }));

    expect(await screen.findByText("Hired")).toBeInTheDocument();
    expect(onHired).toHaveBeenCalledWith("t2");
    expect(api.sent.some((r) => r.key === "POST /api/v1/orgs/o1/templates/chief/hire")).toBe(true);
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(onNext).toHaveBeenCalled();
  });

  it("says why hiring failed", async () => {
    api.routes["POST /api/v1/orgs/o1/templates/chief/hire"] = { status: 404, body: { detail: "That bot isn't in the marketplace any more." } };
    await signInOnApi();
    const onHired = vi.fn();
    const { user } = renderUI(<BotStep onNext={vi.fn()} onHired={onHired} onLeave={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: "Hire Chief" }));
    expect(await screen.findByText("That bot isn't in the marketplace any more.")).toBeInTheDocument();
    expect(onHired).not.toHaveBeenCalled();
  });

  it("says what isn't set up when the bot joined without it", async () => {
    await signInOnApi();
    vi.spyOn(actions, "createBotFromTemplate").mockResolvedValueOnce({ ok: true, threadId: "t2", problem: "That account is gone. Connect it again." });
    const onHired = vi.fn();
    const { user } = renderUI(<BotStep onNext={vi.fn()} onHired={onHired} onLeave={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: "Hire Chief" }));
    expect(await screen.findByText("Chief joined your team, but not everything is set up. That account is gone. Connect it again.")).toBeInTheDocument();
    expect(onHired).toHaveBeenCalledWith("t2");
  });

  it("can be skipped, or left to build a bot from scratch", async () => {
    await signInOnApi();
    const onNext = vi.fn();
    const onLeave = vi.fn();
    const { user } = renderUI(<BotStep onNext={onNext} onHired={vi.fn()} onLeave={onLeave} />);
    expect(screen.getByRole("link", { name: "Create one from scratch" })).toHaveAttribute("href", "/bots/new");
    await user.click(screen.getByRole("button", { name: "Skip" }));
    expect(onNext).toHaveBeenCalled();
  });
});

describe("Step 4: connect Gmail", () => {
  let leave: ReturnType<typeof vi.spyOn>;
  beforeEach(() => {
    leave = vi.spyOn(browser, "leaveFor").mockImplementation(() => {});
    api.routes["GET /api/v1/orgs/o1/connections"] = { status: 200, body: [] };
  });
  afterEach(() => {
    leave.mockRestore();
    window.history.pushState({}, "", "/");
  });

  it("signs in with Google through the Connect apps dialog, marking setup done first", async () => {
    window.history.pushState({}, "", "/welcome");
    api.routes["GET /api/v1/orgs/o1/connectors"] = { status: 200, body: [gmail] };
    api.routes["POST /api/v1/orgs/o1/connections/oauth/start"] = { status: 200, body: { authorizeUrl: "https://accounts.example/authorize" } };
    await signInOnApi();
    const onLeave = vi.fn();
    const { user } = renderUI(<GmailStep onFinish={vi.fn()} onLeave={onLeave} />);

    await user.click(await screen.findByRole("button", { name: "Connect Gmail" }));
    expect(onLeave).toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Continue to Gmail" }));
    await vi.waitFor(() => expect(leave).toHaveBeenCalledWith("https://accounts.example/authorize"));
    // Setup is marked done, so Google's sign-in comes back to the app, not to the setup's first step.
    expect(readOAuthReturn()).toBe("/home");
  });

  it("says when Gmail isn't set up on this server, links the guide, and can be skipped", async () => {
    api.routes["GET /api/v1/orgs/o1/connectors"] = { status: 200, body: [{ ...gmail, setup: "not-configured" }] };
    await signInOnApi();
    const onFinish = vi.fn();
    const { user } = renderUI(<GmailStep onFinish={onFinish} onLeave={vi.fn()} />);

    expect(await screen.findByText(/Not set up on this server/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "How to set it up" })).toHaveAttribute("href", expect.stringContaining("google-oauth.md"));
    expect(screen.queryByRole("button", { name: "Connect Gmail" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Skip for now" }));
    expect(onFinish).toHaveBeenCalled();
  });

  it("offers Try again when the apps don't load", async () => {
    api.routes["GET /api/v1/orgs/o1/connectors"] = { status: 500, body: { detail: "Boom" } };
    await signInOnApi();
    renderUI(<GmailStep onFinish={vi.fn()} onLeave={vi.fn()} />);
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
