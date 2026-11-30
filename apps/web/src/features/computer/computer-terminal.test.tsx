import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { getStoreSnapshot as state } from "@/data/store";
import type { ComputerCommand } from "@/data/types";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { ComputerTerminal, commandState } from "./computer-terminal";

const command = (patch: Partial<ComputerCommand>): ComputerCommand => ({
  id: "x", tool: "computer.run", command: "npm test", status: "succeeded", at: "2026-11-30T09:00:00Z", ...patch,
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

describe("the Computer tab's terminal, on the API", () => {
  const api = withFakeApi();
  const ACTIVITY = "GET /api/v1/orgs/o1/bots/b1/computer/activity";

  it("shows each command with its output, folding a long one to its last lines", async () => {
    const long = Array.from({ length: 30 }, (_, i) => `line ${i + 1}`).join("\n");
    api.routes[ACTIVITY] = {
      status: 200,
      body: {
        items: [
          { id: "1", tool: "computer.inspect", command: "pwd", cwd: null, status: "succeeded", exitCode: 0, output: "/root\n", seconds: 0.4, error: null, at: "2026-11-30T09:00:00Z" },
          { id: "2", tool: "computer.run", command: "npm test", cwd: "~/app", status: "succeeded", exitCode: 1, output: long, seconds: 3.2, error: null, at: "2026-11-30T09:01:00Z" },
          { id: "3", tool: "computer.run", command: "git push", cwd: "~/app", status: "waiting_approval", exitCode: null, output: null, seconds: null, error: null, at: "2026-11-30T09:02:00Z" },
        ],
      },
    };
    await signInOnApi();
    const bot = state().bots.find((b) => b.id === "b1")!;
    const { user } = renderUI(<ComputerTerminal bot={bot} />);

    expect(await screen.findByText("pwd")).toBeInTheDocument();
    expect(screen.getByText("/root")).toBeInTheDocument();
    expect(screen.getByText("Exit 1")).toBeInTheDocument();
    expect(screen.getByText("Waiting for approval")).toBeInTheDocument();
    expect(screen.queryByText(/^line 1$/m)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show all 30 lines" }));
    expect(screen.queryByRole("button", { name: "Show all 30 lines" })).not.toBeInTheDocument();
    expect([...document.querySelectorAll("pre")].some((pre) => pre.textContent?.startsWith("line 1\nline 2"))).toBe(true);
  });

  it("says what will show there before the bot has run anything", async () => {
    api.routes[ACTIVITY] = { status: 200, body: { items: [] } };
    await signInOnApi();
    renderUI(<ComputerTerminal bot={state().bots.find((b) => b.id === "b1")!} />);
    expect(await screen.findByText(/No commands yet/)).toBeInTheDocument();
  });
});
