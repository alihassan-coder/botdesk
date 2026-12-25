import { describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { actions, getStoreSnapshot as state, useIsFollowUpGone } from "./store";

/* Follow-ups on the API (ADR 0054): a chat brings its own as it opens, the lists ask for every waiting one. */

const api = withFakeApi();

const waiting = {
  id: "f1", botId: "b1", threadId: "t1", requesterId: "u1", title: "Check whether Sara replied", instructions: "Look for her reply.",
  dueAt: "2026-11-19T09:00:00Z", status: "waiting", reason: null, until: null, quietTimes: 0, cameBackAt: null, createdAt: "2026-11-16T09:00:00Z",
};
const elsewhere = { ...waiting, id: "f2", threadId: "t2", dueAt: "2026-11-17T09:00:00Z" };
const done = { ...waiting, id: "f3", status: "came_back", cameBackAt: "2026-11-16T10:00:00Z" };
const WAITING = "GET /api/v1/orgs/o1/follow-ups?waiting=true";
const IN_CHAT = "GET /api/v1/orgs/o1/follow-ups?threadId=t1";

describe("follow-ups, on the API", () => {
  it("the list has every waiting one; a chat brings all of its own, ended ones too", async () => {
    await signInOnApi();
    api.routes[WAITING] = { status: 200, body: [elsewhere, waiting] };
    await actions.loadFollowUps();
    expect(state().followUps.map((f) => f.id)).toEqual(["f2", "f1"]);

    api.routes[IN_CHAT] = { status: 200, body: [done, { ...waiting, status: "cancelled" }] };
    await actions.loadFollowUps("t1");
    expect(state().followUps.map((f) => [f.id, f.status])).toEqual([["f2", "waiting"], ["f3", "came_back"], ["f1", "cancelled"]]);
    expect(state().followUps[1]).toEqual({
      id: "f3", botId: "b1", threadId: "t1", requesterId: "u1", title: "Check whether Sara replied", instructions: "Look for her reply.",
      dueAt: "2026-11-19T09:00:00Z", status: "came_back", quietTimes: 0, cameBackAt: "2026-11-16T10:00:00Z", createdAt: "2026-11-16T09:00:00Z",
    });
  });

  it("cancelling keeps what the API answered; one that's over already says so and shows how it is now", async () => {
    await signInOnApi();
    api.routes[IN_CHAT] = { status: 200, body: [waiting] };
    await actions.loadFollowUps("t1");
    api.routes["POST /api/v1/orgs/o1/follow-ups/f1/cancel"] = { status: 200, body: { ...waiting, status: "cancelled" } };
    await expect(actions.cancelFollowUp("f1")).resolves.toEqual({ ok: true });
    expect(state().followUps[0].status).toBe("cancelled");

    api.routes["POST /api/v1/orgs/o1/follow-ups/f1/cancel"] = { status: 409, body: { detail: "It came back already." } };
    api.routes[IN_CHAT] = { status: 200, body: [{ ...waiting, status: "came_back" }] };
    await expect(actions.cancelFollowUp("f1")).resolves.toEqual({ ok: false, error: "It came back already." });
    await vi.waitFor(() => expect(state().followUps[0].status).toBe("came_back"));
  });

  it("Run now asks the API and shows how it is after", async () => {
    await signInOnApi();
    api.routes[IN_CHAT] = { status: 200, body: [waiting] };
    await actions.loadFollowUps("t1");
    api.routes["POST /api/v1/orgs/o1/follow-ups/f1/run-now"] = { status: 202, body: { runId: "r1", threadId: "t1" } };
    api.routes[IN_CHAT] = { status: 200, body: [done, { ...waiting, status: "came_back" }] };
    await expect(actions.runFollowUpNow("f1")).resolves.toEqual({ ok: true });
    expect(state().followUps.find((f) => f.id === "f1")?.status).toBe("came_back");
  });

  it("an API that can't say leaves what's shown alone", async () => {
    await signInOnApi();
    api.routes[WAITING] = { status: 200, body: [waiting] };
    await actions.loadFollowUps();
    api.routes[WAITING] = { status: 404, body: { detail: "Not Found" } };
    await actions.loadFollowUps();
    expect(state().followUps.map((f) => f.id)).toEqual(["f1"]);
  });

  it("a card isn't taken for gone when its chat's follow-ups couldn't be loaded", async () => {
    await signInOnApi();
    const gone = renderHook(() => useIsFollowUpGone("f1", "t1"));
    api.routes[IN_CHAT] = { status: 503, body: { detail: "Try again." } };
    await act(() => actions.loadFollowUps("t1"));
    expect(gone.result.current).toBe(false);
    api.routes[IN_CHAT] = { status: 200, body: [] };
    await act(() => actions.loadFollowUps("t1"));
    expect(gone.result.current).toBe(true);
  });
});
