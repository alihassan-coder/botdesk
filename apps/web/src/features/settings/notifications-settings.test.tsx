import { act, fireEvent, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { toUtcMinute } from "@/lib/away";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { NotificationsSettings } from "./notifications-settings";

const EMAIL = "/api/v1/orgs/o1/away/email";
const inUtc = (time: string) => toUtcMinute(time, new Date().getTimezoneOffset());

it("the demo says email needs an account", () => {
  renderUI(<NotificationsSettings />);
  expect(screen.getByText(/The demo doesn't send email/)).toBeInTheDocument();
  expect(screen.queryByRole("switch")).not.toBeInTheDocument();
});

describe("Settings → Notifications, reloaded", () => {
  const api = withFakeApi();

  it("loads once the session is back: the page is there before it", async () => {
    api.routes[`GET ${EMAIL}`] = { status: 200, body: { available: true, minute: null, confirmed: true } };
    renderUI(<NotificationsSettings />);
    await act(signInOnApi);
    expect(await screen.findByRole("switch", { name: "Email me every day" })).toBeInTheDocument();
  });
});

describe("Settings → Notifications (API)", () => {
  const api = withFakeApi();
  const saved = (minute: number | null, confirmed = true) => (api.routes[`PUT ${EMAIL}`] = { status: 200, body: { available: true, minute, confirmed } });
  beforeEach(signInOnApi);

  it("isn't offered when the server can't send email", async () => {
    api.routes[`GET ${EMAIL}`] = { status: 200, body: { available: false, minute: null, confirmed: false } };
    renderUI(<NotificationsSettings />);
    expect(await screen.findByText(/This server can't send email yet/)).toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  });

  it("is off until you switch it on, and you pick the time", async () => {
    api.routes[`GET ${EMAIL}`] = { status: 200, body: { available: true, minute: null, confirmed: true } };
    const { user } = renderUI(<NotificationsSettings />);
    const toggle = await screen.findByRole("switch", { name: "Email me every day" });
    expect(toggle).not.toBeChecked();
    expect(screen.queryByLabelText("Time")).not.toBeInTheDocument();

    saved(inUtc("08:00"));
    await user.click(toggle);
    const time = await screen.findByLabelText("Time");
    expect(time).toHaveValue("08:00");
    expect(screen.getByRole("button", { name: "Save time" })).toBeDisabled();

    saved(inUtc("06:30"));
    fireEvent.change(time, { target: { value: "06:30" } });
    await user.click(screen.getByRole("button", { name: "Save time" }));
    saved(null);
    await user.click(screen.getByRole("switch"));
    expect(await screen.findByRole("switch")).not.toBeChecked();
    expect(api.sent.filter((s) => s.key.startsWith("PUT")).map((s) => s.body)).toEqual([
      { minute: inUtc("08:00") }, { minute: inUtc("06:30") }, { minute: null },
    ]);
  });

  it("waits for you to confirm your address, and says how", async () => {
    api.routes[`GET ${EMAIL}`] = { status: 200, body: { available: true, minute: null, confirmed: false } };
    const { user } = renderUI(<NotificationsSettings />);
    saved(inUtc("08:00"), false);
    await user.click(await screen.findByRole("switch", { name: "Email me every day" }));
    expect(await screen.findByText(/Check your inbox: we sent a link to .+ Your daily email starts once you open it\./)).toBeInTheDocument();
  });

  it("says so when it can't be loaded", async () => {
    api.routes[`GET ${EMAIL}`] = { status: 500, body: { detail: "The database is resting." } };
    renderUI(<NotificationsSettings />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The database is resting.");
  });
});
