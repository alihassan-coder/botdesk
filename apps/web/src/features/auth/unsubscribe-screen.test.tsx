import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { ConfirmDailyEmailScreen } from "./confirm-daily-email-screen";
import { UnsubscribeScreen } from "./unsubscribe-screen";

describe("The unsubscribe link", () => {
  const api = withFakeApi();

  it("does nothing until you click, because mail scanners open links too", async () => {
    api.routes["POST /api/v1/away/unsubscribe/abc"] = { status: 204 };
    const { user } = renderUI(<UnsubscribeScreen token="abc" />);
    const stop = screen.getByRole("button", { name: "Stop the daily email" });
    expect(api.sent).toEqual([]);
    await user.click(stop);
    expect(await screen.findByRole("heading", { name: "The daily email is off" })).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("says why when it doesn't work, and can be tried again", async () => {
    api.routes["POST /api/v1/away/unsubscribe/abc"] = { status: 404, body: { detail: "This link doesn't work." } };
    const { user } = renderUI(<UnsubscribeScreen token="abc" />);
    await user.click(screen.getByRole("button", { name: "Stop the daily email" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This link doesn't work.");
    api.routes["POST /api/v1/away/unsubscribe/abc"] = { status: 204 };
    await user.click(screen.getByRole("button", { name: "Stop the daily email" }));
    expect(await screen.findByRole("heading", { name: "The daily email is off" })).toBeInTheDocument();
  });
});

describe("The link that confirms an address", () => {
  const api = withFakeApi();

  it("asks first, then says the email is coming", async () => {
    api.routes["POST /api/v1/away/confirm/abc"] = { status: 204 };
    const { user } = renderUI(<ConfirmDailyEmailScreen token="abc" />);
    expect(api.sent).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Yes, send it to me" }));
    expect(await screen.findByRole("heading", { name: "Your daily email is on its way" })).toBeInTheDocument();
  });
});
