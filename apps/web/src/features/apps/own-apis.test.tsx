import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { actions } from "@/data/store";
import { apiMe, apiOrg, signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { OwnApis } from "./own-apis";

const KEY = "test-shop-key-not-real-1234";
const apiShop = {
  id: "a1", pluginId: "api-1a2b3c4d", name: "Acme shop", address: "https://api.acme.dev/v1", about: "Prices are in cents.", keyKind: "bearer", keyName: null,
  docsUrl: "https://api.acme.dev/openapi.json", docsKind: "description", docsProblem: null, docsReadAt: "2026-12-25T08:00:00Z", operationCount: 214, operationsLeftOut: 0,
  createdAt: "2026-12-25T08:00:00Z", createdBy: "u1",
};
const row = () => screen.findByRole("listitem", { name: "Acme shop" });

describe("Any other app in the demo", () => {
  it("shows the demo's shop, and one you connect is asked about for your bots", async () => {
    const { user } = renderUI(<OwnApis />);
    expect(within(await row()).getByText("Bots can look up 42 things it can do.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Connect" }));
    const dialog = screen.getByRole("dialog", { name: "Connect any API" });
    expect(within(dialog).getByRole("button", { name: "Connect" })).toBeDisabled();
    // What Autonomous asks before, and what it doesn't.
    expect(within(dialog).getByText(/asks when the request says in English that it deletes something or moves money/)).toHaveTextContent(/any change once it has read something from outside\. Other changes it makes by itself, like a cancellation/);
    await user.type(within(dialog).getByLabelText("Name"), "Bookings");
    await user.type(within(dialog).getByLabelText("Address of its API"), "https://api.bookings.example");
    await user.type(within(dialog).getByLabelText("Key"), KEY);
    await user.click(within(dialog).getByRole("button", { name: "Connect" }));

    expect(await screen.findByRole("dialog", { name: "Bookings is connected" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Which bots may use Bookings?" })).toBeInTheDocument();
  });
});

describe("Any other app on the API", () => {
  const api = withFakeApi();
  const list = "GET /api/v1/orgs/o1/own-apis";
  beforeEach(() => {
    api.routes[list] = { status: 200, body: [apiShop] };
    api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [] } };
  });
  const sent = (route: string) => api.sent.filter((request) => request.key === route).map((request) => request.body);

  async function open() {
    await signInOnApi();
    await actions.loadOwnApis();
    return renderUI(<OwnApis />);
  }

  it("asks the app first, connects it, and gives it to the bots you pick", async () => {
    api.routes[list] = { status: 200, body: [] };
    api.routes["POST /api/v1/orgs/o1/own-apis/test"] = { status: 200, body: { outcome: "key_refused", status: 401, message: "It didn't accept the key (401)." } };
    api.routes["POST /api/v1/orgs/o1/own-apis"] = { status: 201, body: apiShop };
    const plugin = { pluginId: apiShop.pluginId, name: "Acme shop", description: "", authType: null, enabled: false, connectionId: null, tools: [] };
    api.routes["GET /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [plugin] } };
    api.routes["PUT /api/v1/orgs/o1/bots/b1/tools"] = { status: 200, body: { plugins: [{ ...plugin, enabled: true }] } };
    const { user } = await open();

    await user.click(screen.getByRole("button", { name: "Connect" }));
    await user.type(screen.getByLabelText("Name"), "Acme shop");
    await user.type(screen.getByLabelText("Address of its API"), "https://api.acme.dev/v1");
    await user.type(screen.getByLabelText("Key"), KEY);
    await user.type(screen.getByLabelText("Try it (optional)"), "/orders{Enter}"); // asks the app; it doesn't save
    expect(await screen.findByText("It didn't accept the key (401).")).toBeInTheDocument();
    expect(sent("POST /api/v1/orgs/o1/own-apis")).toEqual([]);
    expect(sent("POST /api/v1/orgs/o1/own-apis/test")).toMatchObject([{ path: "/orders", key: KEY }]);
    await user.type(screen.getByLabelText("Key"), "x"); // another key: that answer isn't about it
    expect(screen.queryByText("It didn't accept the key (401).")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Key"), "{Backspace}");

    await user.click(screen.getByRole("button", { name: "Connect" }));
    await screen.findByRole("dialog", { name: "Acme shop is connected" });
    expect(sent("POST /api/v1/orgs/o1/own-apis")).toEqual([{ name: "Acme shop", address: "https://api.acme.dev/v1", about: "", keyKind: "bearer", key: KEY }]);
    await user.click(screen.getByRole("button", { name: "Let 1 bot use it" })); // the only bot is ticked
    await waitFor(() => expect(sent("PUT /api/v1/orgs/o1/bots/b1/tools")).toHaveLength(1));
    expect(await row()).toBeInTheDocument();
  });

  it("keeps the saved key when you edit, and wants it again for another place", async () => {
    api.routes["PUT /api/v1/orgs/o1/own-apis/a1"] = { status: 200, body: { ...apiShop, name: "Our shop" } };
    const { user } = await open();
    await user.click(within(await row()).getByRole("button", { name: "Edit Acme shop" }));

    expect(screen.getByLabelText("Key")).toHaveValue("");
    expect(screen.getByText("Leave it empty to keep the saved one.")).toBeInTheDocument();
    const address = screen.getByLabelText("Address of its API");
    await user.clear(address);
    await user.type(address, "https://elsewhere.example");
    expect(screen.getByText("This is another place, so it needs its key again.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.clear(address);
    await user.type(address, "https://api.acme.dev/v1");
    await user.clear(screen.getByLabelText("Name"));
    await user.type(screen.getByLabelText("Name"), "Our shop");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("listitem", { name: "Our shop" })).toBeInTheDocument();
    expect(sent("PUT /api/v1/orgs/o1/own-apis/a1")[0]).not.toHaveProperty("key");
  });

  it("says that its bots lose it when it gets its first key", async () => {
    api.routes[list] = { status: 200, body: [{ ...apiShop, keyKind: "none" }] };
    const { user } = await open();
    await user.click(within(await row()).getByRole("button", { name: "Edit Acme shop" }));
    expect(screen.queryByText(/lose it/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("combobox", { name: "How it takes its key" }));
    await user.click(await screen.findByRole("option", { name: "Bearer token" }));
    expect(screen.getByText(/Bots that use this app now lose it/)).toBeInTheDocument();
  });

  it("removes it after asking", async () => {
    api.routes["DELETE /api/v1/orgs/o1/own-apis/a1"] = { status: 204 };
    const { user } = await open();
    await user.click(within(await row()).getByRole("button", { name: "Remove Acme shop" }));
    await user.click(within(screen.getByRole("alertdialog", { name: "Remove Acme shop?" })).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.queryByRole("listitem", { name: "Acme shop" })).not.toBeInTheDocument());
  });

  it("a member sees what is connected and changes nothing", async () => {
    api.routes["POST /api/v1/auth/sign-in"] = { status: 200, body: { ...apiMe, organizations: [{ ...apiOrg, role: "member" }] } };
    api.routes["GET /api/v1/orgs/o1/members"] = { status: 200, body: [{ ...apiMe.user, role: "member" }] };
    await signInOnApi();
    await actions.loadOwnApis();
    renderUI(<OwnApis />);
    const shop = await row();
    expect(within(shop).queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByText("Connect any API")).not.toBeInTheDocument();
  });
});
