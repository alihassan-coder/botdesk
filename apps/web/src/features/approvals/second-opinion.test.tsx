import { act, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { FakeEventSource } from "@/test/fake-event-source";
import { renderUI } from "@/test/render";
import { ApprovalCard } from "./approval-card";
import { SecondOpinion } from "./second-opinion";

const OPINION = { checker: "GPT", sentence: "the request says “on Thursday”, but this says “It's on Friday”" };
const SAYS = "Second opinion from GPT: the request says “on Thursday”, but this says “It's on Friday”.";

describe("SecondOpinion", () => {
  it("says what looks wrong and who found it", () => {
    renderUI(<SecondOpinion opinion={OPINION} />);
    expect(screen.getByText("Second opinion from GPT:").parentElement).toHaveTextContent(SAYS);
  });

  it("shows nothing at all without a finding", () => {
    const { container } = renderUI(<SecondOpinion opinion={undefined} />);
    expect(container).toHaveTextContent("");
  });
});

describe("a second opinion that arrives while the card is open", () => {
  const api = withFakeApi();
  const APPROVALS = "GET /api/v1/orgs/o1/approvals?status=all&limit=30";
  const approval = {
    id: "a1", runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "gmail.send_email",
    title: "Send an email", summary: "Send an email to sara@acme.dev", riskClass: "external-send",
    reason: "level=Ask before acting · risk=external-send · tainted=no → ask", tainted: false,
    args: { body: "It's on Friday." }, finalArgs: null,
    argsSchema: { type: "object", required: ["body"], properties: { body: { type: "string", title: "Body" } } },
    preview: [{ label: "Body", value: "It's on Friday." }], status: "pending",
    requestedAt: "2026-12-01T09:00:01Z", expiresAt: "2099-12-04T09:00:01Z", decidedAt: null, decidedBy: null,
  };
  const record = { approvedInARow: 0, approvedByYou: false, last: { status: "denied", note: "last year's pricing sheet", decidedBy: { id: "u1", name: "Zara" }, decidedAt: "2026-11-30T09:00:00Z" } };
  const arrives = () =>
    act(() => FakeEventSource.last!.emit("approval_opinion", { runId: "r1", data: { approval: { ...approval, secondOpinion: OPINION } } }));

  beforeEach(async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    api.routes[APPROVALS] = { status: 200, body: [{ ...approval, record }] };
    api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [] };
    await signInOnApi();
    await actions.loadApprovals();
    actions.openThread("t1");
    await waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
  });

  it("shows at once, in a live region that was there before, and keeps what you decided last time", () => {
    const { container } = renderUI(<ApprovalCard approvalId="a1" />);
    expect(container).not.toHaveTextContent("Second opinion");
    const asked = api.sent.length;
    arrives();
    const warning = screen.getByText("Second opinion from GPT:").parentElement!;
    expect(warning).toHaveTextContent(SAYS);
    expect(warning.closest("[aria-live=polite]")).toBeInTheDocument();
    expect(container).toHaveTextContent("last year's pricing sheet"); // events leave the record out
    expect(api.sent).toHaveLength(asked); // from the event itself, not from asking the API again
  });

  it("shows while you edit too, and leaves your changes alone", async () => {
    const { user } = renderUI(<ApprovalCard approvalId="a1" />);
    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.type(screen.getByLabelText(/Body/), " Sorry!");
    arrives();
    expect(screen.getByText("Second opinion from GPT:")).toBeInTheDocument();
    expect(screen.getByLabelText(/Body/)).toHaveValue("It's on Friday. Sorry!");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText("Second opinion from GPT:")).toBeInTheDocument();
  });
});
