import { screen, waitFor } from "@testing-library/react";
import { toast } from "sonner";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as store from "@/data/store";
import { renderUI } from "@/test/render";
import { MayTheyCheck } from "./may-they-check";

const GPT = { reader: "openai", name: "GPT", company: "OpenAI" };
const unanswered = () => vi.spyOn(store, "useOrg").mockReturnValue({ ...store.getStoreSnapshot().org, checkersAnswered: false });

describe("MayTheyCheck", () => {
  afterEach(() => vi.restoreAllMocks());

  it("asks by the company's name and says what it will read", async () => {
    unanswered();
    const answer = vi.spyOn(store.actions, "answerChecker").mockResolvedValue({ ok: true });
    const { user } = renderUI(<MayTheyCheck offer={GPT} />);
    const question = screen.getByRole("group", { name: "Let GPT check your bots' work?" });
    expect(question).toHaveTextContent("Let GPT (OpenAI) check your bots' work?");
    expect(question).toHaveTextContent("It will read the request, the answer and what was done");
    await user.click(screen.getByRole("button", { name: "Yes, let it check" }));
    expect(answer).toHaveBeenCalledExactlyOnceWith("openai", true);
  });

  it("takes no for an answer, and says where to change it", async () => {
    unanswered();
    const said = vi.spyOn(toast, "success");
    const answer = vi.spyOn(store.actions, "answerChecker").mockResolvedValue({ ok: true });
    const { user } = renderUI(<MayTheyCheck offer={GPT} />);
    await user.click(screen.getByRole("button", { name: "No" }));
    expect(answer).toHaveBeenCalledExactlyOnceWith("openai", false);
    expect(said).toHaveBeenCalledExactlyOnceWith("GPT won't check. You can change that in Settings, Models & keys.");
  });

  it("isn't shown to members, or once anyone has answered", () => {
    const { container, rerender } = renderUI(<MayTheyCheck offer={GPT} />);
    expect(container).not.toHaveTextContent("GPT"); // the demo's owner has answered
    unanswered();
    vi.spyOn(store, "useCurrentUser").mockReturnValue({ ...store.getStoreSnapshot().users[0], role: "member" });
    rerender(<MayTheyCheck offer={GPT} />);
    expect(container).not.toHaveTextContent("GPT");
  });
});

describe("answerChecker", () => {
  it("changes one company and leaves the others", async () => {
    await store.actions.answerChecker("google", true);
    await waitFor(() => expect(store.getStoreSnapshot().checkers.checkers?.map((checker) => [checker.reader, checker.allowed])).toEqual([["openai", true], ["google", true]]));
    expect(store.getStoreSnapshot().org.checkersAnswered).toBe(true);
  });
});
