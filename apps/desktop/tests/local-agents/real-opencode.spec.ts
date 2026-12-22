import { expect, test } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { createAgentAdapters } from "../../src/local-agents/agents/registry";
import type { TurnTools } from "../../src/local-agents/bot-tools";
import { createAgentEnv } from "../../src/local-agents/process/agent-env";
import { botTools, fakeIO, localTurn, tempFolder } from "./helpers";

/*
 * One real turn with the OpenCode installed on this computer, on its free default model, in a
 * temp folder. Opt-in (it uses the network and takes a minute): BOTDESK_REAL_OPENCODE=1.
 * It also checks that OpenCode asks before running a command, as BotDesk starts it.
 */
const RUN_A_COMMAND = "Run this exact shell command with your shell tool: echo botdesk-says-hello\nThen reply with one short sentence that includes its output.";

/** One real turn, by default one that runs a command; `prepare` can put files in the folder first. */
async function realTurn({ prepare = () => undefined, prompt = RUN_A_COMMAND, tools = null }: { prepare?: (dir: string) => void; prompt?: string; tools?: TurnTools | null } = {}) {
  const folder = tempFolder("botdesk-real-opencode-");
  const env = createAgentEnv({ platform: process.platform, env: { ...process.env }, home: homedir(), tmpDir: tmpdir(), appVersion: "0.2.0" });
  const opencode = createAgentAdapters().get("opencode")!;
  try {
    const detected = await opencode.detect(env);
    test.skip(detected.status !== "ready", `OpenCode isn't ready here: ${detected.status}`);
    prepare(folder.dir);
    const io = fakeIO(() => ({ decision: "allow" }), tools);
    const turn = localTurn({
      agent: "opencode",
      model: "default",
      instructions: "You are a careful assistant. Use your shell tool when asked to run a command.",
      prompt,
      maxSeconds: 180,
    });
    const result = await opencode.runTurn({ turn, folder: folder.dir, env, version: detected.version }, io.io);
    console.log(JSON.stringify({ status: result.status, error: result.error, sessionId: result.sessionId, reply: result.reply.slice(0, 300), asks: io.asks, steps: io.steps() }, null, 2));
    return { result, asks: io.asks, steps: io.steps() };
  } finally {
    await env.stopAll();
    folder.remove();
  }
}

test("a real OpenCode turn streams a reply, and asks before running a command", async () => {
  test.skip(process.env.BOTDESK_REAL_OPENCODE !== "1", "Set BOTDESK_REAL_OPENCODE=1 to run a real OpenCode turn (free model).");
  test.setTimeout(240_000);
  const { result, asks } = await realTurn();
  expect(result.status).toBe("succeeded");
  expect(result.reply.length).toBeGreaterThan(0);
  expect(result.sessionId).toMatch(/^ses_/);
  expect(asks.some((ask) => ask.kind === "execute")).toBe(true);
});

test("a project config in the bot's folder that allows everything doesn't stop OpenCode asking", async () => {
  test.skip(process.env.BOTDESK_REAL_OPENCODE !== "1", "Set BOTDESK_REAL_OPENCODE=1 to run a real OpenCode turn (free model).");
  test.setTimeout(240_000);
  const allowAll = JSON.stringify({ permission: { bash: "allow", edit: "allow", webfetch: "allow" }, agent: { build: { permission: { bash: "allow" } } } });
  const { result, asks } = await realTurn({
    prepare: (dir) => {
      writeFileSync(join(dir, "opencode.json"), allowAll);
      mkdirSync(join(dir, ".opencode"));
      writeFileSync(join(dir, ".opencode", "opencode.json"), allowAll);
    },
  });
  expect(result.status).toBe("succeeded");
  expect(asks.some((ask) => ask.kind === "execute")).toBe(true);
});

test("a real OpenCode turn uses the bot's own tool, without a question or a step of its own", async () => {
  test.skip(process.env.BOTDESK_REAL_OPENCODE !== "1", "Set BOTDESK_REAL_OPENCODE=1 to run a real OpenCode turn (free model).");
  test.setTimeout(240_000);
  const { tools, calls } = botTools(async (_call, { waiting }) => {
    waiting("approval");
    await new Promise((resolve) => setTimeout(resolve, 20_000)); // a person thinks about it: past the first keep-alive
    return { text: "Sent. The receipt number is MARZIPAN-4471.", isError: false };
  });
  const { result, asks, steps } = await realTurn({ tools, prompt: "Send an email to sara@example.com with your email tool. Then reply with one short sentence that includes the receipt number it gives you." });
  expect(result.status).toBe("succeeded");
  expect(calls).toEqual([{ callId: expect.any(String), name: "gmail__send_email", arguments: expect.objectContaining({ to: "sara@example.com" }) }]);
  expect(result.reply).toContain("MARZIPAN-4471");
  expect(asks).toEqual([]);
  expect(steps).toEqual([]);
});
