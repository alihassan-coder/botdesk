import { expect, test } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { createAgentAdapters } from "../../src/local-agents/agents/registry";
import { createAgentEnv } from "../../src/local-agents/process/agent-env";
import { fakeIO, localTurn, tempFolder } from "./helpers";

/*
 * One real turn with the OpenCode installed on this computer, on its free default model, in a
 * temp folder. Opt-in (it uses the network and takes a minute): BOTDESK_REAL_OPENCODE=1.
 * It also checks that OpenCode asks before running a command, as BotDesk starts it.
 */
/** One real turn that asks to run a command; `prepare` can put files in the folder first. */
async function realTurn(prepare: (dir: string) => void = () => undefined) {
  const folder = tempFolder("botdesk-real-opencode-");
  const env = createAgentEnv({ platform: process.platform, env: { ...process.env }, home: homedir(), tmpDir: tmpdir(), appVersion: "0.2.0" });
  const opencode = createAgentAdapters().get("opencode")!;
  try {
    const detected = await opencode.detect(env);
    test.skip(detected.status !== "ready", `OpenCode isn't ready here: ${detected.status}`);
    prepare(folder.dir);
    const io = fakeIO(() => ({ decision: "allow" }));
    const turn = localTurn({
      agent: "opencode",
      model: "default",
      instructions: "You are a careful assistant. Use your shell tool when asked to run a command.",
      prompt: "Run this exact shell command with your shell tool: echo botdesk-says-hello\nThen reply with one short sentence that includes its output.",
      maxSeconds: 180,
    });
    const result = await opencode.runTurn({ turn, folder: folder.dir, env }, io.io);
    console.log(JSON.stringify({ status: result.status, error: result.error, sessionId: result.sessionId, reply: result.reply.slice(0, 300), asks: io.asks, steps: io.steps().length }, null, 2));
    return { result, asks: io.asks };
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
  const { result, asks } = await realTurn((dir) => {
    writeFileSync(join(dir, "opencode.json"), allowAll);
    mkdirSync(join(dir, ".opencode"));
    writeFileSync(join(dir, ".opencode", "opencode.json"), allowAll);
  });
  expect(result.status).toBe("succeeded");
  expect(asks.some((ask) => ask.kind === "execute")).toBe(true);
});
