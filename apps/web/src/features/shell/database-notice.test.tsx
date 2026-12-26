import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import { apiMe, signInOnApi, withFakeApi } from "@/test/fake-api";
import { DatabaseNotice } from "./database-notice";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));

const AWAY = { status: 503, body: { detail: "BotDesk's database isn't answering right now. Try again in a minute.", code: "database_unavailable" } };
const ME = "GET /api/v1/auth/me";
const CHATS = "GET /api/v1/orgs/o1/threads";

describe("a server whose database doesn't answer", () => {
  const api = withFakeApi();
  beforeEach(() => {
    replace.mockClear();
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  afterEach(async () => {
    vi.useRealTimers();
    await actions.signOut();
  });

  it("is said on the page you're on, and stops being said once it answers again", async () => {
    await signInOnApi();
    render(<DatabaseNotice />);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();

    api.routes[CHATS] = AWAY;
    await act(() => actions.refreshChats());
    expect(screen.getByRole("status")).toHaveTextContent("BotDesk's database isn't answering. What you saved before is safe.");

    api.routes[ME] = { status: 200, body: apiMe }; // nothing else on this page asks: it asks by itself
    await act(() => vi.advanceTimersByTimeAsync(15_000));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("other trouble isn't blamed on the database", async () => {
    await signInOnApi();
    api.routes[CHATS] = { status: 503, body: { detail: "Bad gateway" } };
    await actions.refreshChats();
    expect(state().databaseAway).toBe(false);
  });

  it("doesn't sign you out when the page loads meanwhile: it says so, and lets you in when it's back", async () => {
    await signInOnApi();
    await actions.signOut();
    vi.resetModules(); // a new page load: nobody knows yet whether you're signed in
    const store = await import("@/data/store");
    const { AuthGate: Gate } = await import("./auth-gate");
    api.routes[ME] = AWAY;
    render(<Gate><p>The page</p></Gate>);
    await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("BotDesk's database isn't answering."));
    expect(screen.getByRole("status")).toHaveTextContent("What you saved before is safe.");
    expect(replace).not.toHaveBeenCalled();

    api.routes[ME] = { status: 200, body: apiMe };
    await act(() => vi.advanceTimersByTimeAsync(15_000));
    await vi.waitFor(() => expect(store.getStoreSnapshot().authStatus).toBe("signed-in"));
    expect(screen.getByText("The page")).toBeVisible();
    await store.actions.signOut();
  });

  it("someone who isn't signed in still goes to sign in", async () => {
    vi.resetModules();
    const { AuthGate: Gate } = await import("./auth-gate");
    api.routes[ME] = { status: 401, body: { detail: "Sign in to continue." } };
    render(<Gate><p>The page</p></Gate>);
    await vi.waitFor(() => expect(replace).toHaveBeenCalled());
  });
});
