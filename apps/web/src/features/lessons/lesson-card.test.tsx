import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { actions, getStoreSnapshot as state, useLesson } from "@/data/store";
import type { Lesson, Message } from "@/data/types";
import { MessageItem } from "@/features/threads/message-item";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { LessonCard } from "./lesson-card";

/* The card where a bot asks whether to always do it your way (ADR 0062). */

const asked: Message = {
  id: "m32", threadId: "t_sales", author: { type: "system", id: "system" }, createdAt: "2026-11-12T05:00:00Z", status: "complete",
  parts: [{ type: "text", text: "Should I always do it like this? Offer at most 10% off." }, { type: "lesson", lessonId: "l_discount" }],
};
const lesson = (id = "l_discount") => state().lessons.find((each) => each.id === id);
const press = (name: string | RegExp) => screen.getByRole("button", { name });

describe("in the demo", () => {
  beforeEach(() => actions.reset());

  it("asks with the exact sentence, why, and the one it would replace", () => {
    renderUI(<MessageItem message={asked} isGroup={false} />);
    expect(screen.getByRole("heading", { name: "Should I always do it like this?" })).toBeInTheDocument();
    expect(screen.getByText("Offer at most 10% off, also when they pay for the year.")).toBeInTheDocument();
    expect(screen.getByText("You changed “Send an email” before approving it.")).toBeInTheDocument();
    expect(screen.getByText(/It takes the place of:/)).toHaveTextContent("Offer up to 15% off when they pay for the year.");
    expect(screen.getByRole("combobox", { name: "Where it counts" })).toHaveTextContent("My own chats with Sales Outbound");
  });

  it("yes keeps it for your own chats, says so, and can be taken back and put back", async () => {
    const { user } = renderUI(<MessageItem message={asked} isGroup={false} />);
    await user.click(press("Yes, remember"));
    const outcome = await screen.findByText("Remembered. Sales Outbound works this way from its next task on, in your own chats.");
    expect(outcome).toHaveFocus();
    expect(lesson()).toMatchObject({ status: "kept", forEveryone: false });
    expect(lesson("l_yearly")?.status).toBe("replaced");

    await user.click(press("Take it back"));
    expect(await screen.findByText(/^You removed this/)).toHaveFocus();
    await user.click(press("Put it back"));
    expect(await screen.findByText(/^Remembered/)).toBeInTheDocument();
  });

  it("your words and your choice of whose chats go along with the yes, all by keyboard", async () => {
    const { user } = renderUI(<MessageItem message={asked} isGroup={false} />);
    press("Edit").focus();
    await user.keyboard("{Enter}");
    const words = screen.getByRole("textbox", { name: "What the bot should do" });
    expect(words).toHaveFocus();
    await user.clear(words);
    expect(press("Yes, remember")).toBeDisabled();
    await user.type(words, "Never go above 10% off.");
    screen.getByRole("combobox", { name: "Where it counts" }).focus();
    await user.keyboard("{Enter}{ArrowDown}{Enter}");
    expect(screen.getByText("It works this way for your whole team, in groups too.")).toBeInTheDocument();
    press("Yes, remember").focus();
    await user.keyboard("{Enter}");
    expect(await screen.findByText(/^Remembered.*in everyone's chats\.$/)).toBeInTheDocument();
    expect(lesson()).toMatchObject({ status: "kept", text: "Never go above 10% off.", forEveryone: true });
  });

  it("Escape leaves the words as they were, with focus on Edit", async () => {
    const { user } = renderUI(<MessageItem message={asked} isGroup={false} />);
    await user.click(press("Edit"));
    await user.keyboard("!!{Escape}");
    expect(press("Edit")).toHaveFocus();
    expect(screen.getByText("Offer at most 10% off, also when they pay for the year.")).toBeInTheDocument();
  });

  it("just this once keeps nothing, and you can still change your mind", async () => {
    const { user } = renderUI(<MessageItem message={asked} isGroup={false} />);
    await user.click(press("Just this once"));
    expect(await screen.findByText("Just this once. Sales Outbound won't bring this up again.")).toHaveFocus();
    expect(lesson("l_yearly")?.status).toBe("kept");
    await user.click(press("Remember it after all"));
    expect(await screen.findByText(/^Remembered/)).toBeInTheDocument();
  });
});

describe("for others", () => {
  beforeEach(() => actions.reset());
  const base = { ...(state().lessons[0] as Lesson), id: "x", taughtBy: "u_sara", status: "suggested" as const, canAnswer: false, canChange: false };

  it("a teammate reads who was asked, and gets no buttons", () => {
    renderUI(<LessonCard lesson={{ ...base, text: "Be brief." }} />);
    expect(screen.getByText(/^Sales Outbound asked Sara .*whether to always do it like this\.$/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("who may not teach it for everyone is told so instead of choosing", () => {
    renderUI(<LessonCard lesson={{ ...base, text: "Be brief.", taughtBy: "u_me", canAnswer: true, canTeachEveryone: false, forEveryone: true }} />);
    expect(screen.getByText(/^Only in your own chats with Sales Outbound, not in groups\./)).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("what somebody keeps for their own chats stays theirs", () => {
    renderUI(<LessonCard lesson={{ ...base, status: "kept", text: "", forEveryone: false }} />);
    expect(screen.getByText(/ keeps what Sales Outbound learned from this for their own chats\.$/)).toBeInTheDocument();
  });
});

describe("when the bot has no room, on the API", () => {
  const api = withFakeApi();
  const at = "2026-12-20T09:00:00Z";
  const one = {
    id: "l1", botId: "b1", status: "suggested", text: "Offer at most 10% off.", signal: "edited", about: "Send an email", forEveryone: false, taughtBy: "u1", threadId: "t1",
    createdAt: at, answeredAt: null, changedBy: null, changedAt: null, didntStick: false, replaces: null, canAnswer: true, canChange: true, canTeachEveryone: true,
  };
  const old = { ...one, id: "l0", status: "kept", text: "Sign as Zara.", canAnswer: false };
  const everyones = { ...old, id: "l9", text: "Be brief.", forEveryone: true, canChange: false };
  const ANSWER = "POST /api/v1/orgs/o1/lessons/l1/answer";
  const Card = () => {
    const shown = useLesson("l1");
    return shown ? <LessonCard lesson={shown} /> : null;
  };

  it("it asks what it can forget, and sends the yes again with that", async () => {
    await signInOnApi();
    api.routes["GET /api/v1/orgs/o1/lessons?threadId=t1"] = { status: 200, body: [one] };
    api.routes["GET /api/v1/orgs/o1/bots/b1/lessons"] = { status: 200, body: { kept: [everyones, old], gone: [], room: { lessons: 20, mostLessons: 20, characters: 900, mostCharacters: 2000 }, before: null, now: null } };
    api.routes[ANSWER] = { status: 409, body: { detail: "This bot has no room for another lesson. Choose one it can drop.", code: "lessons_full" } };
    await actions.loadLessons("t1");
    const { user } = renderUI(<Card />);
    await user.click(press("Yes, remember"));

    const room = within(await screen.findByRole("group", { name: "Scout has no room for another lesson. What can it forget?" }));
    expect(room.getByText(/^Scout has no room/)).toHaveFocus();
    const choices = await room.findAllByRole("checkbox");
    expect(choices).toHaveLength(1); // only what you may change
    expect(room.getByRole("button", { name: "Forget it and remember this" })).toBeDisabled();
    await user.click(room.getByRole("checkbox", { name: "Sign as Zara." }));

    api.routes[ANSWER] = { status: 200, body: { ...one, status: "kept", answeredAt: at, canAnswer: false } };
    await user.click(room.getByRole("button", { name: "Forget it and remember this" }));
    expect(await screen.findByText("Remembered. Scout works this way from its next task on, in your own chats.")).toHaveFocus();
    await waitFor(() => expect(api.sent.filter(({ key }) => key === ANSWER).map(({ body }) => body)).toEqual([
      { answer: "remember", forEveryone: false },
      { answer: "remember", forEveryone: false, drop: ["l0"] },
    ]));
  });
});
