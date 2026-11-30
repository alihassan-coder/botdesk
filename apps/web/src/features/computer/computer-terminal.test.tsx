import { fireEvent, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { getStoreSnapshot as state } from "@/data/store";
import type { ComputerCommand } from "@/data/types";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { ComputerTerminal, commandState, elapsed } from "./computer-terminal";

const ESC = "\u001b";

const command = (patch: Partial<ComputerCommand>): ComputerCommand => ({
  id: "x", tool: "computer.run", command: "npm test", status: "succeeded", at: "2026-11-30T09:00:00Z", ...patch,
});

/** An activity item as the API sends it. */
const item = (patch: Record<string, unknown>) => ({
  id: "1", tool: "computer.run", command: "npm test", cwd: "~/app", status: "succeeded", exitCode: 0,
  output: "ok\n", seconds: 1.2, error: null, at: "2026-11-30T09:00:00Z", ...patch,
});

describe("commandState", () => {
  it("says how a command went in words", () => {
    expect(commandState(command({ exitCode: 0, seconds: 1.4 }))).toEqual({ label: "Done in 1.4s", tone: "ok" });
    expect(commandState(command({ exitCode: 1 }))).toEqual({ label: "Exit 1", tone: "bad" });
    expect(commandState(command({ status: "waiting_approval" }))).toEqual({ label: "Waiting for approval", tone: "wait" });
    expect(commandState(command({ status: "running" })).tone).toBe("run");
    expect(commandState(command({ status: "denied" })).label).toBe("Denied");
  });
});

describe("elapsed", () => {
  it("is minutes and seconds since the command started", () => {
    const start = "2026-11-30T09:00:00Z";
    expect(elapsed(start, Date.parse(start) + 7_400)).toBe("0:07");
    expect(elapsed(start, Date.parse(start) + 72_000)).toBe("1:12");
    expect(elapsed(start, Date.parse(start) - 5_000)).toBe("0:00"); // a clock a little behind never shows minus
  });
});

describe("the Computer tab's terminal, on the API", () => {
  const api = withFakeApi();
  const ACTIVITY = "GET /api/v1/orgs/o1/bots/b1/computer/activity";

  async function open(items: unknown[]) {
    api.routes[ACTIVITY] = { status: 200, body: { items } };
    await signInOnApi();
    const rendered = renderUI(<ComputerTerminal bot={state().bots.find((b) => b.id === "b1")!} />);
    await screen.findByLabelText("Commands and their output");
    return rendered;
  }

  /** A terminal with real-looking sizes (jsdom has no layout), scrolled to `top`. */
  function scrolledTo(top: number) {
    const viewport = screen.getByLabelText("Commands and their output");
    Object.defineProperty(viewport, "scrollHeight", { configurable: true, value: 1000 });
    Object.defineProperty(viewport, "clientHeight", { configurable: true, value: 300 });
    viewport.scrollTop = top;
    fireEvent.scroll(viewport);
    return viewport;
  }

  /** The next poll, without waiting three seconds: coming back to the tab asks at once. */
  const poll = () => document.dispatchEvent(new Event("visibilitychange"));

  it("shows each command with its output, folding a long one to its last lines", async () => {
    const long = Array.from({ length: 30 }, (_, i) => `line ${i + 1}`).join("\n");
    const { user } = await open([
      item({ id: "1", tool: "computer.inspect", command: "pwd", cwd: null, output: "/root\n", seconds: 0.4 }),
      item({ id: "2", exitCode: 1, output: long, seconds: 3.2, at: "2026-11-30T09:01:00Z" }),
      item({ id: "3", command: "git push", status: "waiting_approval", exitCode: null, output: null, seconds: null, at: "2026-11-30T09:02:00Z" }),
    ]);

    expect(screen.getByText("pwd")).toBeInTheDocument();
    expect(screen.getByText("/root")).toBeInTheDocument();
    expect(screen.getByText("Exit 1")).toBeInTheDocument();
    expect(screen.getByText("Waiting for approval")).toBeInTheDocument();
    expect(screen.getByText("3 commands")).toBeInTheDocument();
    expect(screen.queryByText(/^line 1$/m)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show all 30 lines" }));
    expect(screen.queryByRole("button", { name: "Show all 30 lines" })).not.toBeInTheDocument();
    expect([...document.querySelectorAll("pre")].some((pre) => pre.textContent?.startsWith("line 1\nline 2"))).toBe(true);
    await user.click(screen.getByRole("button", { name: "Show less" }));
    expect(screen.getByRole("button", { name: "Show all 30 lines" })).toBeInTheDocument();
  });

  it("says what will show there before the bot has run anything", async () => {
    api.routes[ACTIVITY] = { status: 200, body: { items: [] } };
    await signInOnApi();
    renderUI(<ComputerTerminal bot={state().bots.find((b) => b.id === "b1")!} />);
    expect(await screen.findByText(/No commands yet/)).toBeInTheDocument();
  });

  it("shows the program's colours, never its escape codes", async () => {
    await open([item({ output: `${ESC}[32m✓ 12 passed${ESC}[0m\n${ESC}[1;31m✗ 1 failed${ESC}[0m\n` })]);
    expect(screen.getByText("✓ 12 passed")).toHaveClass("text-emerald-400");
    expect(screen.getByText("✗ 1 failed")).toHaveClass("text-red-400", "font-semibold");
    expect(document.body.textContent).not.toContain(ESC);
    expect(document.body.textContent).not.toContain("[32m");
  });

  it("copies a command, and its output without escape codes", async () => {
    const { user } = await open([item({ command: "npm run build", output: `${ESC}[32mbuilt${ESC}[0m in 2s\n` })]);
    await user.click(screen.getByRole("button", { name: "Copy command" }));
    expect(await navigator.clipboard.readText()).toBe("npm run build");
    expect(screen.getByRole("button", { name: "Copied" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Copy output" }));
    expect(await navigator.clipboard.readText()).toBe("built in 2s");
  });

  it("can be made taller to read more, and back", async () => {
    const { user } = await open([item({})]);
    const viewport = screen.getByLabelText("Commands and their output");
    expect(viewport).toHaveClass("max-h-80");
    await user.click(screen.getByRole("button", { name: "Make the terminal taller" }));
    expect(viewport).toHaveClass("max-h-[70vh]");
    expect(screen.getByRole("button", { name: "Make the terminal smaller" })).toHaveAttribute("aria-pressed", "true");
  });

  it("shows how long a running command has been going", async () => {
    await open([item({ status: "running", exitCode: null, output: "compiling…\n", seconds: null, at: new Date(Date.now() - 65_000).toISOString() })]);
    expect(document.querySelector("header")?.textContent).toMatch(/Running\s*1:0[5-7]/);
    expect(screen.getByRole("status")).toHaveTextContent("npm test: Running");
  });

  it("times the command that's still going, even when newer ones already finished", async () => {
    await open([
      item({ id: "1", command: "npm run dev", status: "running", exitCode: null, seconds: null, at: new Date(Date.now() - 125_000).toISOString() }),
      item({ id: "2", command: "git status", at: new Date().toISOString() }),
    ]);
    expect(document.querySelector("header")?.textContent).toMatch(/Running\s*2:0[5-7]/);
    expect(screen.getByText("npm run dev").closest("li")?.textContent).toMatch(/2:0[5-7]/);
  });

  it("follows new commands while you're at the end", async () => {
    await open([item({ id: "1" })]);
    const viewport = scrolledTo(700); // at the end: 1000 tall, 300 shown
    api.routes[ACTIVITY] = { status: 200, body: { items: [item({ id: "1" }), item({ id: "2", command: "npm run lint" })] } };
    poll();
    expect(await screen.findByText("npm run lint")).toBeInTheDocument();
    expect(viewport.scrollTop).toBe(1000);
    expect(screen.queryByRole("button", { name: /new command/ })).not.toBeInTheDocument();
  });

  it("stays put while you read further up, and offers a way back down to what's new", async () => {
    const { user } = await open([item({ id: "1" })]);
    const viewport = scrolledTo(100);
    api.routes[ACTIVITY] = {
      status: 200,
      body: { items: [item({ id: "1" }), item({ id: "2", command: "npm run lint" }), item({ id: "3", command: "git status" })] },
    };
    poll();
    expect(await screen.findByText("git status")).toBeInTheDocument();
    expect(viewport.scrollTop).toBe(100);

    await user.click(screen.getByRole("button", { name: "2 new commands" }));
    expect(viewport.scrollTop).toBe(1000);
    expect(screen.queryByRole("button", { name: /new command/ })).not.toBeInTheDocument();
  });

  it("doesn't redraw when nothing changed since the last look", async () => {
    await open([item({ id: "1" })]);
    const before = screen.getByText("npm test");
    poll();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.getByText("npm test")).toBe(before);
  });
});
