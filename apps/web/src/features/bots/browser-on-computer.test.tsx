import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { actions, getStoreSnapshot } from "@/data/store";
import type { Bot } from "@/data/types";
import { renderUI } from "@/test/render";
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
