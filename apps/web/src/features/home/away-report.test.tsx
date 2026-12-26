import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import type { ApiApproval, ApiAwayItem } from "@/data/api/types";
import { emptyAwayReport, minutesAgo, type AwayChange } from "@/test/away";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { AwayReport } from "./away-report";
import { SEEN_AFTER_MS } from "./use-seen";
import { SETTLE_MS } from "./use-settling";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/home" }));

const job = (id: string, change: Partial<ApiAwayItem> = {}): ApiAwayItem => ({
  id, outcome: "done", source: "you", title: `Job ${id}`, botId: "b1", helperBotIds: [], threadId: "t1", at: minutesAgo(90),
  actions: [{ text: "Sent 3 emails", count: 3, looked: false, savedFiles: false }],
  files: [], tasks: [], problems: [], reason: null, times: 1, repeat: null, ...change,
});

const waiting: ApiApproval = {
  id: "a1", runId: "r9", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "demo.send_email", title: "Send an email",
  summary: "Send an email to sara@acme.dev: Launch", riskClass: "external-send", reason: "", tainted: false, args: {}, finalArgs: null,
  argsSchema: null, preview: [], status: "pending", requestedAt: minutesAgo(60), expiresAt: minutesAgo(-600), decidedAt: null, decidedBy: null,
};

const card = () => screen.findByRole("region", { name: /^While you were away/ });
const rowOf = (link: HTMLElement) => within(link.closest("li")!);

describe("While you were away (demo)", () => {
  it("shows the headline, what needs you, what was done with proof, what failed and what's next", async () => {
    renderUI(<AwayReport />);
    const region = within(await card());
    expect(region.getByRole("heading", { level: 2 })).toHaveTextContent("While you were away: 4 done, 1 answered, 1 didn't work, 6 need you");
    for (const group of ["Needs you", "Done", "Didn't work", "Answered", "Next up today"]) expect(region.getByRole("region", { name: group })).toBeInTheDocument();
    const triage = rowOf(region.getByRole("link", { name: "Morning triage" }));
    expect(within(triage.getByRole("list", { name: "What it did" })).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      expect.stringMatching(/^Saved inbox-this-week\.md/), "Archived 41 emails", expect.stringMatching(/^Drafted 6 emails/),
    ]);
    expect(region.getByText("The staging login expired, so it couldn't get in.")).toBeInTheDocument();
    expect(region.queryByRole("switch")).not.toBeInTheDocument(); // the demo sends no email
  });

  it("undoes what a bot did, there and then", async () => {
    const { user } = renderUI(<AwayReport />);
    const region = within(await card());
    await user.click(region.getByRole("button", { name: "Undo all 6: Drafted 6 emails" }));
    expect(await region.findByText(/^Undone by you/)).toBeInTheDocument();
    expect(region.queryByRole("button", { name: /Drafted 6 emails/ })).not.toBeInTheDocument();
    expect(region.getByRole("button", { name: "Undo: Saved inbox-this-week.md" })).toBeInTheDocument();
  });

  it("asks before a file the bot made goes away", async () => {
    const { user } = renderUI(<AwayReport />);
    const region = within(await card());
    await user.click(region.getByRole("button", { name: "Undo: Saved inbox-this-week.md" }));
    await user.click(within(screen.getByRole("alertdialog", { name: "Remove inbox-this-week.md?" })).getByRole("button", { name: "Remove" }));
    expect(await region.findByText(/^Undone by you/)).toHaveFocus();
    expect(region.queryByRole("button", { name: "Undo: Saved inbox-this-week.md" })).not.toBeInTheDocument();
  });

  it("Got it leaves what still needs you, and nothing else", async () => {
    const { user } = renderUI(<AwayReport />);
    await user.click(within(await card()).getByRole("button", { name: "Got it" }));
    expect(await card()).toHaveAccessibleName("While you were away: 6 need you");
    expect(screen.queryByText("Morning triage")).not.toBeInTheDocument();
  });
});

describe("While you were away, on a reload", () => {
  const api = withFakeApi();

  it("loads once the session is back: Home is there before it", async () => {
    api.routes["GET /api/v1/orgs/o1/away"] = { status: 200, body: emptyAwayReport({ done: [job("1")] }) };
    renderUI(<AwayReport compact />);
    await act(signInOnApi);
    expect(await card()).toHaveAccessibleName("While you were away: 1 done");
  });
});

