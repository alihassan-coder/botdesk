import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { getStoreSnapshot } from "@/data/store";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { ApprovalScreen } from "./approval-screen";

const APPROVAL = "/api/v1/orgs/o1/approvals/a1";
const waiting = {
  id: "a1", botId: "b1", threadId: "t1", runId: "r1", toolExecutionId: "x1", tool: "demo.send_email", title: "Send an email",
  summary: "Tell Sara the numbers are in", riskClass: "external-send", reason: "", tainted: false, status: "pending",
  args: { to: "sara@acme.dev" }, finalArgs: null, argsSchema: null, preview: [{ label: "To", value: "sara@acme.dev" }],
  requestedAt: "2026-12-23T08:00:00Z", expiresAt: "2099-12-26T08:00:00Z", decidedAt: null, decidedBy: null,
};
const decided = (status: string, decidedBy: { id: string; name: string } | null) => ({
  ...waiting, status, decidedBy, decidedAt: "2026-12-23T08:05:00Z",
});
const SARA = { id: "u2", name: "Sara" };

describe("one approval, from a notification (API)", () => {
  const api = withFakeApi();
  beforeEach(signInOnApi);

  it("shows exactly what the bot wants to do, and approving is said here", async () => {
    api.routes[`GET ${APPROVAL}`] = { status: 200, body: waiting };
    const { user } = renderUI(<ApprovalScreen approvalId="a1" />);
    expect(await screen.findByRole("article", { name: "Send an email" })).toHaveTextContent("sara@acme.dev");
    expect(screen.queryByRole("heading", { name: "Nothing left to do here" })).not.toBeInTheDocument();

    api.routes[`POST ${APPROVAL}/decide`] = { status: 200, body: decided("approved", { id: "u1", name: "Zara" }) };
    await user.click(screen.getByRole("button", { name: "Approve" }));

    expect(await screen.findByText(/Approved by you/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the chat" })).toHaveAttribute("href", "/chat/t1");
    expect(screen.queryByRole("heading", { name: "Nothing left to do here" })).not.toBeInTheDocument(); // you just did it
  });

  it.each([
    ["approved", SARA, "Sara already approved this, and the bot carried on."],
    ["denied", SARA, "Sara already denied this, so the bot didn't do it."],
    ["expired", null, "Nobody answered in time, so the bot didn't do it."],
  ])("when it was %s before you came, it says so kindly", async (status, by, text) => {
    api.routes[`GET ${APPROVAL}`] = { status: 200, body: decided(status, by) };
    renderUI(<ApprovalScreen approvalId="a1" />);
    expect(await screen.findByRole("heading", { name: "Nothing left to do here" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(text);
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("one you can't see says so, with a way on", async () => {
    renderUI(<ApprovalScreen approvalId="a-gone" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("This request isn't here");
    expect(screen.getByRole("link", { name: "Go home" })).toBeInTheDocument();
  });

  it("a failed load can be tried again", async () => {
    api.routes[`GET ${APPROVAL}`] = { status: 500, body: { detail: "The database is resting." } };
    const { user } = renderUI(<ApprovalScreen approvalId="a1" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The database is resting.");
    api.routes[`GET ${APPROVAL}`] = { status: 200, body: waiting };
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(getStoreSnapshot().approvals).toHaveLength(1);
  });
});
