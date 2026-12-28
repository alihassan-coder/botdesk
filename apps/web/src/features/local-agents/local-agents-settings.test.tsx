import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { antigravity, claudeCode, codex, opencode, unlinkedComputer, useFakeDesktopApp } from "@/test/desktop-app";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { LocalAgentsSettings } from "./local-agents-settings";

const linkedHere = { ...unlinkedComputer, linked: true, desktopId: "dk_ali_pc", connection: "online" as const };

describe("Settings → Local agents in a browser", () => {
  it("says what local agents are, points to the desktop app, and lists your computers to unlink", async () => {
    const { user } = renderUI(<LocalAgentsSettings commandReady />);

    expect(screen.getByText(/use the Claude Code, Codex or OpenCode you already pay for/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Get the desktop app" })).toHaveAttribute("href", "/downloads");
    const [pc, mini] = within(screen.getByRole("list", { name: "Your computers" })).getAllByRole("listitem");
    expect(within(pc).getByText("Ali's PC")).toBeInTheDocument();
    expect(within(pc).getByText("Online")).toBeInTheDocument();
    expect(within(pc).getByText(/Claude Code, Codex/)).toBeInTheDocument();
    expect(within(pc).queryByText("Always on")).not.toBeInTheDocument();
    expect(within(mini).getByText("Mini PC")).toBeInTheDocument();
    expect(within(mini).getByText("Always on")).toBeInTheDocument();

    for (const [row, name] of [[pc, "Ali's PC"], [mini, "Mini PC"]] as const) {
      await user.click(within(row).getByRole("button", { name: "Unlink" }));
      expect(screen.getByRole("alertdialog", { name: `Unlink ${name}?` })).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Unlink" }));
    }
    expect(await screen.findByText(/No computer is linked yet/)).toBeInTheDocument();
  }, 15_000);

  it("renames a computer, as chats will show it", async () => {
    const { user } = renderUI(<LocalAgentsSettings commandReady />);
    await user.click(screen.getByRole("button", { name: "Rename Ali's PC" }));
    const name = screen.getByLabelText("Name");
    await user.clear(name);
    await user.type(name, "Studio Mac");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Studio Mac")).toBeInTheDocument();
  }, 15_000);
});

describe("Settings → Local agents in the desktop app", () => {
  const app = useFakeDesktopApp();

  it("shows every tool's status, with the sign-in command to copy and a warning when an API key bills", async () => {
    app.install({ state: { ...unlinkedComputer, agents: [{ ...claudeCode, usesApiKey: true, detail: "Using an API key" }, codex, opencode, antigravity] } });
    const { user } = renderUI(<LocalAgentsSettings commandReady />);

    const tools = await screen.findByRole("list", { name: "Tools on this computer" });
    const [claude, codexRow, opencodeRow, antigravityRow] = within(tools).getAllByRole("listitem");
    expect(claude).toHaveTextContent("Claude Code2.1.347");
    expect(claude).toHaveTextContent("Using an API key · 2 models");
    expect(claude).toHaveTextContent("Ready");
    expect(claude).toHaveTextContent("Uses an API key, so that key is billed, not your plan.");
    expect(codexRow).toHaveTextContent("Signed out");
    expect(within(codexRow).getByText("codex login")).toBeInTheDocument();
    expect(opencodeRow).toHaveTextContent("Not installed");
    expect(within(opencodeRow).getByRole("link", { name: "How to install OpenCode" })).toHaveAttribute("href", "https://opencode.ai/docs");
    expect(antigravityRow).toHaveTextContent("Couldn't check");
    expect(antigravityRow).toHaveTextContent("It didn't answer in 15 seconds.");
    // Each row shows the tool's own logo, and the page says whose they are.
    expect([claude, codexRow, opencodeRow, antigravityRow].map((row) => row.querySelector("[data-agent-logo]")?.getAttribute("data-agent-logo"))).toEqual([
      "claude-code", "codex", "opencode", "antigravity",
    ]);
    expect(screen.getByText("Tool names and logos belong to their owners and only show which tools you have.")).toBeInTheDocument();

    await user.click(within(codexRow).getByRole("button", { name: "Copy codex login" }));
    await waitFor(() => expect(within(codexRow).getByText("Copied")).toBeInTheDocument());
    await expect(navigator.clipboard.readText()).resolves.toBe("codex login");

    await user.click(screen.getByRole("button", { name: "Check again" }));
    expect(app.localAgents.detect).toHaveBeenCalled();
    expect(screen.getByText(/Tools work in this folder with your permissions\. BotDesk asks you before they edit files or run commands/)).toBeInTheDocument();
  }, 15_000);

  it("changes and opens the working folder through the app", async () => {
    app.install();
    const { user } = renderUI(<LocalAgentsSettings commandReady />);
    expect(await screen.findByText("C:\\Users\\ali\\BotDesk")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Change" }));
    await user.click(screen.getByRole("button", { name: "Open" }));
    expect(app.localAgents.chooseFolder).toHaveBeenCalled();
    expect(app.localAgents.openFolder).toHaveBeenCalled();
  });

  it("forgets the sites your bots' browser is signed in to, after asking, and only offers it when there may be some", async () => {
    app.install({ state: { ...linkedHere, browserKept: true } });
    const { user } = renderUI(<LocalAgentsSettings commandReady />);
    await user.click(await screen.findByRole("button", { name: "Forget sign-ins" }));
    expect(app.localAgents.forgetSites).not.toHaveBeenCalled();
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Forget sign-ins" }));
    expect(app.localAgents.forgetSites).toHaveBeenCalledOnce();
    await waitFor(() => expect(screen.queryByText("Your bots' browser")).not.toBeInTheDocument());
  });

  it("lists the sites that ask before they send anything, and stops that for one", async () => {
    app.install({ state: { ...linkedHere, browserKept: true, asksOn: ["example.com", "shop.example.org"] } });
    const { user } = renderUI(<LocalAgentsSettings commandReady />);
    const list = await screen.findByRole("list", { name: "Sites that ask before they send anything" });
    expect(within(list).getAllByRole("listitem").map((each) => each.firstChild?.textContent)).toEqual(["example.com", "shop.example.org"]);
    await user.click(within(list).getByRole("button", { name: "Stop asking on example.com" }));
    expect(app.localAgents.stopAsking).toHaveBeenCalledExactlyOnceWith("example.com");
    await waitFor(() => expect(within(list).getAllByRole("listitem")).toHaveLength(1));
  });

  it("a linked computer shows its live connection, from the app's changes, and lists only your other computers", async () => {
    app.install({ state: { ...linkedHere, connection: "connecting" } });
    renderUI(<LocalAgentsSettings commandReady />);
    expect(await screen.findByText("Connecting…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Rename Ali's PC" })).toBeInTheDocument();
    const others = within(screen.getByRole("list", { name: "Your computers" })).getAllByRole("listitem");
    expect(others.map((row) => within(row).getByRole("button", { name: /^Rename/ }).getAttribute("aria-label"))).toEqual(["Rename Mini PC"]);

    app.emit({ ...linkedHere, activeTurns: [{ id: "lt1", botName: "Scout", agent: "claude-code", startedAt: "2026-12-18T10:00:00Z" }] });
    expect(await screen.findByText("Connected: your bots can work here")).toBeInTheDocument();
    expect(screen.getByText("Scout is working in Claude Code")).toBeInTheDocument();
  });

  it("a computer linked to someone else's account offers to work for you instead", async () => {
    app.install({ state: { ...linkedHere, desktopId: "someone-elses" } });
    renderUI(<LocalAgentsSettings commandReady />);
    expect(await screen.findByText("Linked to someone else's account.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use this computer for me" })).toBeInTheDocument();
  });

  it("says when the link only lasts until the app closes", async () => {
    app.install({ state: { ...unlinkedComputer, secureStorage: false } });
    renderUI(<LocalAgentsSettings commandReady />);
    expect(await screen.findByText(/no safe place to keep the link, so it lasts until you close the app/)).toBeInTheDocument();
  });

  it("an app from before local agents points to the downloads page", () => {
    app.install({ old: true });
    renderUI(<LocalAgentsSettings commandReady />);
    expect(screen.getByText(/This version of the desktop app \(0\.1\.0\) can't run local agents yet/)).toBeInTheDocument();
    const updates = screen.getAllByRole("link", { name: "Update the desktop app" });
    expect(updates.map((l) => l.getAttribute("href"))).toEqual(["/downloads", "/downloads"]);
    expect(screen.getByText("BotDesk 0.1.0")).toBeInTheDocument();
  });
});

describe("Use this computer, on an account", () => {
  const api = withFakeApi();
  const app = useFakeDesktopApp();

  it("links this computer and then shows it as yours", async () => {
    app.install();
    api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops: [] } };
    api.routes["POST /api/v1/desktops"] = {
      status: 201,
      body: {
        desktop: { id: "d1", name: "ALI-PC", platform: "win32", appVersion: "0.2.0", online: false, lastSeenAt: null, createdAt: "2026-12-18T10:00:00Z", tokenHint: "x9Qa", agents: [] },
        token: "bdd_test-desktop-token-not-real-1234",
      },
    };
    await signInOnApi();
    const { user } = renderUI(<LocalAgentsSettings commandReady />);

    expect(await screen.findByText("Your bots can't work here yet.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Use this computer" }));
    expect(await screen.findByText("Connecting…")).toBeInTheDocument();
    expect(app.localAgents.link).toHaveBeenCalledWith(expect.objectContaining({ desktopId: "d1" }));
    expect(screen.getByRole("button", { name: "Rename ALI-PC" })).toBeInTheDocument();
  });
});