describe("While you were away, a long line", () => {
  const api = withFakeApi();

  it("offers the rest once the first hundred are undone", async () => {
    const ids = Array.from({ length: 100 }, (_, n) => `x${n}`);
    const labels = (change: object) => job("1", { actions: [{ text: "Labelled 150 emails", count: 150, looked: false, savedFiles: false, ...change }] });
    const by = { id: "u1", name: "Ali" }, at = minutesAgo(0);
    api.routes["GET /api/v1/orgs/o1/away"] = { status: 200, body: emptyAwayReport({ done: [labels({ undo: { actionIds: ids } })] }) };
    api.routes["POST /api/v1/orgs/o1/actions/undo"] = { status: 200, body: { by, at, results: ids.map((actionId) => ({ actionId, state: "undone", detail: null })) } };
    await signInOnApi();
    const { user } = renderUI(<AwayReport />);
    const first = await screen.findByRole("button", { name: "Undo all 100: Labelled 150 emails" });
    const rest = Array.from({ length: 50 }, (_, n) => `y${n}`);
    api.routes["GET /api/v1/orgs/o1/away"] = { status: 200, body: emptyAwayReport({ done: [labels({ undo: { actionIds: rest }, undone: { count: 100, by, at, detail: null } })] }) };
    await user.click(first);
    expect(await screen.findByRole("button", { name: "Undo all 50: Labelled 150 emails" })).toBeInTheDocument();
  });
});

