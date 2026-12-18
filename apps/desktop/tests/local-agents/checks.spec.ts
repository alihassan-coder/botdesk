import { expect, test } from "@playwright/test";
import { basename, dirname, join } from "node:path";
import { botFolder, checkTurnModel, isSessionId, parseLinkInput } from "../../src/local-agents/checks";
import type { DetectedAgent } from "../../src/local-agents/types";

const claude: DetectedAgent = {
  id: "claude-code",
  name: "Claude Code",
  version: "2.1.347",
  status: "ready",
  detail: null,
  signInCommand: "claude",
  usesApiKey: false,
  models: [
    { id: "default", name: "Default" },
    { id: "sonnet", name: "Sonnet" },
  ],
};

test.describe("the model a turn asks for", () => {
  test("must be one of the agent's detected models, or default", () => {
    expect(checkTurnModel("sonnet", claude)).toBeNull();
    expect(checkTurnModel("default", claude)).toBeNull();
    expect(checkTurnModel("opus", claude)).toMatch(/isn't one of Claude Code's models/);
  });

  test("must look like a model id, whatever was detected", () => {
    const anything = { ...claude, models: [{ id: "default", name: "Default" }, { id: "--dangerously-skip-permissions", name: "x" }] };
    for (const bad of ["--dangerously-skip-permissions", "", "a b", "x".repeat(121), "sonnet;rm", "son\nnet", "-p"]) {
      expect(checkTurnModel(bad, anything), JSON.stringify(bad)).not.toBeNull();
    }
    const opencode = { ...claude, models: [{ id: "opencode/big-pickle", name: "Big Pickle" }] };
    expect(checkTurnModel("opencode/big-pickle", opencode)).toBeNull();
  });

  test("needs the agent to be ready", () => {
    expect(checkTurnModel("default", { ...claude, status: "signed_out", models: [] })).toMatch(/isn't ready/);
  });
});

test("session ids are short and plain", () => {
  for (const good of ["ses_abc123", "0193f1c2-7c55-7d61-a1f0-9c6c1f0b2a11", "a.b:c_d-e"]) expect(isSessionId(good), good).toBe(true);
  for (const bad of ["", "--resume", "a b", "x".repeat(201), "a/b", "a\nb", "-x"]) expect(isSessionId(bad), JSON.stringify(bad)).toBe(false);
});

test.describe("linking from the page", () => {
  const SERVER = "https://botdesk.example.com";
  const token = "bdd_" + "A".repeat(43);
  const good = { desktopId: "8f0c1d7a-4b7e-4c55-9d62-0e3c2a1b9f10", token, apiOrigin: SERVER };

  test("the API must be the window's own server", () => {
    expect(parseLinkInput(good, SERVER)).toEqual({ ok: true, link: good });
    expect(parseLinkInput({ ...good, apiOrigin: `${SERVER}/api/v1` }, SERVER)).toEqual({ ok: true, link: good });
    for (const apiOrigin of ["https://evil.example.com", "http://botdesk.example.com", "https://botdesk.example.com.evil.com", "http://localhost:8000", "not a url", ""]) {
      expect(parseLinkInput({ ...good, apiOrigin }, SERVER).ok, apiOrigin).toBe(false);
    }
  });

  test("a server on this computer may use any local port for its API", () => {
    const dev = "http://localhost:3000";
    expect(parseLinkInput({ ...good, apiOrigin: "http://localhost:8000" }, dev)).toEqual({ ok: true, link: { ...good, apiOrigin: "http://localhost:8000" } });
    expect(parseLinkInput({ ...good, apiOrigin: "http://127.0.0.1:8000" }, dev).ok).toBe(true);
    expect(parseLinkInput({ ...good, apiOrigin: "http://localhost:8000" }, "http://127.0.0.1:3000").ok).toBe(true);
    for (const apiOrigin of ["https://evil.example.com", "http://localhost.evil.com:8000", "http://10.0.0.5:8000", "file:///C:/"]) {
      expect(parseLinkInput({ ...good, apiOrigin }, dev).ok, apiOrigin).toBe(false);
    }
  });

  test("ids and tokens must have their shapes", () => {
    for (const bad of [null, "x", { ...good, desktopId: "" }, { ...good, desktopId: "../x" }, { ...good, token: "abc" }, { ...good, token: `${token}\n` }, { ...good, token: 42 }]) {
      expect(parseLinkInput(bad, SERVER).ok, JSON.stringify(bad)).toBe(false);
    }
  });
});

test("each bot works in its own subfolder, named after its handle", () => {
  const root = join("C:", "Users", "ali", "BotDesk");
  expect(botFolder(root, "coder")).toBe(join(root, "coder"));
  expect(botFolder(root, "Inbox Zero")).toBe(join(root, "inbox-zero"));
  for (const sneaky of ["..", "../../etc", "a/../../b", "", "  ", "C:\\Windows", "con", "LPT1"]) {
    const folder = botFolder(root, sneaky);
    expect(dirname(folder), sneaky).toBe(root);
    expect(basename(folder), sneaky).toMatch(/^[a-z0-9][a-z0-9-]*$/);
    expect(["con", "lpt1"], sneaky).not.toContain(basename(folder));
  }
});