describe("Settings → Local agents when the desktop app doesn't answer", () => {
  const app = useFakeDesktopApp();

  it("says it couldn't reach the app instead of loading forever, and Try again asks again", async () => {
    app.install();
    app.localAgents.getState.mockRejectedValueOnce(new Error("No handler registered for 'local-agents:get-state'"));
    app.updates.getState.mockRejectedValueOnce(new Error("No handler registered for 'updates:get-state'"));
    const { user } = renderUI(<LocalAgentsSettings commandReady />);

    const alerts = await screen.findAllByRole("alert");
    expect(alerts.map((a) => a.textContent)).toEqual([expect.stringContaining("Couldn't reach the desktop app."), expect.stringContaining("Couldn't reach the desktop app.")]);
    await user.click(within(alerts[0]).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("list", { name: "Tools on this computer" })).toBeInTheDocument();
    expect(screen.getByText("BotDesk 0.2.0")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("Unlinking this computer when the app can't forget the link", () => {
  const api = withFakeApi();
  const app = useFakeDesktopApp();

  it("says the link no longer works, not that it's someone else's, and Unlink here retries", async () => {
    const d1 = { id: "d1", name: "ALI-PC", platform: "win32", appVersion: "0.2.0", online: true, lastSeenAt: null, createdAt: "2026-12-18T10:00:00Z", tokenHint: "x9Qa", agents: [] };
    app.install({ state: { ...unlinkedComputer, linked: true, desktopId: "d1", connection: "online" } });
    api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops: [d1] } };
    api.routes["DELETE /api/v1/desktops/d1"] = { status: 204 };
    app.localAgents.unlink.mockRejectedValueOnce(new Error("The link store is locked."));
    await signInOnApi();
    const { user } = renderUI(<LocalAgentsSettings commandReady />);

    expect(await screen.findByText("Connected: your bots can work here")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Unlink" }));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Unlink" }));

    expect(await screen.findByText("This computer's link no longer works.")).toBeInTheDocument();
    expect(screen.queryByText(/someone else's account/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Unlink here" }));
    expect(await screen.findByText("Your bots can't work here yet.")).toBeInTheDocument();
    expect(app.localAgents.unlink).toHaveBeenCalledTimes(2);
  }, 15_000);
});
