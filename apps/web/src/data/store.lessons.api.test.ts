import { describe, expect, it, vi } from "vitest";
import { FakeEventSource } from "@/test/fake-event-source";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { actions, getStoreSnapshot as state } from "./store";

/* Lessons on the API (ADR 0062): a card brings its chat's, the bot's page its own, and an event only says where to look. */

const api = withFakeApi();
const at = "2026-12-20T09:00:00Z";
const one = {
  id: "l1", botId: "b1", status: "suggested", text: "Offer at most 10% off.", signal: "edited", about: "Send an email", forEveryone: false, taughtBy: "u1", threadId: "t1",
  createdAt: at, answeredAt: null, changedBy: null, changedAt: null, didntStick: false, replaces: { everyone: [], own: [] }, canAnswer: true, canChange: true, canTeachEveryone: true,
};
const yes = { answer: "remember" as const, text: one.text, forEveryone: false, replaces: [] };
const kept = { ...one, status: "kept", answeredAt: at, canAnswer: false };
const page = (lessons: unknown[]) => ({
  kept: lessons, gone: [],
  room: { everyone: { lessons: 0, mostLessons: 12, characters: 0, mostCharacters: 1200 }, own: { lessons: lessons.length, mostLessons: 8, characters: 22, mostCharacters: 800 } },
  before: null, now: { since: at, until: at, actions: 18, corrected: 1 },
});
const IN_CHAT = "GET /api/v1/orgs/o1/lessons?threadId=t1";
const OF_BOT = "GET /api/v1/orgs/o1/bots/b1/lessons";
const asked = (key: string) => api.sent.filter((request) => request.key === key).length;

describe("lessons, on the API", () => {
  it("several cards of one chat share one request", async () => {
    await signInOnApi();
    api.routes[IN_CHAT] = { status: 200, body: [one] };
    await Promise.all([actions.loadLessons("t1"), actions.loadLessons("t1")]);
    expect(asked(IN_CHAT)).toBe(1);
    expect(state().lessons).toEqual([{
      id: "l1", botId: "b1", status: "suggested", text: "Offer at most 10% off.", signal: "edited", about: "Send an email", forEveryone: false, taughtBy: "u1",
      threadId: "t1", createdAt: at, didntStick: false, replaces: { everyone: [], own: [] }, canAnswer: true, canChange: true, canTeachEveryone: true,
    }]);
  });

  it("an answer brings the bot's page up to date when it's showing", async () => {
    await signInOnApi();
    api.routes[IN_CHAT] = { status: 200, body: [one] };
    api.routes[OF_BOT] = { status: 200, body: page([]) };
    await actions.loadLessons("t1");
    await actions.loadBotLessons("b1");
    expect(state().botLessons.b1.page).toMatchObject({ kept: [], now: { actions: 18, corrected: 1 } });

    api.routes["POST /api/v1/orgs/o1/lessons/l1/answer"] = { status: 200, body: kept };
    api.routes[OF_BOT] = { status: 200, body: page([kept]) };
    await expect(actions.answerLesson("l1", yes)).resolves.toMatchObject({ ok: true, lesson: { status: "kept" } });
    expect(state().lessons[0].status).toBe("kept");
    await vi.waitFor(() => expect(state().botLessons.b1.page?.kept).toHaveLength(1));
  });

  it("answered somewhere else: the chat's event brings it as you may see it", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    await signInOnApi();
    api.routes["GET /api/v1/orgs/o1/threads/t1/runs"] = { status: 200, body: { runs: [], replayFrom: 4 } };
    api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [] };
    api.routes[IN_CHAT] = { status: 200, body: [one] };
    const close = actions.openThread("t1");
    await vi.waitFor(() => expect(FakeEventSource.last).toBeDefined());
    await actions.loadLessons("t1");
    api.routes[IN_CHAT] = { status: 200, body: [kept] };
    FakeEventSource.last?.emit("lesson_updated", { id: 9, threadId: "t1", data: { lessonId: "l1", botId: "b1" } });
    await vi.waitFor(() => expect(state().lessons[0].status).toBe("kept"));
    close();
  });

  it("when what it replaces was reworded meanwhile, the card has the new words by the time you hear of it", async () => {
    await signInOnApi();
    const against = (text: string) => ({ ...one, replaces: { everyone: [], own: [{ id: "l0", text, forEveryone: false }] } });
    api.routes[IN_CHAT] = { status: 200, body: [against("Offer 15%.")] };
    await actions.loadLessons("t1");
    api.routes["POST /api/v1/orgs/o1/lessons/l1/answer"] = { status: 409, body: { detail: "It has changed.", code: "lessons_changed" } };
    api.routes[IN_CHAT] = { status: 200, body: [against("Offer 20%.")] };
    await expect(actions.answerLesson("l1", yes)).resolves.toEqual({ ok: false, error: "It has changed." });
    expect(state().lessons[0].replaces.own[0].text).toBe("Offer 20%.");
  });

  it("no room says so, and leaves the question open", async () => {
    await signInOnApi();
    api.routes["POST /api/v1/orgs/o1/lessons/l1/answer"] = { status: 409, body: { detail: "No room.", code: "lessons_full" } };
    await expect(actions.answerLesson("l1", yes)).resolves.toEqual({ ok: false, error: "No room.", isFull: true });
  });
});
