import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderUI } from "@/test/render";
import { TrustDemo } from "./trust-demo";

describe("TrustDemo", () => {
  it("earns the job after five yeses in a row, and loses it over one change", async () => {
    const { user } = renderUI(<TrustDemo />);
    expect(screen.getByText("3 of 5 approved")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Approve" }));
    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(screen.getByText(/May I draft an email without asking/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Yes" }));
    expect(screen.getByText("By itself since today")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Change it" }));
    expect(screen.getByText("0 of 5 approved")).toBeInTheDocument();
    expect(screen.getByText("You changed one, so it asks again.")).toBeInTheDocument();
  });

  it("starts the count again when you change one, and never earns it after Never", async () => {
    const { user } = renderUI(<TrustDemo />);
    await user.click(screen.getByRole("button", { name: "Change it" }));
    expect(screen.getByText("0 of 5 approved")).toBeInTheDocument();

    for (let i = 0; i < 5; i++) await user.click(screen.getByRole("button", { name: "Approve" }));
    await user.click(screen.getByRole("button", { name: "Never" }));
    expect(screen.getByText("You said never")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(screen.queryByText(/May I draft/)).not.toBeInTheDocument();
  });
});
