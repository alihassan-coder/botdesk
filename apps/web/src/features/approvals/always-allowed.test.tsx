import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { getStoreSnapshot } from "@/data/store";
import { renderUI } from "@/test/render";
import { apiMe, signInOnApi, withFakeApi } from "@/test/fake-api";
import { BotDetails } from "@/features/threads/bot-details";

/* A bot's "Always allowed" list (ADR 0026) in its details: what it may do without asking, and Remove. */

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), back: vi.fn(), replace: vi.fn() }) }));

const api = withFakeApi();
const RULES = "GET /api/v1/orgs/o1/bots/b1/approval-rules";

const rule = (patch: Record<string, unknown> = {}) => ({
  id: "rule1", botId: "b1", tool: "computer.run", title: "Run a command", commandPrefix: "npm test",
  connectionId: null, accountLabel: null, createdBy: { id: "u1", name: "Zara" }, createdAt: "2026-12-01T09:05:00Z",
  ...patch,
});
const omarsRule = rule({
  id: "rule2", tool: "gmail.add_label", title: "Label an email", commandPrefix: null, accountLabel: "omar@acme.dev",
  createdBy: { id: "u2", name: "Omar" },
});

async function showDetails(rules: unknown[], role = "owner") {
  api.routes[RULES] = { status: 200, body: rules };
  api.routes["GET /api/v1/orgs/o1/members"] = {
    status: 200, body: [{ ...apiMe.user, role }, { id: "u2", name: "Omar", email: "omar@acme.dev", handle: "omar", role: "member" }],
  };
  await signInOnApi();
  const bot = getStoreSnapshot().bots.find((b) => b.id === "b1")!;
  return renderUI(<BotDetails bot={bot} />);
}

describe("Always allowed, in a bot's details", () => {
  it("lists exactly what the bot may do without asking, and who saved it", async () => {
    await showDetails([rule(), omarsRule]);

    const list = await screen.findByRole("list", { name: "Always allowed" });
    const [command, label] = within(list).getAllByRole("listitem");
    expect(command).toHaveTextContent("Run a command");
    expect(within(command).getByText("npm test")).toHaveClass("font-mono");
    expect(command).toHaveTextContent("Commands starting with npm test · saved by you");
    expect(label).toHaveTextContent("Label an email");
    expect(label).toHaveTextContent("Any details, on omar@acme.dev · saved by Omar");
  });

  it("Remove takes a rule away: the bot asks again", async () => {
    const { user } = await showDetails([rule()]);
    api.routes["DELETE /api/v1/orgs/o1/bots/b1/approval-rules/rule1"] = { status: 204 };

    await user.click(await screen.findByRole("button", { name: "Remove: Run a command, npm test" }));

    expect(api.sent.some((r) => r.key === "DELETE /api/v1/orgs/o1/bots/b1/approval-rules/rule1")).toBe(true);
    expect(await screen.findByText(/Nothing yet/)).toBeInTheDocument();
  });

  it("a member can remove only the rules they saved", async () => {
    await showDetails([rule(), omarsRule], "member");

    expect(await screen.findByRole("button", { name: "Remove: Run a command, npm test" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove: Label an email" })).not.toBeInTheDocument();
  });

  it("with none yet, says how to add one", async () => {
    await showDetails([]);
    expect(await screen.findByText("Nothing yet. When you approve one of this bot's actions, tick Always allow and it shows here.")).toBeInTheDocument();
  });
});
