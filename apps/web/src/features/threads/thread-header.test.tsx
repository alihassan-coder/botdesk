import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Thread } from "@/data/types";
import { renderUI } from "@/test/render";
import { apiScout, signInOnApi, withFakeApi } from "@/test/fake-api";
import { ThreadHeader } from "./thread-header";

const dm: Thread = {
  id: "t1", kind: "dm", title: "Scout", botId: "b1", participants: [{ type: "user", id: "u1" }, { type: "bot", id: "b1" }],
  lastMessageAt: "2026-12-02T09:00:00Z", lastMessagePreview: "",
} as Thread;
const computer = "/api/v1/orgs/o1/bots/b1/computer";

describe("Watch, for a bot working on its cloud computer", () => {
  const api = withFakeApi();

  beforeEach(() => {
    Object.assign(URL, { createObjectURL: vi.fn(() => "blob:frame"), revokeObjectURL: vi.fn() });
    api.routes[`GET ${computer}`] = {
      status: 200,
      body: {
        status: "running", name: "botdesk-scout", remoteId: "c1", cpu: 2, ram: 8, region: "us-east", startedAt: null,
        lastUsedAt: null, idleStopsAt: null, error: null, orgoUrl: null, apps: [], previews: [],
      },
    };
    api.routes[`GET ${computer}/screen`] = { status: 200, body: new Uint8Array([0xff, 0xd8, 0xff, 0xd9]) };
  });

  it("shows the computer's live screen from the chat while the bot works", async () => {
    api.routes["GET /api/v1/orgs/o1/bots"] = { status: 200, body: [{ ...apiScout, computer: "cloud", status: "working" }] };
    await signInOnApi();
    const { user } = renderUI(<ThreadHeader thread={dm} onToggleDetails={() => {}} />);

    await user.click(screen.getByRole("button", { name: "Watch" }));

    expect(await screen.findByRole("dialog", { name: "Scout's computer" })).toBeInTheDocument();
    await vi.waitFor(() => expect(api.sent.some((s) => s.key === `GET ${computer}/screen`)).toBe(true));
  });

  it("isn't offered while the bot is idle, or for a bot with a browser", async () => {
    api.routes["GET /api/v1/orgs/o1/bots"] = { status: 200, body: [{ ...apiScout, computer: "cloud", status: "idle" }] };
    await signInOnApi();
    const { unmount } = renderUI(<ThreadHeader thread={dm} onToggleDetails={() => {}} />);
    expect(screen.queryByRole("button", { name: "Watch" })).not.toBeInTheDocument();
    unmount();

    api.routes["GET /api/v1/orgs/o1/bots"] = { status: 200, body: [{ ...apiScout, status: "working" }] };
    await signInOnApi();
    renderUI(<ThreadHeader thread={dm} onToggleDetails={() => {}} />);
    expect(screen.queryByRole("button", { name: "Watch" })).not.toBeInTheDocument();
  });
});
