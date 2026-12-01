import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { getStoreSnapshot } from "@/data/store";
import { renderUI } from "@/test/render";
import { apiMe, apiOrg, signInOnApi, withFakeApi } from "@/test/fake-api";
import { BotWebhooks } from "./bot-webhooks";

const hook = (patch: object = {}) => ({
  id: "w1", botId: "b1", name: "Stripe payments", instructions: "Thank the customer.", secretHint: "Ab3x",
  enabled: true, received: 2, lastReceivedAt: "2026-12-01T09:00:00Z", createdBy: "u1", createdAt: "2026-12-01T08:00:00Z",
  ...patch,
});

describe("A bot's webhooks in the demo", () => {
  it("say they need the API", () => {
    renderUI(<BotWebhooks bot={getStoreSnapshot().bots[0]} />);
    expect(screen.getByText(/Webhooks work when BotDesk is connected to its API/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add webhook" })).not.toBeInTheDocument();
  });
});

describe("A bot's webhooks on the API", () => {
  const api = withFakeApi();
  const base = "/api/v1/orgs/o1/bots/b1/webhooks";

  async function open() {
    api.routes[`GET ${base}`] = { status: 200, body: [hook()] };
    await signInOnApi();
    const bot = getStoreSnapshot().bots.find((b) => b.id === "b1")!;
    return renderUI(<BotWebhooks bot={bot} />);
  }

  it("lists them without their secrets, and an admin adds one and sees its URL once", async () => {
    const { user } = await open();
    expect(await screen.findByText("Stripe payments")).toBeInTheDocument();
    expect(screen.getByText(/URL ending …Ab3x · 2 events/)).toBeInTheDocument();

    const url = "https://api.example.com/api/v1/hooks/secret-Zz9q";
    api.routes[`POST ${base}`] = { status: 201, body: { ...hook({ id: "w2", name: "Form sent", secretHint: "Zz9q", received: 0, lastReceivedAt: null }), url } };
    await user.click(screen.getByRole("button", { name: "Add webhook" }));
    const form = screen.getByRole("dialog", { name: /Add a webhook/ });
    await user.type(within(form).getByLabelText("Name"), "Form sent");
    await user.type(within(form).getByLabelText("What to do with each event"), "Reply to the person who filled it in.");
    await user.click(within(form).getByRole("button", { name: "Add webhook" }));

    const shown = await screen.findByRole("dialog", { name: "Form sent: its URL" });
    expect(within(shown).getByLabelText("Webhook URL")).toHaveValue(url);
    expect(within(shown).getByText(/isn't shown again/)).toBeInTheDocument();
    expect(api.sent.find((s) => s.key === `POST ${base}`)?.body).toEqual({ name: "Form sent", instructions: "Reply to the person who filled it in." });
    expect(getStoreSnapshot().webhooks.b1.items.map((w) => w.name)).toEqual(["Stripe payments", "Form sent"]);
  });

  it("switching one off saves it", async () => {
    const { user } = await open();
    api.routes[`PATCH ${base}/w1`] = { status: 200, body: hook({ enabled: false }) };
    await user.click(await screen.findByRole("switch", { name: "Use Stripe payments" }));
    await vi.waitFor(() => expect(getStoreSnapshot().webhooks.b1.items[0].enabled).toBe(false));
    expect(api.sent.find((s) => s.key === `PATCH ${base}/w1`)?.body).toEqual({ enabled: false });
  });

  it("members see them but can't change them", async () => {
    api.routes["POST /api/v1/auth/sign-in"] = { status: 200, body: { ...apiMe, organizations: [{ ...apiOrg, role: "member" }] } };
    api.routes["GET /api/v1/orgs/o1/members"] = { status: 200, body: [{ ...apiMe.user, role: "member" }] };
    await open();
    expect(await screen.findByText("Stripe payments")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add webhook" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New URL" })).not.toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Use Stripe payments" })).toBeDisabled();
  });
});
