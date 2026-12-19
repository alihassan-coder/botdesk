import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { getStoreSnapshot } from "@/data/store";
import { renderUI } from "@/test/render";
import { Composer } from "./composer";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const chief = () => getStoreSnapshot().threads.find((t) => t.id === "t_chief")!;
const box = () => screen.getByRole("textbox", { name: "Message Chief" });
const chiefMessages = () => getStoreSnapshot().messages.filter((m) => m.threadId === "t_chief");
const options = () => screen.queryAllByRole("option").map((o) => o.textContent ?? "");
const launch = () => getStoreSnapshot().threads.find((t) => t.id === "t_launch")!;

beforeEach(() => push.mockClear());

describe("Slash commands in the message box", () => {
  it("typing / lists the commands, and letters narrow the list", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);

    await user.type(box(), "/");
    expect(screen.getByRole("listbox", { name: "Slash commands" })).toBeInTheDocument();
    for (const name of ["/help", "/stop", "/summarize"]) expect(options().some((o) => o.startsWith(name))).toBe(true);

    await user.type(box(), "sum");
    expect(options()).toHaveLength(1);
    expect(options()[0]).toContain("/summarize");
  });

  it("picking a task command puts it in the box for your words, then Enter sends it for the bot", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);
    const before = chiefMessages().length;

    await user.type(box(), "/sum{Enter}");
    expect(box()).toHaveValue("/summarize ");
    expect(chiefMessages()).toHaveLength(before); // picked, not sent

    await user.type(box(), "the dates{Enter}");
    const sent = chiefMessages().at(-1)!;
    expect(sent.parts).toEqual([
      { type: "text", text: "/summarize the dates" },
      { type: "slash-command", name: "summarize", args: "the dates" },
    ]);
    expect(box()).toHaveValue("");
  });

  it("typing straight after a pick keeps every letter in order (the caret never jumps back)", async () => {
    // Hold animation frames back, type one letter, then let them run: the timing that once moved the
    // caret in front of the first letter ("/summarize he datest").
    const frames: FrameRequestCallback[] = [];
    const raf = vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => frames.push(callback));
    try {
      const { user } = renderUI(<Composer thread={chief()} />);
      await user.type(box(), "/sum{Enter}");
      // Typing on, without clicking: the letters go where the caret is.
      await user.keyboard("t");
      frames.splice(0).forEach((callback) => callback(0));
      await user.keyboard("he dates");

      expect(box()).toHaveValue("/summarize the dates");
    } finally {
      raf.mockRestore();
    }
  });

  it("picking an @mention and typing on keeps the words in order too", async () => {
    const frames: FrameRequestCallback[] = [];
    const raf = vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => frames.push(callback));
    try {
      const { user } = renderUI(<Composer thread={launch()} />);
      const launchBox = screen.getByRole("textbox", { name: "Message Launch crew" });
      await user.type(launchBox, "hi @chi{Enter}");
      await user.keyboard("p");
      frames.splice(0).forEach((callback) => callback(0));
      await user.keyboard("lease look");

      expect(launchBox).toHaveValue("hi @chief please look");
    } finally {
      raf.mockRestore();
    }
  });

  it("a name typed in full is sent at once", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);

    await user.type(box(), "/summarize{Enter}");

    expect(chiefMessages().at(-1)!.parts[1]).toEqual({ type: "slash-command", name: "summarize", args: "" });
  });

  it("/help opens the list of commands and sends nothing", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);
    const before = chiefMessages().length;

    await user.type(box(), "/help{Enter}");

    expect(await screen.findByRole("dialog", { name: "Slash commands" })).toBeInTheDocument();
    expect(chiefMessages()).toHaveLength(before);
    // The open dialog hides the page behind it from assistive tech, the box included.
    expect(screen.getByRole("textbox", { name: "Message Chief", hidden: true })).toHaveValue("");
  });

  it("picking a command in /help puts it in the box", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);
    await user.type(box(), "/help{Enter}");

    await user.click(await screen.findByRole("button", { name: /\/summarize/ }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(box()).toHaveValue("/summarize ");
  });

  it("/stop with no bot replying sends nothing", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);
    const before = chiefMessages().length;

    await user.type(box(), "/stop{Enter}");

    expect(chiefMessages()).toHaveLength(before);
    expect(box()).toHaveValue("");
  });

  it("Escape closes the list and keeps what you typed", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);

    await user.type(box(), "/su{Escape}");

    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(box()).toHaveValue("/su");
  });

  it("a slash that isn't a command is ordinary text", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);

    await user.type(box(), "/etc/hosts is broken{Enter}");

    expect(chiefMessages().at(-1)!.parts).toEqual([{ type: "text", text: "/etc/hosts is broken" }]);
  });

  it("lists every command with what it does, and no icons", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);

    await user.type(box(), "/");

    const list = screen.getByRole("listbox", { name: "Slash commands" });
    const names = ["help", "summarize", "research", "remember", "forget", "routine", "approvals", "new", "stop"];
    expect(within(list).getAllByRole("option").map((o) => o.textContent?.match(/^\/[a-z]+/)?.[0])).toEqual(names.map((n) => `/${n}`));
    expect(within(list).getByRole("option", { name: /\/research/ })).toHaveTextContent("Deep research from several sources");
    expect(list.querySelector("svg")).toBeNull();
    // The highlighted row is the one Enter picks.
    expect(within(list).getAllByRole("option", { selected: true })).toHaveLength(1);
    expect(box()).toHaveAttribute("aria-activedescendant", "slash-command-help");
  });

  it("/approvals opens the Approvals page and sends nothing", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);
    const before = chiefMessages().length;

    await user.type(box(), "/approvals{Enter}");

    expect(push).toHaveBeenCalledWith("/approvals");
    expect(chiefMessages()).toHaveLength(before);
    expect(box()).toHaveValue("");
  });

  it("/routine opens a new routine for this chat's bot with your words as what to do", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);
    const before = chiefMessages().length;

    await user.type(box(), "/routine check my inbox every morning{Enter}");

    expect(push).toHaveBeenCalledWith("/routines/new?botId=b_chief&instructions=check+my+inbox+every+morning");
    expect(chiefMessages()).toHaveLength(before);
  });

  it("picking /routine from the list waits for your words; with none it still opens the form", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);

    await user.type(box(), "/rou{Enter}");
    expect(box()).toHaveValue("/routine ");
    expect(push).not.toHaveBeenCalled();

    await user.type(box(), "{Enter}");
    expect(push).toHaveBeenCalledWith("/routines/new?botId=b_chief");
  });

  it("/forget in a group searches what its lead remembers", async () => {
    const { user } = renderUI(<Composer thread={{ ...launch(), leadBotId: "b_sales" }} />);

    await user.type(screen.getByRole("textbox", { name: "Message Launch crew" }), "/forget my old address{Enter}");

    expect(push).toHaveBeenCalledWith("/settings/memory?botId=b_sales&q=my+old+address");
  });

  it("picking /approvals in /help opens the page at once", async () => {
    const { user } = renderUI(<Composer thread={chief()} />);
    await user.type(box(), "/help{Enter}");

    await user.click(await screen.findByRole("button", { name: /\/approvals/ }));

    expect(push).toHaveBeenCalledWith("/approvals");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  describe("the keyboard", () => {
    it("Down and Up move the highlight, and Tab picks it", async () => {
      const { user } = renderUI(<Composer thread={chief()} />);
      await user.type(box(), "/");
      const selected = () => screen.getByRole("option", { selected: true }).textContent ?? "";
      expect(selected()).toMatch(/^\/help/);

      await user.keyboard("{ArrowDown}");
      expect(selected()).toMatch(/^\/summarize/);
      await user.keyboard("{ArrowDown}{ArrowUp}{ArrowUp}");
      expect(selected()).toMatch(/^\/help/);
      await user.keyboard("{ArrowUp}"); // wraps round to the last one
      expect(selected()).toMatch(/^\/stop/);

      await user.keyboard("{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}{Tab}"); // up to /research
      expect(box()).toHaveValue("/research ");
      expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    });

    it("the box points assistive tech at the highlighted command", async () => {
      const { user } = renderUI(<Composer thread={chief()} />);
      await user.type(box(), "/rem");
      expect(box()).toHaveAttribute("aria-activedescendant", "slash-command-remember");
      expect(box()).toHaveAttribute("aria-controls", "slash-command-suggestions");
    });
  });

  describe("each task command is sent for the bot", () => {
    it.each([
      ["/research best CRM for us", "research", "best CRM for us"],
      ["/remember I like short replies", "remember", "I like short replies"],
      ["/summarize", "summarize", ""],
    ])("%s", async (typed, name, args) => {
      const { user } = renderUI(<Composer thread={chief()} />);

      await user.type(box(), `${typed}{Enter}`);

      expect(chiefMessages().at(-1)!.parts).toEqual([
        { type: "text", text: typed },
        { type: "slash-command", name, args },
      ]);
    });

    // A demo reply starts at once by setting the bot to "Thinking…" (the words come later).
    const chiefThinks = () => getStoreSnapshot().bots.find((b) => b.id === chief().botId)!.statusText === "Thinking…";

    it("an ordinary message gets the bot thinking (the check below means something)", async () => {
      const { user } = renderUI(<Composer thread={chief()} />);
      await user.type(box(), "What's next?{Enter}");
      expect(chiefThinks()).toBe(true);
    });

    it("/new is sent and no bot replies to it", async () => {
      const { user } = renderUI(<Composer thread={chief()} />);
      const before = chiefMessages().length;

      await user.type(box(), "/new{Enter}");

      expect(chiefThinks()).toBe(false);
      const after = chiefMessages().slice(before);
      expect(after).toHaveLength(1);
      expect(after[0].parts[1]).toEqual({ type: "slash-command", name: "new", args: "" });
    });
  });
});
