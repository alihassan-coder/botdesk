import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import type { Message } from "@/data/types";
import { RoutineFromOfferScreen } from "@/features/routines/create-routine-screen";
import { MessageItem } from "@/features/threads/message-item";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { FakeEventSource } from "@/test/fake-event-source";
import { renderUI } from "@/test/render";

/* The card where a bot offers to do by itself what you keep asking for (ADR 0065). */

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/routines/new" }));

const WORDS = "Sum up today's expenses and flag anything over $500.";
const card = (threadId = "t_expense", offerId = "o_expenses"): Message => ({
  id: "m51", threadId, author: { type: "system", id: "system" }, createdAt: "2026-11-11T22:21:00Z", status: "complete",
  parts: [{ type: "text", text: "Should I do this by myself from now on?" }, { type: "offer", offerId }],
});
const press = (name: string) => screen.getByRole("button", { name });
const offer = (id = "o_expenses") => state().offers.find((each) => each.id === id);

describe("in the demo", () => {
  beforeEach(() => {
    actions.reset();
    push.mockClear();
  });

  it("says what it noticed, the exact words, what it does without asking and what you have already", () => {
    renderUI(<MessageItem message={card()} isGroup={false} />);
    expect(screen.getByText(/^You asked this on .*, at about 10 PM\.$/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Should I do it by myself every weekday at 10 PM?" })).toBeInTheDocument();
    expect(screen.getByText(WORDS)).toBeInTheDocument();
    expect(screen.getByText(/These are the words it works from each time\. It asks you before it sends or changes anything/)).toBeInTheDocument();
    expect(screen.getByText("You already have a routine with Expense Manager: “Weekly expenses” (Fridays at 5 PM).")).toBeInTheDocument();
  });

  it("yes makes the routine from your words, says when it runs, and leads to it", async () => {
    const { user } = renderUI(<MessageItem message={card()} isGroup={false} />);
    await user.click(press("Yes"));
    expect(await screen.findByText("Expense Manager does this by itself now, every weekday at 10 PM.")).toHaveFocus();
    const routine = state().routines.find((each) => each.id === offer()?.routineId);
    expect(routine).toMatchObject({ botId: "b_expense", description: WORDS, cron: "0 22 * * 1-5", timezone: "Europe/London", enabled: true });
    expect(screen.getByRole("link", { name: "See your routines" })).toHaveAttribute("href", "/routines");
    expect(screen.queryByRole("button", { name: "Yes" })).not.toBeInTheDocument();
  });

  it("no thanks makes nothing, and can be taken back", async () => {
    const before = state().routines.length;
    const { user } = renderUI(<MessageItem message={card()} isGroup={false} />);
    await user.click(press("No thanks"));
    expect(await screen.findByText("Expense Manager waits for you to ask, and won't offer this again.")).toHaveFocus();
    expect(state().routines).toHaveLength(before);
    await user.click(press("Do it after all"));
    expect(await screen.findByText(/^Expense Manager does this by itself now/)).toBeInTheDocument();
  });

  it("change it first opens the routine form, filled in; saving it is the yes", async () => {
    const { unmount } = renderUI(<MessageItem message={card()} isGroup={false} />);
    expect(screen.getByRole("link", { name: "Change it first" })).toHaveAttribute("href", "/routines/new?offer=o_expenses&chat=t_expense");
    unmount();

    const { user } = renderUI(<RoutineFromOfferScreen offerId="o_expenses" threadId="t_expense" />);
    expect(screen.getByLabelText("What it does")).toHaveValue(WORDS);
    expect(screen.getByRole("combobox", { name: "Who runs it" })).toBeDisabled();
    expect(screen.getByLabelText("Time")).toHaveValue("22:00");
    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute("href", "/chat/t_expense");
    await user.clear(screen.getByLabelText("Name"));
    await user.type(screen.getByLabelText("Name"), "Evening expenses");
    await user.click(press("Save routine"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/chat/t_expense"));
    expect(offer()?.status).toBe("accepted");
    expect(state().routines.find((each) => each.id === offer()?.routineId)?.name).toBe("Evening expenses");
    expect(screen.getByText(/You already said yes to this/)).toBeInTheDocument();
  });

  it("goes with its bot", () => {
    renderUI(<MessageItem message={card("t_expense", "o_gone")} isGroup={false} />);
    expect(screen.queryByRole("group")).not.toBeInTheDocument();
  });
});

describe("on the API", () => {
  const api = withFakeApi();
  const at = "2026-12-18T04:06:00Z";
  const one = {
    id: "o1", botId: "b1", status: "open", name: "New emails", words: "Sum up my new emails", askedAt: ["2026-12-16T04:05:00Z", "2026-12-17T04:20:00Z", "2026-12-18T04:05:00Z"],
    cron: "0 9 * * 1-5", timezone: "Asia/Karachi", routineId: null, createdAt: at, answeredAt: null,
    securityLevel: "ask-before-acting", withoutAsking: [] as string[], teammates: [] as { name: string; withoutAsking: string[] }[], otherTeammates: false,
    computerAgent: null as string | null,
  };
  const yes = { ...one, status: "accepted", routineId: "r1", answeredAt: at };
  const routine = {
    id: "r1", botId: "b1", createdBy: "u1", name: "New emails", instructions: one.words, cron: one.cron, timezone: one.timezone, enabled: true, securityLevel: null,
    disabledReason: null, lastRunAt: null, nextRunAt: "2026-12-21T04:00:00Z", lastResult: null, createdAt: at,
  };
  const IN_CHAT = "GET /api/v1/orgs/o1/offers?threadId=t1";
  const ANSWER = "POST /api/v1/orgs/o1/offers/o1/answer";
  const sent = (key: string) => api.sent.filter((request) => request.key === key);

  beforeEach(async () => {
    await signInOnApi();
    api.routes[IN_CHAT] = { status: 200, body: [one] };
  });

  it("asks for its offer, and a yes sends just that", async () => {
    api.routes[ANSWER] = { status: 200, body: yes };
    api.routes["GET /api/v1/orgs/o1/routines"] = { status: 200, body: [routine] };
    const { user } = renderUI(<MessageItem message={card("t1", "o1")} isGroup={false} />);
    await user.click(await screen.findByRole("button", { name: "Yes" }));
    expect(await screen.findByText("Scout does this by itself now, every weekday at 9 AM.")).toHaveFocus();
    expect(sent(ANSWER).map((request) => request.body)).toEqual([{ answer: "yes" }]);
    expect(sent(IN_CHAT)).toHaveLength(1);
  });

  it("says what the API says it does without asking, and names your own routines with this bot only", async () => {
    const teammates = [{ name: "Sales", withoutAsking: ["Post in Slack"] }];
    const more = { withoutAsking: ["Send an email (sales@acme.dev)"], teammates, otherTeammates: true, computerAgent: "claude-code" };
    api.routes[IN_CHAT] = { status: 200, body: [{ ...one, ...more }] };
    const others = [{ ...routine, id: "r2", name: "Sara's", createdBy: "u2" }, { ...routine, id: "r3", name: "Another bot's", botId: "b2" }];
    api.routes["GET /api/v1/orgs/o1/routines"] = { status: 200, body: [{ ...routine, name: "Mail digest", cron: "0 8 * * *" }, ...others] };
    await actions.refreshRoutines();
    renderUI(<MessageItem message={card("t1", "o1")} isGroup={false} />);
    const says = await screen.findByText(/It does this without asking: Send an email \(sales@acme\.dev\)\. .* It works through Claude Code on your computer/);
    expect(says).toHaveTextContent(/Its teammate Sales does this without asking: Post in Slack\. Any other teammate it asks follows its own rules/);
    expect(await screen.findByText("You already have a routine with Scout: “Mail digest” (every day at 8 AM).")).toBeInTheDocument();
  });

  it("the same routine made by hand meanwhile: it says so on the card, which stays open", async () => {
    const detail = "You already have a routine for this: “My mails”. Nothing new was made.";
    api.routes[ANSWER] = { status: 409, body: { detail, code: "offer_done_already" } };
    const { user } = renderUI(<MessageItem message={card("t1", "o1")} isGroup={false} />);
    await user.click(await screen.findByRole("button", { name: "Yes" }));
    expect(await screen.findByText(detail)).toBeInTheDocument();
    expect(press("Yes")).toBeEnabled();
  });

  it("no thanks, when you said yes on your phone: the card shows that", async () => {
    api.routes[ANSWER] = { status: 409, body: { detail: "You already said yes to this. Its routine is under Routines." } };
    const { user } = renderUI(<MessageItem message={card("t1", "o1")} isGroup={false} />);
    const no = await screen.findByRole("button", { name: "No thanks" });
    api.routes[IN_CHAT] = { status: 200, body: [yes] };
    await user.click(no);
    expect(await screen.findByText("Scout does this by itself now.")).toBeInTheDocument();
    expect(screen.queryByText(/You already said yes/)).not.toBeInTheDocument();
  });

  it("changed first: the routine goes along with the yes", async () => {
    api.routes[ANSWER] = { status: 200, body: yes };
    const { user } = renderUI(<RoutineFromOfferScreen offerId="o1" threadId="t1" />);
    await user.type(await screen.findByLabelText("What to do"), ", in German");
    await user.click(press("Save routine"));
    await waitFor(() => expect(sent(ANSWER).map((request) => request.body)).toEqual([
      { answer: "yes", routine: { botId: "b1", name: "New emails", instructions: "Sum up my new emails, in German", enabled: true, cron: "0 9 * * 1-5", timezone: "Asia/Karachi" } },
    ]));
  });

  it("somebody else's, or gone with its bot: no card, and the form says so", async () => {
    api.routes[IN_CHAT] = { status: 200, body: [] };
    const { unmount } = renderUI(<MessageItem message={card("t1", "o1")} isGroup={false} />);
    await waitFor(() => expect(screen.queryByLabelText("Loading what the bot offers")).not.toBeInTheDocument());
    unmount();
    renderUI(<RoutineFromOfferScreen offerId="o1" threadId="t1" />);
    expect(await screen.findByText("This offer isn't there any more.")).toBeInTheDocument();
  });

  it("answered on another device: the chat's event brings the answer and its routine", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    api.routes["GET /api/v1/orgs/o1/threads/t1/runs"] = { status: 200, body: { runs: [], replayFrom: 4 } };
    api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [] };
    const close = actions.openThread("t1");
    await vi.waitFor(() => expect(FakeEventSource.last).toBeDefined());
    await actions.loadOffers("t1");
    api.routes[IN_CHAT] = { status: 200, body: [yes] };
    api.routes["GET /api/v1/orgs/o1/routines"] = { status: 200, body: [routine] };
    FakeEventSource.last?.emit("offer_updated", { id: 9, threadId: "t1", data: { offerId: "o1", botId: "b1" } });
    await vi.waitFor(() => expect(offer("o1")?.status).toBe("accepted"));
    await vi.waitFor(() => expect(state().routines.map((each) => each.id)).toEqual(["r1"]));
    close();
  });
});
