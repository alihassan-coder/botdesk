import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import type { Message } from "@/data/types";
import { renderUI } from "@/test/render";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { FeedbackButtons } from "./feedback-buttons";

const reply = (id = "m_reply"): Message => ({
  id, threadId: "t1", author: { type: "bot", id: "b1" }, parts: [{ type: "text", text: "Done." }],
  status: "complete", createdAt: "2026-12-01T10:00:00Z",
});

describe("Rating a reply in the demo", () => {
  it("thumbs up, then again to take it back", async () => {
    const { user } = renderUI(<FeedbackButtons message={reply()} />);
    const good = screen.getByRole("button", { name: "Good reply" });
    await user.click(good);
    expect(good).toHaveAttribute("aria-pressed", "true");
    expect(state().feedback.m_reply).toEqual({ messageId: "m_reply", rating: "up" });
    await user.click(good);
    expect(good).toHaveAttribute("aria-pressed", "false");
    expect(state().feedback.m_reply).toBeUndefined();
  });

  it("thumbs down asks what went wrong, and the note is kept", async () => {
    const { user } = renderUI(<FeedbackButtons message={reply("m_bad")} />);
    await user.click(screen.getByRole("button", { name: "Bad reply" }));
    expect(state().feedback.m_bad?.rating).toBe("down");
    await user.type(screen.getByLabelText(/What went wrong/), "The numbers were from last month");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(state().feedback.m_bad).toEqual({ messageId: "m_bad", rating: "down", note: "The numbers were from last month" });
  });
});

describe("Rating a reply on the API", () => {
  const api = withFakeApi();
  const url = "/api/v1/orgs/o1/threads/t1/messages/m9/feedback";

  it("quick clicks save in turn, and a refused earlier one doesn't undo the later choice", async () => {
    await signInOnApi();
    let release = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    api.routes[`PUT ${url}`] = { status: 409, body: { detail: "Try again." }, wait: held }; // the first is refused, late
    const first = actions.giveFeedback(reply("m9"), "up");
    const second = actions.giveFeedback(reply("m9"), "down"); // clicked before the first came back
    expect(state().feedback.m9?.rating).toBe("down");
    await vi.waitFor(() => expect(api.sent.filter((s) => s.key === `PUT ${url}`)).toHaveLength(1)); // the second waits its turn
    api.routes[`PUT ${url}`] = { status: 200, body: { messageId: "m9", rating: "down", note: null, updatedAt: "2026-12-01T10:00:01Z" } };
    release();

    expect(await first).toEqual({ ok: false, error: "Try again." });
    expect(await second).toEqual({ ok: true });
    expect(state().feedback.m9?.rating).toBe("down"); // not put back to before the first
    expect(api.sent.filter((s) => s.key === `PUT ${url}`).map((s) => (s.body as { rating: string }).rating)).toEqual(["up", "down"]);
  });

  it("loads your ratings in the chat, sends a new one, and puts it back if refused", async () => {
    api.routes["GET /api/v1/orgs/o1/threads/t1/feedback"] = { status: 200, body: [{ messageId: "m9", rating: "up", note: null, updatedAt: "2026-12-01T10:00:00Z" }] };
    await signInOnApi();
    const { user } = renderUI(<FeedbackButtons message={reply("m9")} />);
    await vi.waitFor(() => expect(screen.getByRole("button", { name: "Good reply" })).toHaveAttribute("aria-pressed", "true"));

    api.routes[`PUT ${url}`] = { status: 404, body: { detail: "That message isn't in this chat." } };
    await user.click(screen.getByRole("button", { name: "Bad reply" }));
    await vi.waitFor(() => expect(state().feedback.m9?.rating).toBe("up")); // refused: back as it was
    expect(api.sent.some((s) => s.key === `PUT ${url}` && (s.body as { rating: string }).rating === "down")).toBe(true);
  });
});
