import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { actions, getStoreSnapshot as state, useLesson } from "@/data/store";
import type { Lesson, Message } from "@/data/types";
import { MessageItem } from "@/features/threads/message-item";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { yesTo } from "@/lib/lesson-text";
import { renderUI } from "@/test/render";
import { LessonCard } from "./lesson-card";
import { LessonPart } from "./lesson-part";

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
    await user.click(press(/^Put it back/)); // nothing stands in its place, so nothing to ask
    expect(await screen.findByText(/^Remembered/)).toBeInTheDocument();
  });

  it("one that only looks like a rival can stay: you decide, and see it before you say yes", async () => {
    const { user } = renderUI(<MessageItem message={asked} isGroup={false} />);
    await user.click(press("Keep both"));
    expect(screen.queryByText(/It takes the place of:/)).not.toBeInTheDocument();
    expect(screen.getByText(/This one stays too:/)).toHaveTextContent("Offer up to 15% off when they pay for the year.");
    await user.click(press("Replace it")); // or not
    expect(screen.getByText(/It takes the place of:/)).toBeInTheDocument();
    await user.click(press("Keep both"));
    await user.click(press("Yes, remember"));
    expect(await screen.findByText(/^Remembered/)).toBeInTheDocument();
    expect([lesson()?.status, lesson("l_yearly")?.status]).toEqual(["kept", "kept"]);

    await user.click(press("Take it back"));
    await user.click(press(/^Put it back/)); // they have nothing to do with each other any more
    expect(await screen.findByText(/^Remembered/)).toBeInTheDocument();
    expect(lesson("l_yearly")?.status).toBe("kept");
  });

  it("putting back the one it replaced says what goes for it, and does only that", async () => {
    await actions.answerLesson("l_discount", yesTo(lesson() as Lesson));
    const { user } = renderUI(<LessonCard lesson={lesson("l_yearly") as Lesson} threadId="t_sales" />);
    await user.click(press(/^Put it back/));
    const question = screen.getByText("This brings back “Offer up to 15% off when they pay for the year.” and removes “Offer at most 10% off, also when they pay for the year.”");
    expect(question).toHaveFocus();
    await user.click(press("Leave it"));
    expect(press(/^Put it back/)).toHaveFocus();
    expect(lesson()?.status).toBe("kept");
    await user.click(press(/^Put it back/));
    await user.click(press("Put it back"));
    await waitFor(() => expect(lesson("l_yearly")?.status).toBe("kept"));
    expect(lesson()?.status).toBe("replaced");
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
    await user.click(press("Change my answer"));
    expect(screen.getByRole("heading", { name: "Should I always do it like this?" })).toHaveFocus();
    await user.click(press("Just this once")); // or not
    expect(screen.getByText(/^Just this once\./)).toHaveFocus();
    await user.click(press("Change my answer"));
    await user.click(press("Yes, remember"));
    expect(await screen.findByText(/^Remembered/)).toBeInTheDocument();
  });

  it("changing your mind in a group says whose chats it's for before you say yes", async () => {
    const inGroup = { ...(lesson() as Lesson), status: "declined" as const, forEveryone: true };
    const { user } = renderUI(<LessonCard lesson={inGroup} threadId="t_sales" />);
    await user.click(press("Change my answer"));
    expect(screen.getByRole("combobox", { name: "Where it counts" })).toHaveTextContent("Everyone's chats with Sales Outbound");
    expect(screen.getByText("It works this way for your whole team, in groups too.")).toBeInTheDocument();
  });
});

