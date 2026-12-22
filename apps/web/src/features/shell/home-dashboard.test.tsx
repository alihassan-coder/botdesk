import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import { emptyAwayReport } from "@/test/away";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { HomeDashboard } from "./home-dashboard";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }), usePathname: () => "/home" }));

describe("Home on bigger screens (demo)", () => {
  it("greets you and shows your bots, what waits for you, and links to each chat", () => {
    renderUI(<HomeDashboard />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/(Good (morning|afternoon|evening)|Hello), \w+/);

    const bots = within(screen.getByRole("region", { name: "Your bots" }));
    const chief = state().bots.find((b) => b.name === "Chief")!;
    const chiefChat = state().threads.find((t) => t.kind === "dm" && t.botId === chief.id)!;
    expect(bots.getByRole("link", { name: /Chief/ })).toHaveAttribute("href", `/chat/${chiefChat.id}`);
    expect(bots.getAllByRole("listitem")).toHaveLength(state().bots.length);

    const pending = state().approvals.filter((a) => a.status === "pending");
    expect(screen.getByRole("link", { name: `${pending.length} waiting for you` })).toHaveAttribute("href", "/approvals");
  });

  it("lists what waits for you, and what runs next, once: in the report, not again below it", () => {
    renderUI(<HomeDashboard />);
    const report = within(screen.getByRole("region", { name: /^While you were away/ }));
    const first = state().approvals.find((a) => a.status === "pending")!;
    expect(report.getByRole("group", { name: `Approval: ${first.title}` })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Waiting for you" })).not.toBeInTheDocument();
  });

  it("asking from home sends the message to that chat and opens it", async () => {
    const { user } = renderUI(<HomeDashboard />);
    const ask = within(screen.getByRole("form", { name: "Ask your team" }));
    await user.click(ask.getByRole("combobox", { name: "Who to ask" }));
    await user.click(await screen.findByRole("option", { name: "Chief" }));
    await user.type(ask.getByRole("textbox", { name: "Message Chief" }), "Plan my week{Enter}");

    const chief = state().bots.find((b) => b.name === "Chief")!;
    const chiefChat = state().threads.find((t) => t.kind === "dm" && t.botId === chief.id)!;
    const last = state().messages.filter((m) => m.threadId === chiefChat.id && m.author.type === "user").at(-1)!;
    expect(last.parts[0]).toEqual({ type: "text", text: "Plan my week" });
    expect(push).toHaveBeenCalledWith(`/chat/${chiefChat.id}`);
  });
});

describe("Home on bigger screens (API)", () => {
  const api = withFakeApi();

  it("still lists an approval that came in after the report was made", async () => {
    const approval = {
      id: "a9", runId: "r9", threadId: "t1", botId: "b1", toolExecutionId: "x9", tool: "demo.send_email", title: "Send an email", summary: "To Sara",
      riskClass: "external-send", reason: "", tainted: false, args: {}, finalArgs: null, argsSchema: null, preview: [], status: "pending",
      requestedAt: "2026-11-12T08:00:00Z", expiresAt: "2026-11-13T08:00:00Z", decidedAt: null, decidedBy: null,
    };
    api.routes["GET /api/v1/orgs/o1/away"] = { status: 200, body: emptyAwayReport() };
    api.routes["GET /api/v1/orgs/o1/approvals?status=pending"] = { status: 200, body: [approval] };
    await signInOnApi();
    await actions.refreshPendingApprovals({ force: true });
    renderUI(<HomeDashboard />);
    const waiting = within(await screen.findByRole("region", { name: "Waiting for you" }));
    expect(waiting.getByRole("link", { name: /Send an email/ })).toHaveAttribute("href", "/chat/t1");
    expect(await screen.findByText(/^All quiet/)).toBeInTheDocument();
  });
});
