import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import type { SlashCommand } from "@/data/types";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { Composer } from "./composer";

/* Slash commands on the API: the list comes from the server, and while a bot works /stop stops it. */

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
const toast = vi.fn();
vi.mock("sonner", () => ({ toast: Object.assign((message: string) => toast(message), { error: (message: string) => toast(message) }) }));

/** The chat's stream: these tests don't need its events. */
class QuietEventSource {
  addEventListener() {}
  close() {}
}

const SERVER_COMMANDS: SlashCommand[] = [
  { name: "help", title: "Help", description: "See every slash command and what it does.", kind: "app", argsHint: "" },
  { name: "summarize", title: "Summarize", description: "Decisions, open questions and next steps from this chat.", kind: "task", argsHint: "focus on the launch dates" },
  { name: "research", title: "Research", description: "Deep research from several sources, with a report and links.", kind: "task", argsHint: "best CRM" },
  { name: "remember", title: "Remember", description: "Teach the bot something about you, kept for later chats.", kind: "task", argsHint: "I like short replies" },
  { name: "new", title: "New conversation", description: "Start fresh: the bot stops reading the messages above.", kind: "direct", argsHint: "" },
  { name: "stop", title: "Stop", description: "Stop the bot's reply now.", kind: "app", argsHint: "" },
];

const working = {
  id: "r1", botId: "b1", threadId: "t1", triggerMessageId: "m1", replyMessageId: null, status: "running", stepsUsed: 2,
  maxSteps: 25, maxSeconds: 900, createdAt: "2026-11-27T09:00:00Z", startedAt: "2026-11-27T09:00:01Z", finishedAt: null, error: null,
};
const sentMessage = {
  id: "m2", threadId: "t1", author: { type: "user", id: "u1" }, parts: [{ type: "text", text: "x" }], status: "complete",
  createdAt: "2026-11-27T09:01:00Z", runIds: [],
};

describe("Slash commands on the API", () => {
  const api = withFakeApi();
  const dm = () => state().threads.find((t) => t.id === "t1")!;
  const box = () => screen.getByRole("textbox", { name: "Message Scout" });
  const posted = () => api.sent.filter((r) => r.key === "POST /api/v1/orgs/o1/threads/t1/messages").map((r) => r.body);
  const cancelled = () => api.sent.filter((r) => r.key === "POST /api/v1/orgs/o1/runs/r1/cancel");

  beforeEach(async () => {
    toast.mockClear();
    vi.stubGlobal("EventSource", QuietEventSource);
    api.routes["GET /api/v1/orgs/o1/slash-commands"] = { status: 200, body: SERVER_COMMANDS };
    api.routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [working], lastEventId: 1, replayFrom: 1 } };
    api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [] };
    api.routes["POST /api/v1/orgs/o1/threads/t1/messages"] = { status: 201, body: sentMessage };
    api.routes["POST /api/v1/orgs/o1/runs/r1/cancel"] = { status: 202, body: {} };
    api.routes["GET /api/v1/orgs/o1/voice"] = { status: 200, body: { available: false, provider: null, model: null, message: "" } };
    await signInOnApi();
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().runs.some((r) => r.threadId === "t1")).toBe(true));
  });

  it("the menu shows the server's commands", async () => {
    const { user } = renderUI(<Composer thread={dm()} />);
    await vi.waitFor(() => expect(state().slashCommands).toHaveLength(SERVER_COMMANDS.length));

    await user.type(box(), "/");

    const names = screen.getAllByRole("option").map((o) => o.textContent?.split(" ")[0].replace(/[A-Z].*$/, ""));
    expect(names).toEqual(SERVER_COMMANDS.map((c) => `/${c.name}`));
  });

  it("/stop while the bot works stops its run and sends nothing", async () => {
    const { user } = renderUI(<Composer thread={dm()} />);
    await vi.waitFor(() => expect(state().slashCommands).toHaveLength(SERVER_COMMANDS.length));

    await user.type(box(), "/stop{Enter}");

    await vi.waitFor(() => expect(cancelled()).toHaveLength(1));
    expect(posted()).toEqual([]);
    expect(box()).toHaveValue("");
  });

  it("a task command is sent as typed, now, while the bot works", async () => {
    const { user } = renderUI(<Composer thread={dm()} />);
    await vi.waitFor(() => expect(state().slashCommands).toHaveLength(SERVER_COMMANDS.length));

    await user.type(box(), "/research best CRM for us{Enter}");

    await vi.waitFor(() => expect(posted()).toEqual([{ text: "/research best CRM for us", delivery: "now" }]));
  });

  it("/remember and /new are sent for the API to handle", async () => {
    const { user } = renderUI(<Composer thread={dm()} />);
    await vi.waitFor(() => expect(state().slashCommands).toHaveLength(SERVER_COMMANDS.length));

    await user.type(box(), "/remember I like short replies{Alt>}{Enter}{/Alt}");
    await user.type(box(), "/new{Alt>}{Enter}{/Alt}");

    await vi.waitFor(() => expect(posted()).toEqual([{ text: "/remember I like short replies" }, { text: "/new" }]));
  });
});
