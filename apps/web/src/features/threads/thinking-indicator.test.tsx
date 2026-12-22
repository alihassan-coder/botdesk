import { act, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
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

  describe("that takes long", () => {
    afterEach(() => void vi.useRealTimers());

    it("says so, and that nobody has to wait for it", () => {
      vi.useFakeTimers();
      renderUI(<ThinkingIndicator botId="b_sales" />);
      expect(screen.queryByText(/taking a while/)).not.toBeInTheDocument();
      act(() => void vi.advanceTimersByTime(45_000));
      expect(screen.getByText(/taking a while\. You can leave/)).toBeInTheDocument();
    });
  });

  it("still says it plainly for a bot it doesn't know yet", () => {
    renderUI(<ThinkingIndicator botId="b-unknown" />);
    expect(screen.getByRole("status", { name: "The bot is thinking" })).toBeInTheDocument();
  });
});
