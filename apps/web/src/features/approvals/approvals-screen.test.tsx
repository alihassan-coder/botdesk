import { act, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { actions, APPROVALS_PAGE_SIZE } from "@/data/store";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { ApprovalsScreen } from "./approvals-screen";

afterEach(() => vi.restoreAllMocks());

describe("ApprovalsScreen", () => {
  it("a failed load says so with Try again, instead of looking all caught up", async () => {
    const load = vi.spyOn(actions, "loadApprovals").mockResolvedValue({ ok: false, error: "Can't reach botdesk right now." });
    await act(() => actions.signIn("ali@acme.dev", "botdesk123"));
    const { user } = renderUI(<ApprovalsScreen />);

    expect(await screen.findByText("Couldn't load approvals")).toBeInTheDocument();
    expect(screen.getByText("Can't reach botdesk right now.")).toBeInTheDocument();
    expect(screen.queryByText("You're all caught up")).not.toBeInTheDocument();

    load.mockResolvedValue({ ok: true });
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(load).toHaveBeenCalledTimes(2);
    expect(await screen.findByRole("article", { name: "Decline vendor demo (Initech)" })).toBeInTheDocument();
  });
});

describe("ApprovalsScreen's Decided history, on the API", () => {
  const api = withFakeApi();
  const decided = (i: number) => ({
    id: `d${String(i).padStart(2, "0")}`, runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: `x${i}`, tool: "demo.send_email",
    title: `Send email ${i}`, summary: `Send email ${i}`, riskClass: "external-send", reason: "", tainted: false,
    args: { to: "sara@acme.dev" }, finalArgs: null, argsSchema: null, preview: [], status: "approved",
    requestedAt: new Date(Date.UTC(2026, 10, 29, 12, 0, 0) - i * 60_000).toISOString(),
    expiresAt: "2026-12-30T09:00:00Z", decidedAt: "2026-11-29T12:30:00Z", decidedBy: { id: "u1", name: "Zara" },
  });
  const pageOne = Array.from({ length: APPROVALS_PAGE_SIZE }, (_, i) => decided(i));
  const nextKey = () =>
    `GET /api/v1/orgs/o1/approvals?${new URLSearchParams({ status: "all", limit: String(APPROVALS_PAGE_SIZE), before: pageOne.at(-1)!.requestedAt, beforeId: pageOne.at(-1)!.id })}`;

  /** jsdom has no IntersectionObserver: this one reports only when a test says the end came near. */
  let nearEnd = () => {};
  class FakeObserver {
    constructor(readonly report: (entries: Pick<IntersectionObserverEntry, "isIntersecting">[]) => void) {}
    observe() {
      nearEnd = () => this.report([{ isIntersecting: true }]);
    }
    disconnect() {}
  }

  async function openDecided() {
    vi.stubGlobal("IntersectionObserver", FakeObserver);
    api.routes["GET /api/v1/orgs/o1/approvals?status=pending"] = { status: 200, body: [] };
    api.routes[`GET /api/v1/orgs/o1/approvals?status=all&limit=${APPROVALS_PAGE_SIZE}`] = { status: 200, body: pageOne };
    await signInOnApi();
    const rendered = renderUI(<ApprovalsScreen />);
    await rendered.user.click(await screen.findByRole("tab", { name: `Decided · ${APPROVALS_PAGE_SIZE}+` }));
    expect(screen.getAllByRole("article")).toHaveLength(APPROVALS_PAGE_SIZE);
    return rendered;
  }

  it("scrolling near the end brings the next page, until that's everything", async () => {
    await openDecided();
    api.routes[nextKey()] = { status: 200, body: [decided(30), decided(31)] };
    act(() => nearEnd());
    expect(await screen.findByRole("article", { name: "Send email 31" })).toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(APPROVALS_PAGE_SIZE + 2);
    expect(screen.getByText("That's everything.")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: `Decided · ${APPROVALS_PAGE_SIZE + 2}` })).toBeInTheDocument();
  });

  it("Load older does the same without scrolling, for a keyboard", async () => {
    const { user } = await openDecided();
    api.routes[nextKey()] = { status: 200, body: [decided(30)] };
    await user.click(screen.getByRole("button", { name: "Load older" }));
    expect(await screen.findByRole("article", { name: "Send email 30" })).toBeInTheDocument();
  });

  it("a page that fails says why, with Try again", async () => {
    const { user } = await openDecided();
    api.routes[nextKey()] = { status: 500, body: { detail: "The server had a problem." } };
    act(() => nearEnd());
    expect(await screen.findByRole("alert")).toHaveTextContent("The server had a problem.");

    api.routes[nextKey()] = { status: 200, body: [decided(30)] };
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("article", { name: "Send email 30" })).toBeInTheDocument();
  });
});
