import { act, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as store from "@/data/store";
import { apiMe, apiOrg, signInOnApi, withFakeApi } from "@/test/fake-api";
import { FakeEventSource } from "@/test/fake-event-source";
import { renderUI } from "@/test/render";
import { ReceiptPart } from "./receipt-part";

/* The question under a receipt (ADR 0041), in a chat on the API where nobody has answered it yet. */

const QUESTION = "Let GPT check your bots' work?";
const receipt = (offer: Record<string, string> | null) => ({ type: "receipt", checker: null, note: null, disagreement: false, rows: [], offer });
const OFFER = receipt({ reader: "openai", name: "GPT", company: "OpenAI" });
const reply = (id: string, minute: number, part = OFFER) => ({
  id, threadId: "t1", author: { type: "bot", id: "b1" }, parts: [{ type: "text", text: id }, part], status: "complete",
  createdAt: `2026-12-22T10:0${minute}:00Z`,
});

function Chat() {
  return (
    <ul>
      {store.useThreadMessages("t1").map((message) => (
        <li key={message.id} aria-label={message.id}>
          {message.parts.map((part) => part.type === "receipt" && <ReceiptPart key="receipt" part={part} message={message} />)}
        </li>
      ))}
    </ul>
  );
}

const api = withFakeApi();

async function openChat({ role = "owner", checkersAnswered = false } = {}) {
  api.routes["POST /api/v1/auth/sign-in"] = { status: 200, body: { ...apiMe, organizations: [{ ...apiOrg, role, checkersAnswered }] } };
  api.routes["GET /api/v1/orgs/o1/members"] = { status: 200, body: [{ ...apiMe.user, role }] };
  api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [reply("first", 1), reply("second", 2), reply("third", 3, receipt(null))] };
  await signInOnApi();
  store.actions.openThread("t1");
  await waitFor(() => expect(store.getStoreSnapshot().threadLoads.t1?.status).toBe("ready"));
  return renderUI(<Chat />);
}

const asksUnder = () => screen.getAllByRole("listitem").filter((item) => within(item).queryByRole("group", { name: QUESTION })).map((item) => item.getAttribute("aria-label"));

describe("MayTheyCheck", () => {
  beforeEach(() => void vi.stubGlobal("EventSource", FakeEventSource));

  it("asks by the company's name and says everything it will read", async () => {
    await openChat();
    const question = screen.getByRole("group", { name: QUESTION });
    expect(question).toHaveTextContent("Let GPT (OpenAI) check your bots' work?");
    expect(question).toHaveTextContent(
      "It will read what was asked and the chat before it, the bot's instructions, what the bot read, did and answered, and what it asks you to approve.",
    );
  });

  it("asks once, under the newest reply that could have been checked", async () => {
    await openChat();
    expect(asksUnder()).toEqual(["second"]);
    act(() => FakeEventSource.last!.emit("message_saved", { data: { message: reply("fourth", 4) } }));
    expect(asksUnder()).toEqual(["fourth"]);
  });

  it.each([
    ["Yes, let it check", true, "GPT checks from the next answer on. You can change that in Settings, Models & keys."],
    ["No", false, "GPT won't check. You can change that in Settings, Models & keys."],
  ])("%s: the answer takes the question's place, and the focus", async (button, allowed, says) => {
    api.routes["POST /api/v1/orgs/o1/checkers"] = { status: 200, body: { answered: true, checkers: [] } };
    const { user } = await openChat();
    await user.click(screen.getByRole("button", { name: button }));
    expect(await screen.findByText(says)).toHaveFocus();
    expect(asksUnder()).toEqual([]);
    expect(api.sent.filter((request) => request.key.startsWith("POST /api/v1/orgs/o1/checkers"))).toEqual([
      { key: "POST /api/v1/orgs/o1/checkers", body: { reader: "openai", allowed } },
    ]);
  });

  it("isn't shown to members, or once anyone has answered", async () => {
    const { unmount } = await openChat({ role: "member" });
    expect(asksUnder()).toEqual([]);
    unmount();
    await openChat({ checkersAnswered: true });
    expect(asksUnder()).toEqual([]);
  });
});

describe("answerChecker", () => {
  beforeEach(() => {
    vi.unstubAllEnvs(); // the demo
    store.actions.reset();
  });
  afterEach(() => vi.restoreAllMocks());

  it("changes one company and leaves the others", async () => {
    await store.actions.answerChecker("google", true);
    await waitFor(() => expect(store.getStoreSnapshot().checkers.checkers?.map((checker) => [checker.reader, checker.allowed])).toEqual([["openai", true], ["google", true]]));
    expect(store.getStoreSnapshot().org.checkersAnswered).toBe(true);
  });
});
