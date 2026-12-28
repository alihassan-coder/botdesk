import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { actions, getStoreSnapshot } from "@/data/store";
import type { Bot } from "@/data/types";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { BrowserOnComputer } from "./browser-on-computer";
import { EditBotDialog } from "./edit-bot-dialog";

const NAME = "Use websites in a browser on this computer";
const bot = (id: string) => getStoreSnapshot().bots.find((b) => b.id === id)!;
const talent = () => bot("b_talent"); // works through Claude Code on a member's computer

async function edit(shown: Bot) {
  const { user } = renderUI(<EditBotDialog bot={shown} />);
  await user.click(screen.getByRole("button", { name: "Edit" }));
  return user;
}

describe("Use websites in a browser on this computer (ADR 0058)", () => {
  it("is off until someone switches it on, and says what it means", async () => {
    const user = await edit(talent());
    const browser = screen.getByRole("switch", { name: NAME });
    expect(browser).not.toBeChecked();
    expect(browser).toHaveAccessibleDescription(/signed in only where you sign in there yourself/);

    await user.click(browser);
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(talent().browserOnComputer).toBe(true);
  });

  it("isn't there for a bot that doesn't work on a computer", async () => {
    await edit({ ...bot("b_chief"), browserOnComputer: false });
    expect(screen.queryByRole("switch", { name: NAME })).not.toBeInTheDocument();
  });

  it("isn't there on a server that offers it to no bot, or doesn't know it", async () => {
    await edit({ ...talent(), browserOnComputer: null });
    expect(screen.queryByRole("switch", { name: NAME })).not.toBeInTheDocument();
  });

  it("a member can switch it on only for a bot they made", async () => {
    await actions.changeMemberRole("u_me", "member");
    await edit({ ...talent(), createdBy: "u_sara" });
    const browser = screen.getByRole("switch", { name: NAME });
    expect(browser).toBeDisabled();
    expect(browser).toHaveAccessibleDescription(/Only owners, admins and whoever made this bot can switch it on\./);
  });

  it.each([
    ["one they made", { createdBy: "u_me", browserOnComputer: false }],
    ["any bot that has it on, to switch it off", { createdBy: "u_sara", browserOnComputer: true }],
  ])("a member can change it for %s", async (_, saved) => {
    await actions.changeMemberRole("u_me", "member");
    await edit({ ...talent(), ...saved });
    expect(screen.getByRole("switch", { name: NAME })).toBeEnabled();
  });
});

describe("a computer whose BotDesk is too old for it (ADR 0064)", () => {
  const api = withFakeApi();
  const computer = (name: string, runsBrowser: boolean | undefined, agent = "claude-code") => ({
    id: name, name, platform: "win32", appVersion: "0.5.0", online: true, lastSeenAt: null, createdAt: "2026-12-26T10:00:00Z", tokenHint: "x9Qa", runsBrowser,
    agents: [{ id: agent, name: agent, version: "2.1.347", status: "ready", detail: null, signInCommand: "claude", usesApiKey: false, models: [{ id: "opus", name: "Opus" }] }],
  });

  it.each([
    ["the one it works on", [computer("Ali's PC", false)], /BotDesk on Ali's PC is too old for this\. Update it there first\./],
    ["each of them, but none with another tool", [computer("Ali's PC", false), computer("Mini PC", false), computer("Laptop", true), computer("Old PC", false, "codex")], /BotDesk on Ali's PC and Mini PC is too old for this\./],
    ["none when it's new enough, or the server doesn't say", [computer("Ali's PC", true), computer("Mini PC", undefined)], null],
  ])("says to update %s", async (_, desktops, says) => {
    const its = talent();
    api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops } };
    await signInOnApi();
    renderUI(<BrowserOnComputer bot={{ ...its, browserOnComputer: false }} modelId="desktop:claude-code/opus" value={false} onChange={() => {}} />);

    await waitFor(() => expect(getStoreSnapshot().desktops.items).toHaveLength(desktops.length));
    const browser = screen.getByRole("switch", { name: NAME });
    if (says) expect(browser).toHaveAccessibleDescription(says);
    else expect(screen.queryByText(/too old/)).not.toBeInTheDocument();
  });
});