describe("for others", () => {
  beforeEach(() => actions.reset());
  const base = { ...(state().lessons[0] as Lesson), id: "x", taughtBy: "u_sara", status: "suggested" as const, canAnswer: false, canChange: false };

  it("a teammate reads who was asked, and gets no buttons", () => {
    renderUI(<LessonCard lesson={{ ...base, text: "Be brief." }} threadId="t_sales" />);
    expect(screen.getByText(/^Sales Outbound asked Sara .*whether to always do it like this\.$/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("who may not teach it for everyone is told so instead of choosing", () => {
    renderUI(<LessonCard lesson={{ ...base, text: "Be brief.", taughtBy: "u_me", canAnswer: true, canTeachEveryone: false, forEveryone: true }} threadId="t_sales" />);
    expect(screen.getByText(/^Only in your own chats with Sales Outbound, not in groups\./)).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("what somebody keeps for their own chats stays theirs", () => {
    renderUI(<LessonCard lesson={{ ...base, status: "kept", text: "", forEveryone: false }} threadId="t_sales" />);
    expect(screen.getByText(/ keeps what Sales Outbound learned from this for their own chats\.$/)).toBeInTheDocument();
  });
});

describe("when a yes can't be done as it stands, on the API", () => {
  const api = withFakeApi();
  const at = "2026-12-20T09:00:00Z";
  const one = {
    id: "l1", botId: "b1", status: "suggested", text: "Offer at most 10% off.", signal: "edited", about: "Send an email", forEveryone: false, taughtBy: "u1", threadId: "t1",
    createdAt: at, answeredAt: null, changedBy: null, changedAt: null, didntStick: false, replaces: { everyone: [], own: [] }, canAnswer: true, canChange: true, canTeachEveryone: true,
  };
  const old = { ...one, id: "l0", status: "kept", text: "Sign as Zara.", canAnswer: false };
  const everyones = { ...old, id: "l9", text: "Be brief.", forEveryone: true };
  const IN_CHAT = "GET /api/v1/orgs/o1/lessons?threadId=t1";
  const ANSWER = "POST /api/v1/orgs/o1/lessons/l1/answer";
  const Card = () => {
    const shown = useLesson("l1");
    return shown ? <LessonCard lesson={shown} threadId="t1" /> : null;
  };

  it("the one it replaces was reworded meanwhile: the card shows its new words, and your next yes is to those", async () => {
    const against = (text: string) => ({ ...one, replaces: { everyone: [], own: [{ id: "l0", text, forEveryone: false }] } });
    await signInOnApi();
    api.routes[IN_CHAT] = { status: 200, body: [against("Offer 15%.")] };
    await actions.loadLessons("t1");
    const { user } = renderUI(<Card />);
    api.routes[ANSWER] = { status: 409, body: { detail: "The lesson this takes the place of has changed.", code: "lessons_changed" } };
    api.routes[IN_CHAT] = { status: 200, body: [against("Offer 20%.")] };
    await user.click(press("Yes, remember"));
    expect(await screen.findByText("Offer 20%.")).toBeInTheDocument();
    expect(screen.queryByText("Offer 15%.")).not.toBeInTheDocument();
    await waitFor(() => expect(press("Yes, remember")).toBeEnabled());
    await user.click(press("Yes, remember"));
    await waitFor(() => expect(api.sent.filter(({ key }) => key === ANSWER).map(({ body }) => (body as { replaces: unknown }).replaces)).toEqual([
      [{ id: "l0", text: "Offer 15%." }],
      [{ id: "l0", text: "Offer 20%." }],
    ]));
  });

  it("a teammate's card in a group catches up too, though only who taught it is told where that was", async () => {
    const gone = (text: string) => ({
      ...one, status: "removed", forEveryone: true, taughtBy: "u2", threadId: null, answeredAt: at, changedBy: "u2", changedAt: at, canAnswer: false,
      replaces: { everyone: [{ id: "l0", text, forEveryone: true }], own: [] },
    });
    await signInOnApi();
    api.routes[IN_CHAT] = { status: 200, body: [gone("Offer 15%.")] };
    const { user } = renderUI(<LessonPart part={{ type: "lesson", lessonId: "l1" }} threadId="t1" />);
    await user.click(await screen.findByRole("button", { name: /^Put it back for everyone/ }));
    expect(screen.getByText(/ and removes “Offer 15%\.”$/)).toBeInTheDocument();
    api.routes[ANSWER] = { status: 409, body: { detail: "The lesson this takes the place of has changed.", code: "lessons_changed" } };
    api.routes[IN_CHAT] = { status: 200, body: [gone("Offer 20%.")] };
    await user.click(press("Put it back for everyone"));
    expect(await screen.findByText(/ and removes “Offer 20%\.”$/)).toBeInTheDocument();
  });

  it("it asks what it can forget, and sends the yes again with that", async () => {
    await signInOnApi();
    api.routes[IN_CHAT] = { status: 200, body: [one] };
    api.routes["GET /api/v1/orgs/o1/bots/b1/lessons"] = { status: 200, body: { kept: [everyones, old], gone: [], room: { everyone: { lessons: 1, mostLessons: 12, characters: 9, mostCharacters: 1200 }, own: { lessons: 8, mostLessons: 8, characters: 90, mostCharacters: 800 } }, before: null, now: null } };
    api.routes[ANSWER] = { status: 409, body: { detail: "This bot has no room for another lesson. Choose one it can drop.", code: "lessons_full" } };
    await actions.loadLessons("t1");
    const { user } = renderUI(<Card />);
    await user.click(press("Yes, remember"));

    const room = within(await screen.findByRole("group", { name: "Scout has no room for another lesson for your own chats. What can it forget?" }));
    expect(room.getByText(/^Scout has no room/)).toHaveFocus();
    const choices = await room.findAllByRole("checkbox");
    expect(choices).toHaveLength(1); // everyone's has its own room
    expect(room.getByRole("button", { name: "Forget it and remember this" })).toBeDisabled();
    await user.click(room.getByRole("checkbox", { name: "Sign as Zara." }));

    api.routes[ANSWER] = { status: 200, body: { ...one, status: "kept", answeredAt: at, canAnswer: false } };
    await user.click(room.getByRole("button", { name: "Forget it and remember this" }));
    expect(await screen.findByText("Remembered. Scout works this way from its next task on, in your own chats.")).toHaveFocus();
    await waitFor(() => expect(api.sent.filter(({ key }) => key === ANSWER).map(({ body }) => body)).toEqual([
      { answer: "remember", text: "Offer at most 10% off.", forEveryone: false, replaces: [] },
      { answer: "remember", text: "Offer at most 10% off.", forEveryone: false, replaces: [], drop: ["l0"] },
    ]));
  });
});