describe("While you were away (API)", () => {
  const api = withFakeApi();
  const answer = (change: AwayChange = {}) => {
    const body = emptyAwayReport(change);
    api.routes["GET /api/v1/orgs/o1/away"] = { status: 200, body };
    return body;
  };

  beforeEach(async () => {
    answer();
    await signInOnApi();
  });

  it("is one calm line when nothing happened", async () => {
    renderUI(<AwayReport />);
    expect(await screen.findByText("All quiet: nothing new in the 8 hours since you were last here.")).toBeInTheDocument();
  });

  it("shows nothing on a first visit with nothing to tell", async () => {
    answer({ firstVisit: true });
    renderUI(<AwayReport />);
    await waitFor(() => expect(state().away.status).toBe("ready"));
    expect(screen.queryByText(/All quiet/)).not.toBeInTheDocument();
    expect(screen.queryByRole("region")).not.toBeInTheDocument();
  });

  it("starts folded when there were only answers, which have their own heading and claim nothing", async () => {
    answer({ done: [job("1", { outcome: "answered", actions: [], title: "What's new?" })] });
    const { user } = renderUI(<AwayReport />);
    const region = within(await card());
    expect(region.getByRole("heading", { level: 2 })).toHaveTextContent("1 answered");
    expect(region.queryByText("What's new?")).not.toBeInTheDocument();
    await user.click(region.getByRole("button", { name: "Show the details" }));
    expect(region.queryByRole("region", { name: "Done" })).not.toBeInTheDocument();
    expect(within(region.getByRole("region", { name: "Answered" })).getByText("What's new?")).toBeInTheDocument();
    const row = rowOf(region.getByRole("link", { name: "What's new?" }));
    expect(row.queryByRole("list", { name: "What it did" })).not.toBeInTheDocument();
  });

  it("links a job to its chat and its files, says what it handed on, and keeps what was only read apart", async () => {
    answer({
      done: [
        job("1", {
          title: "Prepare the launch",
          actions: [
            { text: "Saved plan.md", count: 1, looked: false, savedFiles: true },
            { text: "Read web pages", count: 4, looked: true, savedFiles: false },
          ],
          files: [{ id: "f1", botId: "b1", path: "launch/plan.md" }],
          tasks: [{ id: "k1", botId: null, botName: "Writer", task: "Write the post", status: "failed" }],
        }),
      ],
    });
    renderUI(<AwayReport />);
    const region = within(await card());
    expect(region.getByRole("link", { name: "Prepare the launch" })).toHaveAttribute("href", "/chat/t1");
    expect(region.getByRole("link", { name: "plan.md" })).toHaveAttribute("href", expect.stringContaining("/orgs/o1/files/f1"));
    expect(region.getByText("Handed to Writer: Write the post (failed)")).toBeInTheDocument();
    expect(within(region.getByRole("list", { name: "What it did" })).queryByText("Read web pages")).not.toBeInTheDocument();
    expect(region.getByText("Read web pages")).toBeInTheDocument();
  });

  it("folds a long list and says what isn't listed", async () => {
    const body = answer({ done: Array.from({ length: 30 }, (_, at) => job(String(at))) });
    body.counts.done = 42;
    const { user } = renderUI(<AwayReport />);
    const region = within(await card());
    expect(region.getByRole("heading", { level: 2 })).toHaveTextContent("42 done");
    expect(region.getAllByRole("link", { name: /^Job/ })).toHaveLength(4);
    await user.click(region.getByRole("button", { name: "Show 26 more" }));
    expect(region.getAllByRole("link", { name: /^Job/ })).toHaveLength(30);
    expect(region.getByText("The newest 30 of 42. The rest are in their chats.")).toBeInTheDocument();
    await user.click(region.getByRole("button", { name: "Show less" }));
    expect(region.getAllByRole("link", { name: /^Job/ })).toHaveLength(4);
  });

  it("says what isn't listed in a short list too", async () => {
    const body = answer({ done: [job("1"), job("2")] });
    body.counts.done = 9;
    renderUI(<AwayReport />);
    expect(within(await card()).getByText("The newest 2 of 9. The rest are in their chats.")).toBeInTheDocument();
  });

  it("folds sooner on phones, so the chats stay within reach", async () => {
    answer({ done: Array.from({ length: 8 }, (_, at) => job(String(at))) });
    renderUI(<AwayReport compact />);
    expect(within(await card()).getByRole("button", { name: "Show 5 more" })).toBeInTheDocument();
  });

  it("an approval decided right here leaves the headline", async () => {
    answer({ done: [job("1")], approvals: [waiting] });
    api.routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = {
      status: 200, body: { ...waiting, status: "approved", decidedAt: minutesAgo(0), decidedBy: { id: "u1", name: "Zara" } },
    };
    const { user } = renderUI(<AwayReport />);
    expect(await card()).toHaveAccessibleName("While you were away: 1 done, 1 needs you");
    await user.click(within(screen.getByRole("group", { name: "Approval: Send an email" })).getByRole("button", { name: "Approve" }));
    await waitFor(async () => expect(await card()).toHaveAccessibleName("While you were away: 1 done"));
  });

  it("the card you just decided stays and says so, also when it was the only news", async () => {
    answer({ done: [job("1", { outcome: "answered", actions: [] })], approvals: [waiting] });
    api.routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = {
      status: 200, body: { ...waiting, status: "approved", decidedAt: minutesAgo(0), decidedBy: { id: "u1", name: "Zara" } },
    };
    const { user } = renderUI(<AwayReport />);
    const approval = await screen.findByRole("group", { name: "Approval: Send an email" });
    await user.click(within(approval).getByRole("button", { name: "Approve" }));
    // Only an answer is left, which starts folded: but not while you're here.
    await waitFor(async () => expect(await card()).toHaveAccessibleName("While you were away: 1 answered"));
    expect(approval).toBeInTheDocument();
    expect(approval).toBeVisible();
  });

  it("says what a job did before it failed, and what didn't happen", async () => {
    answer({
      done: [job("1", { problems: ["1 email wasn't sent"] })],
      failed: [
        job("2", { outcome: "failed", title: "Send the offers", reason: "The provider is down." }),
        job("3", { outcome: "failed", title: "Write to Sara", actions: [], problems: ["Nobody approved: Send an email"] }),
      ],
    });
    renderUI(<AwayReport />);
    const region = within(await card());
    const inRow = (name: string, list: string) => rowOf(region.getByRole("link", { name })).getByRole("list", { name: list });
    expect(inRow("Job 1", "What didn't happen")).toHaveTextContent("1 email wasn't sent");
    expect(rowOf(region.getByRole("link", { name: "Send the offers" })).getByText("The provider is down.")).toBeInTheDocument();
    expect(inRow("Send the offers", "What it did")).toHaveTextContent("Sent 3 emails");
    expect(inRow("Write to Sara", "What didn't happen")).toHaveTextContent("Nobody approved: Send an email");
  });

  it("holds its place while it loads, and a tap already on its way can't reach what appears", async () => {
    const { container } = renderUI(<AwayReport />);
    expect(screen.getByRole("status", { name: "Loading what happened while you were away" })).toBeInTheDocument();
    answer({ approvals: [waiting] });
    await actions.loadAway({ force: true });
    await card();
    expect(screen.queryByRole("status", { name: /^Loading/ })).not.toBeInTheDocument();
    expect(container.querySelector("[inert]")).toContainElement(await card());
    await waitFor(() => expect(container.querySelector("[inert]")).toBeNull(), { timeout: SETTLE_MS + 1000 });
  });

  it("nor can it when news comes in later, above chats you were about to tap", async () => {
    const { container } = renderUI(<AwayReport />);
    await screen.findByText(/^All quiet/);
    expect(container.querySelector("[inert]")).toBeNull();
    answer({ approvals: [waiting] });
    await act(() => actions.loadAway({ force: true }));
    expect(container.querySelector("[inert]")).toContainElement(await card());
    await waitFor(() => expect(container.querySelector("[inert]")).toBeNull(), { timeout: SETTLE_MS + 1000 });
  });

  it("on a first visit too, the card you just decided stays", async () => {
    answer({ firstVisit: true, approvals: [waiting] });
    api.routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = {
      status: 200, body: { ...waiting, status: "denied", decidedAt: minutesAgo(0), decidedBy: { id: "u1", name: "Zara" } },
    };
    const { user } = renderUI(<AwayReport />);
    const approval = await screen.findByRole("group", { name: "Approval: Send an email" });
    await user.click(within(approval).getByRole("button", { name: "Deny" }));
    await user.click(within(approval).getByRole("button", { name: "Deny" })); // what was wrong is optional
    expect(await screen.findByRole("region", { name: "You're all caught up." })).toContainElement(approval);
  });

  it("looks again when you come back to the window, or something new waits for you", async () => {
    answer({ done: [job("1")] });
    renderUI(<AwayReport />);
    expect(await card()).toHaveAccessibleName("While you were away: 1 done");
    const asked = () => api.sent.filter((s) => s.key === "GET /api/v1/orgs/o1/away").length;
    const before = asked();
    answer({ done: [job("1")], approvals: [{ ...waiting, requestedAt: minutesAgo(-1) }] });
    api.routes["GET /api/v1/orgs/o1/approvals?status=pending"] = { status: 200, body: [{ ...waiting, requestedAt: minutesAgo(-1) }] };
    await act(() => actions.loadApprovals());
    await waitFor(async () => expect(await card()).toHaveAccessibleName("While you were away: 1 done, 1 needs you"));
    expect(asked()).toBeGreaterThan(before);
  });

  it("a half-done action is answered right here, and the report catches up", async () => {
    answer({ checks: [{ runId: "r5", botId: "b1", threadId: "t1", reason: "It stopped while sending." }] });
    api.routes["POST /api/v1/orgs/o1/runs/r5/resolve"] = { status: 200, body: {} };
    const { user } = renderUI(<AwayReport />);
    const region = within(await card());
    expect(region.getByText("It stopped while sending.")).toBeInTheDocument();
    answer();
    await user.click(region.getByRole("button", { name: "It wasn't done" }));
    expect(await screen.findByText(/^All quiet/)).toBeInTheDocument();
    expect(api.sent.find((s) => s.key.endsWith("/runs/r5/resolve"))?.body).toEqual({ outcome: "not_done" });
  });

  it("a check someone answered elsewhere goes away, even though this answer is refused", async () => {
    answer({ checks: [{ runId: "r5", botId: "b1", threadId: "t1", reason: "It stopped while sending." }] });
    api.routes["POST /api/v1/orgs/o1/runs/r5/resolve"] = { status: 409, body: { detail: "This was answered already." } };
    const { user } = renderUI(<AwayReport />);
    const done = within(await card()).getByRole("button", { name: "It was done" });
    answer();
    await user.click(done);
    expect(await screen.findByText(/^All quiet/)).toBeInTheDocument();
  });

  it("says why something failed or a routine didn't start", async () => {
    answer({
      failed: [
        job("1", { outcome: "failed", title: "Post the update", actions: [], reason: "The provider is down." }),
        job("2", { outcome: "skipped", title: "Digest", source: "routine", threadId: null, botId: null, actions: [], reason: "The bot reached its budget.", times: 3 }),
      ],
    });
    renderUI(<AwayReport />);
    const region = within(await card());
    expect(region.getByRole("link", { name: "Post the update" })).toHaveAttribute("href", "/chat/t1");
    expect(region.getByText("The provider is down.")).toBeInTheDocument();
    expect(region.getByRole("link", { name: "Digest" })).toHaveAttribute("href", "/routines");
    expect(region.getByText("Didn't start 3 times: The bot reached its budget.")).toBeInTheDocument();
  });

  it("Make this a routine opens the new-routine form, filled in", async () => {
    answer({ done: [job("1", { repeat: { botId: "b1", name: "Check status", instructions: "Check a & b" } }), job("2")] });
    renderUI(<AwayReport />);
    const links = within(await card()).getAllByRole("link", { name: "Make this a routine" });
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", "/routines/new?botId=b1&name=Check+status&instructions=Check+a+%26+b");
  });

  it("offers the daily email only when the server can send it, at 8 on your own clock", async () => {
    answer({ done: [job("1")], dailyEmail: { available: true, minute: null, confirmed: false } });
    const minute = (8 * 60 + new Date().getTimezoneOffset() + 24 * 60) % (24 * 60);
    api.routes["PUT /api/v1/orgs/o1/away/email"] = { status: 200, body: { available: true, minute, confirmed: false } };
    const { user } = renderUI(<AwayReport />);
    await user.click(within(await card()).getByRole("switch", { name: "Email me this every day at 08:00" }));
    expect(api.sent.find((s) => s.key.startsWith("PUT"))?.body).toEqual({ minute });
    expect(await screen.findByRole("link", { name: "Change" })).toHaveAttribute("href", "/settings/notifications");
    expect(screen.getByRole("switch")).toBeChecked();
    expect(screen.getByText(/^Check your inbox: we sent a link to .+\. Your daily email starts once you open it\.$/)).toBeInTheDocument();
  });

  it("can be tried again when it doesn't load", async () => {
    delete api.routes["GET /api/v1/orgs/o1/away"];
    const { user } = renderUI(<AwayReport />);
    expect(await screen.findByText(/Couldn't load what happened while you were away/)).toBeInTheDocument();
    answer({ done: [job("1")] });
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await card()).toHaveAccessibleName("While you were away: 1 done");
  });

  it("Got it tells the API; refused, the report stays", async () => {
    const news = answer({ done: [job("1")] });
    const { user } = renderUI(<AwayReport />);
    await user.click(within(await card()).getByRole("button", { name: "Got it" }));
    expect(await card()).toHaveAccessibleName("While you were away: 1 done"); // 404 here

    api.routes["POST /api/v1/orgs/o1/away/seen"] = { status: 204 };
    await user.click(within(await card()).getByRole("button", { name: "Got it" }));
    expect(await screen.findByText("You're all caught up.")).toBeInTheDocument();
    expect(api.sent.at(-1)?.body).toEqual({ until: news.until, done: true });
  });

  it("counts as seen only after a few seconds on screen", async () => {
    const watching: ((entries: Pick<IntersectionObserverEntry, "isIntersecting">[]) => void)[] = [];
    vi.stubGlobal(
      "IntersectionObserver",
      class {
        constructor(tell: (typeof watching)[number]) {
          watching.push(tell);
        }
        observe() {}
        disconnect() {}
      },
    );
    const onScreen = (isIntersecting: boolean) => act(() => watching.forEach((tell) => tell([{ isIntersecting }])));
    api.routes["POST /api/v1/orgs/o1/away/seen"] = { status: 204 };
    const news = answer({ done: [job("1")] });
    await actions.loadAway({ force: true });
    vi.useFakeTimers();
    renderUI(<AwayReport />);
    const seen = () => api.sent.filter((s) => s.key.endsWith("/away/seen")).map((s) => s.body);

    onScreen(true);
    await act(() => vi.advanceTimersByTimeAsync(SEEN_AFTER_MS - 100));
    onScreen(false); // scrolled away, or the version of Home this screen size hides
    await act(() => vi.advanceTimersByTimeAsync(SEEN_AFTER_MS));
    expect(seen()).toEqual([]);

    onScreen(true);
    await act(() => vi.advanceTimersByTimeAsync(SEEN_AFTER_MS));
    expect(seen()).toEqual([{ until: news.until, done: false }]);
  });
});
