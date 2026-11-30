import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { apiMe, apiOrg, signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { TracingCard } from "./tracing-card";

const TRACING = "/api/v1/orgs/o1/tracing";
const off = {
  provider: null, keyHint: null, region: "us", project: "botdesk", workspaceId: null, enabled: false, hideContents: false,
  checkedAt: null, projectUrl: null,
};
const on = { ...off, provider: "langsmith", keyHint: "4e5f", enabled: true, checkedAt: "2026-11-30T08:00:00Z", projectUrl: "https://smith.langchain.com/projects" };

describe("Settings → Models & keys: LangSmith tracing, on the API", () => {
  const api = withFakeApi();
  const puts = () => api.sent.filter((s) => s.key === `PUT ${TRACING}`).map((s) => s.body);

  it("an owner sets it up: the key is sent once, checked, and the card says where traces go", async () => {
    api.routes[`GET ${TRACING}`] = { status: 200, body: off };
    api.routes[`PUT ${TRACING}`] = { status: 200, body: { ...on, project: "team", hideContents: true } };
    await signInOnApi();
    const { user } = renderUI(<TracingCard />);
    expect(await screen.findByText("LangSmith tracing is off")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Set up" }));
    await user.click(screen.getByRole("button", { name: "Check and save" }));
    expect(screen.getByText("Paste your LangSmith API key.")).toBeInTheDocument();
    expect(puts()).toEqual([]);

    await user.type(screen.getByLabelText("API key"), "test-key-not-real-4e5f");
    await user.clear(screen.getByLabelText("Project"));
    await user.type(screen.getByLabelText("Project"), "team");
    await user.click(screen.getByRole("switch", { name: "Hide message contents" }));
    await user.click(screen.getByRole("button", { name: "Check and save" }));

    expect(await screen.findByText("Tracing to LangSmith")).toBeInTheDocument();
    expect(screen.getByText(/Project team in United States, key ••••4e5f/)).toBeInTheDocument();
    expect(screen.getByText(/Message contents are hidden/)).toBeInTheDocument();
    expect(puts()).toEqual([{ apiKey: "test-key-not-real-4e5f", region: "us", project: "team", workspaceId: null, enabled: true, hideContents: true }]);
    expect(screen.getByRole("link", { name: /Open LangSmith/ })).toHaveAttribute("href", "https://smith.langchain.com/projects");
  });

  it("LangSmith's reason shows under the key, and the form stays open", async () => {
    api.routes[`GET ${TRACING}`] = { status: 200, body: off };
    api.routes[`PUT ${TRACING}`] = { status: 400, body: { detail: "LangSmith didn't accept that key." } };
    await signInOnApi();
    const { user } = renderUI(<TracingCard />);
    await user.click(await screen.findByRole("button", { name: "Set up" }));
    await user.type(screen.getByLabelText("API key"), "test-wrong-key");
    await user.click(screen.getByRole("button", { name: "Check and save" }));
    expect(await screen.findByText("LangSmith didn't accept that key.")).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Set up LangSmith tracing" })).toBeInTheDocument();
  });

  it("the switch pauses it without sending the key again", async () => {
    api.routes[`GET ${TRACING}`] = { status: 200, body: on };
    api.routes[`PUT ${TRACING}`] = { status: 200, body: { ...on, enabled: false } };
    await signInOnApi();
    const { user } = renderUI(<TracingCard />);
    await user.click(await screen.findByRole("switch", { name: "Send traces to LangSmith" }));
    expect(await screen.findByText("LangSmith tracing is paused")).toBeInTheDocument();
    expect(puts()).toEqual([{ apiKey: "", region: "us", project: "botdesk", workspaceId: null, enabled: false, hideContents: false }]);
  });

  it("members see it, but can't change it", async () => {
    api.routes["POST /api/v1/auth/sign-in"] = { status: 200, body: { ...apiMe, organizations: [{ ...apiOrg, role: "member" }] } };
    api.routes["GET /api/v1/orgs/o1/members"] = { status: 200, body: [{ ...apiMe.user, role: "member" }] };
    api.routes[`GET ${TRACING}`] = { status: 200, body: on };
    await signInOnApi();
    renderUI(<TracingCard />);
    expect(await screen.findByText("Tracing to LangSmith")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Change" })).not.toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.getByText("Only owners and admins can change tracing.")).toBeInTheDocument();
    // LangSmith's own logo, on the same tile as the model providers' logos.
    expect(document.querySelector('[data-logo="brand"] path')?.getAttribute("d")).toMatch(/^M14\.09 15\.207/);
  });
});
