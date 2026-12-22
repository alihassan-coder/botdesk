import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { UnsubscribeScreen } from "./unsubscribe-screen";

describe("The unsubscribe link", () => {
  const api = withFakeApi();

  it("stops the daily email as soon as it's opened, without signing in", async () => {
    api.routes["POST /api/v1/away/unsubscribe/abc"] = { status: 204 };
    renderUI(<UnsubscribeScreen token="abc" />);
    expect(await screen.findByRole("heading", { name: "The daily email is off" })).toBeInTheDocument();
  });

  it("says why when it doesn't work, and tries again", async () => {
    api.routes["POST /api/v1/away/unsubscribe/abc"] = { status: 404, body: { detail: "This link doesn't work." } };
    const { user } = renderUI(<UnsubscribeScreen token="abc" />);
    expect(await screen.findByRole("heading", { name: "The daily email is still on" })).toBeInTheDocument();
    expect(screen.getByText("This link doesn't work.")).toBeInTheDocument();
    api.routes["POST /api/v1/away/unsubscribe/abc"] = { status: 204 };
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "The daily email is off" })).toBeInTheDocument();
  });
});
