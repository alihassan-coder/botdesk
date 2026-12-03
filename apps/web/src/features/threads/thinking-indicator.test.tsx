import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { getStoreSnapshot as state } from "@/data/store";
import { renderUI } from "@/test/render";
import { ThinkingIndicator } from "./thinking-indicator";

describe("a bot that's thinking", () => {
  it("shows a breathing orb and a shimmering Thinking, and says who is thinking", () => {
    const bot = state().bots[0];
    renderUI(<ThinkingIndicator botId={bot.id} />);

    const thinking = screen.getByRole("status", { name: `${bot.name} is thinking` });
    expect(thinking.querySelector("[data-thinking-orb]")).not.toBeNull();
    expect(screen.getByText("Thinking")).toHaveClass("thinking-shimmer");
  });

  it("still says it plainly for a bot it doesn't know yet", () => {
    renderUI(<ThinkingIndicator botId="b-unknown" />);
    expect(screen.getByRole("status", { name: "The bot is thinking" })).toBeInTheDocument();
  });
});
