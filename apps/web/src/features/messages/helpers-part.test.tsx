import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Helper, HelpersPart as HelpersPartData } from "@/data/types";
import { HelpersPart } from "./helpers-part";

const xero: Helper = { n: 0, lookingFor: "Xero: price for two", status: "done", pages: [{ title: "Xero pricing plans", url: "https://www.xero.com/uk/pricing" }] };
const sage: Helper = { n: 1, lookingFor: "Sage: price for two", status: "working", pages: [], now: { tool: "web.search", args: { query: "Sage pricing" } } };
const part = (...helpers: Helper[]): HelpersPartData => ({ type: "helpers", id: "h1", helpers });
const row = (text: string) => within(screen.getByText(text).closest("li")!);

describe("HelpersPart", () => {
  it("shows what each helper looks for and is doing while they work", () => {
    render(<HelpersPart part={part(xero, sage)} />);
    expect(screen.getByRole("button", { expanded: true })).toHaveTextContent("Reading with 2 helpers · 1 of 2 done");
    expect(row("Sage: price for two").getByText("Searching the web for “Sage pricing”")).toBeInTheDocument();
    expect(row("Xero: price for two").getByRole("link", { name: "Xero pricing plans" })).toHaveAttribute("href", "https://www.xero.com/uk/pricing");
  });

  it("folds into one line when they're all back, and opens to the pages they read", async () => {
    const { rerender } = render(<HelpersPart part={part(xero, sage)} />);
    rerender(<HelpersPart part={part(xero, { ...sage, status: "failed", now: undefined, error: "It ran out of time." })} />);
    const line = screen.getByRole("button", { expanded: false });
    expect(line).toHaveTextContent("Read 1 page with 2 helpers · 1 found nothing");
    expect(screen.queryByText("Sage: price for two")).not.toBeInTheDocument();

    await userEvent.click(line);
    expect(row("Sage: price for two").getByText("It ran out of time.")).toBeInTheDocument();
    expect(row("Xero: price for two").getByText("xero.com")).toBeInTheDocument();
  });

  it("in a saved reply, counts all the pages they read and shows whose site a look-alike really is", async () => {
    const url = "https://xero.com.account-login-uk-pricing-plans.evil.example/";
    const page = { title: "Xero pricing plans", url };
    render(<HelpersPart part={{ ...part({ ...xero, pages: [page] }), pagesRead: 9 }} />);
    await userEvent.click(screen.getByRole("button", { name: /Read 9 pages with 1 helper/ }));
    expect(screen.getByText("and 8 more pages")).toBeInTheDocument();
    expect(row("Xero pricing plans").getByText(/^….*\.evil\.example$/)).toBeInTheDocument();
  });

  it("stays folded for someone who folded it while they work", async () => {
    const { rerender } = render(<HelpersPart part={part(xero, sage)} />);
    await userEvent.click(screen.getByRole("button"));
    rerender(<HelpersPart part={part(xero, { ...sage, now: { tool: "web.read", args: { url: "https://sage.example" } } })} />);
    expect(screen.getByRole("button", { expanded: false })).toHaveTextContent("Reading with 2 helpers");
  });
});
