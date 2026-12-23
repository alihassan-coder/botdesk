import { act, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { actions } from "@/data/store";
import { claudeCode, codex } from "@/test/desktop-app";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { AlwaysOnCard } from "./always-on-card";
import { LinkedDesktops } from "./linked-desktops";

const ADD = "Add a computer that's always on";
const mini = (fields: object = {}) => ({
  id: "d2", name: "mini-pc", platform: "linux", appVersion: "0.4.0", alwaysOn: true, online: true, lastSeenAt: "2026-12-23T10:00:00Z", createdAt: "2026-12-23T10:00:00Z",
  tokenHint: "m2Kd", agents: [], ...fields,
});
const laptop = mini({ id: "d1", name: "Laptop", platform: "win32", alwaysOn: false });

describe("Add a computer that's always on", () => {
  const api = withFakeApi();
  afterEach(() => vi.useRealTimers());

  const code = (value: string, minutes = 10) => ({ status: 201, body: { code: value, expiresAt: new Date(Date.now() + minutes * 60_000 + 5_000).toISOString() } });
  const desktops = (...items: object[]) => ({ status: 200, body: { desktops: items } });

  it("shows what you need and one command to copy, then the computer once it's linked, with its tools", async () => {
    api.routes["POST /api/v1/desktops/link-code"] = code("7Q2K-M9XT-4HBW-ZC3R");
    api.routes["GET /api/v1/desktops"] = desktops(laptop, mini({ id: "d0", name: "Old server" }));
    await signInOnApi();
    const { user } = renderUI(<AlwaysOnCard />);
    await user.click(screen.getByRole("button", { name: ADD }));

    const dialog = screen.getByRole("dialog", { name: ADD });
    expect(within(dialog).getByText(/Node\.js 22 or newer/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Claude Code, Codex or OpenCode on it, signed in as you/)).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "desktop app" })).toHaveAttribute("href", "/downloads");
    const command = await within(dialog).findByLabelText("Command to run on the other computer");
    expect(command).toHaveTextContent(/^npx -y --allow-remote=all \S+\/downloads\/botdesk-command\.tgz link 7Q2K-M9XT-4HBW-ZC3R --start --server http:\/\/api\.test$/);
    expect(within(dialog).getByText(/works once, for 10 more minutes/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Copy command" }));
    expect(await within(dialog).findByText("Copied")).toBeInTheDocument();
    await expect(navigator.clipboard.readText()).resolves.toBe(command.textContent);

    // The one that was there already isn't it.
    expect(within(dialog).getByText(/Waiting for the computer/)).toBeInTheDocument();
    api.routes["GET /api/v1/desktops"] = desktops(mini(), laptop, mini({ id: "d0", name: "Old server" }));
    expect(await screen.findByRole("dialog", { name: "mini-pc is linked" }, { timeout: 5_000 })).toBeInTheDocument();
    expect(screen.getByText("Checking its tools…")).toBeInTheDocument();
    api.routes["GET /api/v1/desktops"] = desktops(mini({ agents: [claudeCode, codex] }), laptop);
    expect(await screen.findByText(/^Claude Code is ready there\. Bots that use it work there as long as BotDesk runs on it/, undefined, { timeout: 5_000 })).toBeInTheDocument();
    await waitFor(() => expect(api.sent.some(({ key }) => key.startsWith("GET /api/v1/orgs/o1/models"))).toBe(true)); // to pick for a bot

    await user.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const asked = api.sent.length;
    await new Promise((resolve) => setTimeout(resolve, 3_000));
    expect(api.sent.length).toBe(asked); // closed: it stops looking
  }, 25_000);

  it("a code that has run out gives way to a new one, and a new one can be made any time", async () => {
    api.routes["POST /api/v1/desktops/link-code"] = code("1111-1111-1111-1111", -1);
    api.routes["GET /api/v1/desktops"] = desktops();
    await signInOnApi();
    const { user } = renderUI(<AlwaysOnCard />);
    await user.click(screen.getByRole("button", { name: ADD }));
    expect(await screen.findByText(/This code has run out/)).toBeInTheDocument();
    expect(screen.queryByText(/1111/)).not.toBeInTheDocument();

    api.routes["POST /api/v1/desktops/link-code"] = code("2222-2222-2222-2222");
    await user.click(screen.getByRole("button", { name: "Make a new code" }));
    expect(await screen.findByText("2222-2222-2222-2222")).toBeInTheDocument();
    api.routes["POST /api/v1/desktops/link-code"] = code("3333-3333-3333-3333");
    await user.click(screen.getByRole("button", { name: "New code" }));
    expect(await screen.findByText("3333-3333-3333-3333")).toBeInTheDocument();
    expect(screen.queryByText(/2222/)).not.toBeInTheDocument();
  }, 15_000);

  it("says why there's no code, and what's in the way of a server without https", async () => {
    api.routes["POST /api/v1/desktops/link-code"] = { status: 409, body: { detail: "You can link 10 computers. Unlink one first." } };
    api.routes["GET /api/v1/desktops"] = desktops();
    await signInOnApi();
    const { user } = renderUI(<AlwaysOnCard />);
    await user.click(screen.getByRole("button", { name: ADD }));
    expect(await screen.findByText("You can link 10 computers. Unlink one first.")).toBeInTheDocument();
    api.routes["POST /api/v1/desktops/link-code"] = code("4444-4444-4444-4444");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/Computers link only over https/)).toBeInTheDocument(); // http://api.test
  }, 15_000);

  it("an always-on computer that's offline says what to do", async () => {
    api.routes["GET /api/v1/desktops"] = desktops(mini({ online: false }));
    await signInOnApi();
    renderUI(<LinkedDesktops empty="None" />);
    await act(() => actions.loadDesktops({ force: true }));
    const row = await screen.findByRole("listitem");
    expect(row).toHaveTextContent("Always on");
    expect(row).toHaveTextContent("Your bots wait for it. See that it's on, then run ~/.local/bin/botdesk status there.");
  });
});

describe("Add a computer that's always on, in the demo", () => {
  it("shows the command with no code in it, nothing to copy, and the way to an account", async () => {
    const { user } = renderUI(<AlwaysOnCard />);
    await user.click(screen.getByRole("button", { name: ADD }));
    expect(await screen.findByLabelText("Command to run on the other computer")).toHaveTextContent(/link XXXX-XXXX-XXXX-XXXX --start$/);
    expect(screen.getByRole("link", { name: "Create an account" })).toHaveAttribute("href", "/sign-up");
    expect(screen.queryByRole("button", { name: "Copy command" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Waiting for the computer/)).not.toBeInTheDocument();
  });
});
