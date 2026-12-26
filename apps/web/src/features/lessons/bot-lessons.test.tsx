import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import type { Bot } from "@/data/types";
import { renderUI } from "@/test/render";
import { BotLessons } from "./bot-lessons";

/* What a bot was taught, on its page (ADR 0062): the demo's Sales Outbound. */

const bot = (id: string) => state().bots.find((each) => each.id === id) as Bot;
const section = () => within(screen.getByRole("region", { name: "What it was taught" }));
const sentences = () => within(section().getByRole("list", { name: "What it was taught" })).getAllByRole("listitem");

describe("what a bot was taught", () => {
  beforeEach(() => actions.reset());

  it("lists each sentence with who taught it, for whom, and whether it helps", async () => {
    renderUI(<BotLessons bot={bot("b_sales")} />);
    expect(await section().findByText("Corrected 6 of 20 actions in its first month, 1 of 18 in the last 30 days.")).toBeInTheDocument();
    const [opener, short, yearly] = sentences();
    expect(opener).toHaveTextContent(/Sara .* taught it .*in everyone's chats/);
    expect(short).toHaveTextContent("Didn't stick: it was corrected for this again.");
    expect(yearly).toHaveTextContent(/You taught it .*in your own chats/);
    expect(section().queryByText(/Offer at most 10%/)).not.toBeInTheDocument(); // only asked about so far
  });

  it("rewording one that didn't stick gives it a fresh start", async () => {
    const { user } = renderUI(<BotLessons bot={bot("b_sales")} />);
    await user.click(await section().findByRole("button", { name: "Reword: Keep a first email under 90 words." }));
    const words = screen.getByRole("textbox", { name: "What the bot should do" });
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled(); // nothing changed yet
    await user.clear(words);
    await user.type(words, "A first email has at most 90 words, counted.");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await section().findByText("A first email has at most 90 words, counted.")).toBeInTheDocument();
    expect(section().queryByText(/Didn't stick/)).not.toBeInTheDocument();
    expect(section().getByText(/You reworded it/)).toBeInTheDocument();
  });

  it("removing one keeps focus in the section, and it can be put back", async () => {
    const { user } = renderUI(<BotLessons bot={bot("b_sales")} />);
    await user.click(await section().findByRole("button", { name: "Remove: Keep a first email under 90 words." }));
    await waitFor(() => expect(sentences()).toHaveLength(2));
    expect(screen.getByRole("heading", { name: "What it was taught" })).toHaveFocus();
    await user.click(section().getByRole("button", { name: "Removed lately (2)" }));
    await user.click(section().getByRole("button", { name: "Put back: Keep a first email under 90 words." }));
    await waitFor(() => expect(sentences()).toHaveLength(3));
  });

  it("a bot nobody corrected says how it learns, and shows no numbers", async () => {
    renderUI(<BotLessons bot={bot("b_bugs")} />);
    expect(await section().findByText(/^Nothing yet\. Change, refuse or undo/)).toBeInTheDocument();
    expect(section().queryByText(/^Corrected/)).not.toBeInTheDocument();
  });
});
