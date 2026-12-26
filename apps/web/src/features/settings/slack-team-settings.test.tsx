import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { Toaster } from "@/components/ui/sonner";
import { apiMe, apiOrg, signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { SlackTeamSettings } from "./slack-team-settings";

const TEAM = "/api/v1/orgs/o1/slack";
const makeAppUrl = "https://api.slack.com/apps?new_app=1&manifest_json=%7B%7D";
const app = { workspace: "Acme", url: "https://acme.slack.com", state: "on", problem: null, shared: false, lastHeardAt: null, people: 1, approvals: true };
const keys = { botKey: "test-slack-bot-not-real-1234", appKey: "test-slack-app-not-real-1234" };
const show = () => renderUI(<><SlackTeamSettings /><Toaster /></>);

describe("Settings → Your team → Slack app (API)", () => {
  const api = withFakeApi();
  beforeEach(() => {
    api.routes[`GET ${TEAM}`] = { status: 200, body: { makeAppUrl, app: null } };
  });

  it("an owner makes the app and pastes both keys, which are checked before they're saved", async () => {
    await signInOnApi();
    const { user } = show();
    expect(await screen.findByRole("link", { name: "Make the app" })).toHaveAttribute("href", makeAppUrl);
    expect(screen.getAllByRole("heading", { level: 3 }).map((step) => step.textContent)).toEqual(["Make the app", "Paste the app key", "Install it and paste the bot key"]);

    await user.click(screen.getByRole("button", { name: "Check and save" }));
    expect(screen.getByText("Paste the app key.")).toBeInTheDocument();
    expect(api.sent.some(({ key }) => key === `PUT ${TEAM}`)).toBe(false);

    await user.type(screen.getByLabelText("App key, starts with xapp"), keys.appKey);
    await user.type(screen.getByLabelText("Bot key, starts with xoxb"), keys.botKey);
    api.routes[`PUT ${TEAM}`] = { status: 422, body: { detail: "These two keys are from different apps." } };
    await user.click(screen.getByRole("button", { name: "Check and save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("These two keys are from different apps.");
    expect(screen.getByLabelText("Bot key, starts with xoxb")).toHaveValue(keys.botKey); // nothing to paste again

    api.routes[`PUT ${TEAM}`] = { status: 200, body: { makeAppUrl, app } };
    await user.click(screen.getByRole("button", { name: "Check and save" }));
    expect(await screen.findByText("Connected to Acme")).toBeInTheDocument();
    expect(screen.getByText("1 person connected.")).toBeInTheDocument();
    expect(api.sent.at(-1)).toEqual({ key: `PUT ${TEAM}`, body: keys });
  });

  it("switches approving off for everyone, and removes Slack after asking", async () => {
    await signInOnApi();
    api.routes[`GET ${TEAM}`] = { status: 200, body: { makeAppUrl, app } };
    api.routes[`PATCH ${TEAM}`] = { status: 200, body: { makeAppUrl, app: { ...app, approvals: false } } };
    const { user } = show();
    await user.click(await screen.findByRole("switch", { name: "Members may approve small things from Slack" }));
    expect(await screen.findByRole("switch", { name: "Members may approve small things from Slack", checked: false })).toBeInTheDocument();

    api.routes[`DELETE ${TEAM}`] = { status: 204 };
    await user.click(screen.getByRole("button", { name: "Remove Slack" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove Slack" }));
    expect(await screen.findByRole("link", { name: "Make the app" })).toBeInTheDocument();
  });

  it("says what's wrong, and new keys can be pasted without making the app again", async () => {
    await signInOnApi();
    const problem = "The app was removed from Slack. Install it again and paste both keys.";
    api.routes[`GET ${TEAM}`] = { status: 200, body: { makeAppUrl, app: { ...app, state: "broken", problem, shared: true } } };
    const { user } = show();
    expect(await screen.findByText(problem)).toBeInTheDocument();
    expect(screen.getByText(/Another server is using the same keys, so both may answer/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Change keys" }));
    expect(screen.queryByRole("link", { name: "Make the app" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText("Not working in Acme")).toBeInTheDocument();
  });

  it("a server that can't have Slack says so before anyone makes an app", async () => {
    await signInOnApi();
    const unavailable = "Slack can't be used on this server yet: it sleeps while there's nothing to do.";
    api.routes[`GET ${TEAM}`] = { status: 200, body: { makeAppUrl, app: null, unavailable } };
    show();
    expect(await screen.findByText(unavailable)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Make the app" })).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("a member sees it and can't change it", async () => {
    api.routes["POST /api/v1/auth/sign-in"] = { status: 200, body: { ...apiMe, organizations: [{ ...apiOrg, role: "member" }] } };
    api.routes["GET /api/v1/orgs/o1/members"] = { status: 200, body: [{ ...apiMe.user, role: "member" }] };
    api.routes[`GET ${TEAM}`] = { status: 200, body: { makeAppUrl, app } };
    await signInOnApi();
    const { unmount } = show();
    expect(await screen.findByText("Connected to Acme")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Members may approve small things from Slack" })).toBeDisabled();
    unmount();

    api.routes[`GET ${TEAM}`] = { status: 200, body: { makeAppUrl, app: null } };
    show();
    expect(await screen.findByText("Slack isn't set up yet. An owner or admin can do it here.")).toBeInTheDocument();
  });
});
