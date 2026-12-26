import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Toaster } from "@/components/ui/sonner";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { SlackSettings } from "./slack-settings";

const MINE = "/api/v1/orgs/o1/slack/me";
const account = { name: "zara.k", linkedAt: "2026-12-20T08:00:00Z", firstBotId: null, answersFirst: "b1", mayApprove: true };
const mine = { workspace: "Acme", working: true, approvals: true, openUrl: "https://slack.com/app_redirect", account: null, codeUntil: null };
const show = () => renderUI(<><SlackSettings /><Toaster /></>);

describe("Settings → You → Slack (API)", () => {
  const api = withFakeApi();
  beforeEach(async () => {
    await signInOnApi();
    api.routes[`GET ${MINE}`] = { status: 200, body: mine };
  });
  afterEach(() => vi.useRealTimers());

  it("says what Slack keeps before you connect, then shows the line to send, and notices when you did", async () => {
    const { user } = show();
    expect(await screen.findByText(/are also kept by Slack, under your company's rules/)).toHaveTextContent("People who manage Acme may be able to read them.");
    expect(screen.getByText("Chats you don't start in Slack stay in BotDesk.")).toBeInTheDocument();

    api.routes[`POST ${MINE}/code`] = { status: 200, body: { message: "connect ABCD-EFGH", expiresAt: new Date(Date.now() + 599_000).toISOString() } };
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    await user.click(screen.getByRole("button", { name: "Connect my Slack" }));
    expect(await screen.findByText("connect ABCD-EFGH")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Slack" })).toHaveAttribute("href", mine.openUrl);
    await user.click(screen.getByRole("button", { name: "Copy" }));
    await expect(navigator.clipboard.readText()).resolves.toBe("connect ABCD-EFGH");

    api.routes[`GET ${MINE}`] = { status: 200, body: { ...mine, account } };
    await act(async () => void vi.advanceTimersByTime(3_000));
    expect(await screen.findByText("Connected as zara.k in Acme")).toBeInTheDocument();
  });

  it("a code that has run out is replaced", async () => {
    const { user } = show();
    api.routes[`POST ${MINE}/code`] = { status: 200, body: { message: "connect OLD", expiresAt: new Date(Date.now() - 1_000).toISOString() } };
    await user.click(await screen.findByRole("button", { name: "Connect my Slack" }));
    expect(await screen.findByText(/This code has run out/)).toBeInTheDocument();
    api.routes[`POST ${MINE}/code`] = { status: 200, body: { message: "connect NEW", expiresAt: new Date(Date.now() + 599_000).toISOString() } };
    await user.click(screen.getByRole("button", { name: "Make a new code" }));
    expect(await screen.findByText("connect NEW")).toBeInTheDocument();
  });

  it("connected: who answers first, approving from there, and leaving", async () => {
    api.routes[`GET ${MINE}`] = { status: 200, body: { ...mine, account } };
    const { user } = show();
    const first = await screen.findByRole("combobox", { name: "Who answers first?" });
    expect(first).toHaveTextContent("BotDesk picks (Scout)");

    api.routes[`PATCH ${MINE}`] = { status: 200, body: { ...mine, account: { ...account, firstBotId: "b1" } } };
    await user.click(first);
    await user.click(await screen.findByRole("option", { name: "Scout" }));
    await waitFor(() => expect(first).toHaveTextContent(/^Scout$/));
    expect(api.sent.at(-1)).toEqual({ key: `PATCH ${MINE}`, body: { firstBotId: "b1" } });

    api.routes[`PATCH ${MINE}`] = { status: 200, body: { ...mine, account: { ...account, mayApprove: false } } };
    await user.click(screen.getByRole("switch", { name: "Let me approve small things from Slack" }));
    await waitFor(() => expect(screen.getByRole("switch", { name: "Let me approve small things from Slack" })).not.toBeChecked());
    expect(api.sent.at(-1)).toEqual({ key: `PATCH ${MINE}`, body: { mayApprove: false } });

    api.routes[`DELETE ${MINE}`] = { status: 204 };
    api.routes[`GET ${MINE}`] = { status: 200, body: mine };
    await user.click(screen.getByRole("button", { name: "Disconnect" }));
    expect(await screen.findByRole("button", { name: "Connect my Slack" })).toBeInTheDocument();
  });

  it("the organization's switch wins over yours", async () => {
    api.routes[`GET ${MINE}`] = { status: 200, body: { ...mine, approvals: false, account } };
    show();
    const mayApprove = await screen.findByRole("switch", { name: "Let me approve small things from Slack" });
    expect(mayApprove).not.toBeChecked();
    expect(mayApprove).toBeDisabled();
  });

  it("without the organization's app an owner is sent to set it up", async () => {
    api.routes[`GET ${MINE}`] = { status: 200, body: { ...mine, workspace: null, openUrl: null } };
    show();
    expect(await screen.findByRole("link", { name: "Set up Slack" })).toHaveAttribute("href", "/settings/team/slack");
  });

  it("on a server that sleeps it says why, and you can still disconnect", async () => {
    const unavailable = "Slack needs a server that's always on, and this one sleeps while there's nothing to do.";
    api.routes[`GET ${MINE}`] = { status: 200, body: { ...mine, working: false, unavailable } };
    const { unmount } = show();
    expect(await screen.findByText(unavailable)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Connect my Slack" })).not.toBeInTheDocument();
    unmount();

    api.routes[`GET ${MINE}`] = { status: 200, body: { ...mine, working: false, unavailable, account } };
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent(unavailable);
    expect(screen.getByRole("button", { name: "Disconnect" })).toBeInTheDocument();
  });

  it("says when it couldn't be loaded, and when Slack has stopped working", async () => {
    api.routes[`GET ${MINE}`] = { status: 500, body: { detail: "The database is away." } };
    const { unmount } = show();
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    unmount();
    api.routes[`GET ${MINE}`] = { status: 200, body: { ...mine, working: false, account } };
    show();
    expect(await screen.findByText(/Slack isn't working right now/)).toBeInTheDocument();
  });
});
