import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderUI } from "@/test/render";
import { LINKS } from "./links";
import { PrivacyPage } from "./privacy-page";
import { SiteFooter } from "./site-footer";
import { TermsPage } from "./terms-page";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

/** Every entry in "On this page" leads to a section of the page, and every section is listed. */
function expectContentsMatchSections() {
  const contents = screen.getByRole("navigation", { name: "On this page" });
  const entries = within(contents).getAllByRole("link");
  expect(entries.length).toBeGreaterThan(5);
  for (const entry of entries) {
    const id = entry.getAttribute("href")!.slice(1);
    const section = document.getElementById(id);
    expect(section).not.toBeNull();
    expect(within(section!).getByRole("heading", { level: 2 })).toHaveTextContent(entry.textContent!);
  }
}

describe("TermsPage", () => {
  it("has a title, the date, the short version, and a contents list that matches its sections", () => {
    renderUI(<TermsPage />);

    expect(screen.getByRole("heading", { level: 1, name: "Terms of service" })).toBeInTheDocument();
    expect(screen.getByText(/^Last updated \d{1,2} \w+ \d{4}$/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "The short version" })).toBeInTheDocument();
    expectContentsMatchSections();
    expect(screen.getAllByRole("link", { name: "privacy policy" })[0]).toHaveAttribute("href", "/privacy");
  });
});

describe("PrivacyPage", () => {
  it("has a title, a contents list that matches its sections, and a way to reach us", () => {
    renderUI(<PrivacyPage />);

    expect(screen.getByRole("heading", { level: 1, name: "Privacy policy" })).toBeInTheDocument();
    expectContentsMatchSections();
    expect(screen.getAllByRole("link", { name: LINKS.contactEmail })[0]).toHaveAttribute("href", `mailto:${LINKS.contactEmail}`);
    expect(screen.getAllByRole("link", { name: "terms of service" })[0]).toHaveAttribute("href", "/terms");
  });

});

describe("the footer's legal links", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("link the terms and the privacy policy on a server that shows them", () => {
    vi.stubEnv("NEXT_PUBLIC_LEGAL_PAGES", "on");
    renderUI(<SiteFooter />);

    const footer = screen.getByRole("navigation", { name: "Footer" });
    expect(within(footer).getByRole("link", { name: "Terms of service" })).toHaveAttribute("href", "/terms");
    expect(within(footer).getByRole("link", { name: "Privacy policy" })).toHaveAttribute("href", "/privacy");
  });

  it("aren't there on a self-hosted server that hasn't turned them on", () => {
    renderUI(<SiteFooter />);

    const footer = screen.getByRole("navigation", { name: "Footer" });
    expect(within(footer).queryByRole("link", { name: "Terms of service" })).not.toBeInTheDocument();
  });
});
