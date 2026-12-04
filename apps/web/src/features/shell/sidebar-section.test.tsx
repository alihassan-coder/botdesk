import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { resetSectionsForTests } from "@/lib/sidebar-sections";
import { renderUI } from "@/test/render";
import { ThreadList } from "./thread-list";

vi.mock("next/navigation", () => ({ usePathname: () => "/chat/t_inbox" }));

const header = (name: string) => screen.findByRole("button", { name: new RegExp(`^${name}`) });
// The rows are hidden by CSS (jsdom loads none), so check the state the CSS follows; Chrome checks the rest (e2e).
const shown = (name: string) => screen.getByRole("region", { name }).getAttribute("data-state") === "open";

describe("Folding sidebar sections, like VS Code", () => {
  beforeEach(() => {
    localStorage.clear();
    resetSectionsForTests();
  });

  it("every section starts open, and one click folds it", async () => {
    const { user } = renderUI(<ThreadList />);
    const bots = await header("Bots");
    expect(bots).toHaveAttribute("aria-expanded", "true");
    expect(shown("Bots")).toBe(true);

    await user.click(bots);

    expect(bots).toHaveAttribute("aria-expanded", "false");
    expect(shown("Bots")).toBe(false);
    // The other sections are left as they were.
    expect(shown("Groups")).toBe(true);
  });

  it("a folded section says how many chats it holds, and a second click opens it again", async () => {
    const { user } = renderUI(<ThreadList />);
    const bots = await header("Bots");
    const rows = within(screen.getByRole("region", { name: "Bots" })).getAllByRole("listitem").length;

    await user.click(bots);
    expect(bots).toHaveTextContent(`Bots${rows}`);

    await user.click(bots);
    expect(bots).toHaveAttribute("aria-expanded", "true");
    expect(shown("Bots")).toBe(true);
  });

  it("is remembered in this browser", async () => {
    const first = renderUI(<ThreadList />);
    await first.user.click(await header("Groups"));
    first.unmount();
    resetSectionsForTests(); // as after a reload: read again from storage

    renderUI(<ThreadList />);

    expect(await header("Groups")).toHaveAttribute("aria-expanded", "false");
    expect(shown("Groups")).toBe(false);
  });

  it("a search shows every section, folded or not", async () => {
    const { user, rerender } = renderUI(<ThreadList />);
    await user.click(await header("Bots"));

    rerender(<ThreadList query="inbox" />);

    expect(await header("Bots")).toHaveAttribute("aria-expanded", "true");
    expect(shown("Bots")).toBe(true);
  });
});
