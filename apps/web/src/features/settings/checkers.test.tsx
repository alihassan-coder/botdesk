import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as store from "@/data/store";
import { renderUI } from "@/test/render";
import { CheckersSetting } from "./checkers";

describe("CheckersSetting", () => {
  afterEach(() => vi.restoreAllMocks());

  it("names each company, what it looks with and whether it may", async () => {
    const answer = vi.spyOn(store.actions, "answerChecker").mockResolvedValue({ ok: true });
    const { user } = renderUI(<CheckersSetting canManage />);
    expect(screen.getByRole("switch", { name: "GPT (OpenAI)" })).toBeChecked();
    expect(screen.getByText("Looks with GPT-6.2 Sol.")).toBeInTheDocument();
    await user.click(screen.getByRole("switch", { name: "Gemini (Google)" }));
    expect(answer).toHaveBeenCalledExactlyOnceWith("google", true);
  });

  it("lets members look but not change it", () => {
    renderUI(<CheckersSetting canManage={false} />);
    expect(screen.getByRole("switch", { name: "GPT (OpenAI)" })).toBeDisabled();
  });

  it("still shows a company whose key is gone, so it can be switched off", () => {
    vi.spyOn(store, "useCheckers").mockReturnValue({ status: "ready", checkers: [{ reader: "groq", company: "Groq", allowed: true }] });
    renderUI(<CheckersSetting canManage />);
    expect(screen.getByRole("switch", { name: "Groq" })).toBeEnabled();
    expect(screen.getByText("There's no key for it now, so it doesn't look.")).toBeInTheDocument();
  });

  it("says when only some members' work is looked at, and never whose key that takes", () => {
    vi.spyOn(store, "useCheckers").mockReturnValue({ status: "ready", checkers: [{ reader: "openai", name: "GPT", company: "OpenAI", allowed: true, onMembersKeys: true }] });
    renderUI(<CheckersSetting canManage />);
    expect(screen.getByRole("switch", { name: "GPT (OpenAI)" })).toBeEnabled();
    expect(screen.getByText("Looks only at work for members who added their own key for it.")).toBeInTheDocument();
  });

  it("says what to do when no connected AI could check", () => {
    vi.spyOn(store, "useCheckers").mockReturnValue({ status: "ready", checkers: [] });
    renderUI(<CheckersSetting canManage />);
    expect(screen.getByText(/^Nobody yet\. Add a key/)).toBeInTheDocument();
  });
});
