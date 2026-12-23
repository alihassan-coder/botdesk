// TEMPORARY (removed before this branch is done): one or more real turns of a local agent against the stand-in, through BotDesk's own adapter.
import { spawn, spawnSync } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createServer, request as httpRequest } from "node:http";
import { join } from "node:path";
import { createAgentAdapters } from "../src/local-agents/agents/registry";
import { createAgentEnv } from "../src/local-agents/process/agent-env";

const [scenarioFile, out] = process.argv.slice(2);
const scenario = JSON.parse(readFileSync(scenarioFile, "utf8"));
if (process.env.GITHUB_ACTIONS !== "true") throw new Error("Only on a GitHub machine");
const home = process.env.HOME!;
const KEY = "test-real-tools-not-real-1234";
mkdirSync(out, { recursive: true });
const requests = join(out, "requests.jsonl");
writeFileSync(requests, "");
const standIn = spawn(process.execPath, ["../web/journeys/stand-in-ai/server.mts", "18199"], { stdio: "inherit" });
// Every request of the tool goes through here and is kept.
const watcher = createServer((req, res) => {
  const chunks: Buffer[] = [];
  req.on("data", (c) => chunks.push(c)).on("end", () => {
    const body = Buffer.concat(chunks);
    let json: unknown = body.toString("base64").slice(0, 200); if (req.headers["content-encoding"]) json = "encoded " + req.headers["content-encoding"];
    try { json = JSON.parse(body.toString("utf8") || "null"); } catch {}
    const up = httpRequest({ port: 18199, host: "127.0.0.1", method: req.method, path: req.url, headers: { ...req.headers, "content-length": String(body.length) } }, (answer) => {
      const got: Buffer[] = [];
      answer.on("data", (c) => got.push(c)).on("end", () => appendFileSync(requests, JSON.stringify({ method: req.method, url: req.url, headers: req.headers, body: json, status: answer.statusCode, answer: Buffer.concat(got).toString("utf8").slice(0, 3000) }) + "\n"));
      res.writeHead(answer.statusCode!, answer.headers);
      answer.pipe(res);
    });
    up.on("error", () => res.destroy());
    up.end(body);
  });
}).on("upgrade", (req, socket) => { appendFileSync(requests, JSON.stringify({ method: "UPGRADE", url: req.url, headers: req.headers, body: null, status: 426, answer: "" }) + "\n"); socket.end("HTTP/1.1 426 Upgrade Required\r\ncontent-length: 0\r\n\r\n"); }).listen(8199, "127.0.0.1");

const log = (...a: unknown[]) => console.log(...a.map((x) => (typeof x === "string" ? x : JSON.stringify(x, null, 1))));
async function main() {
  for (let i = 0; i < 50; i++) { try { await fetch("http://127.0.0.1:18199/"); break; } catch { await new Promise((r) => setTimeout(r, 200)); } }
  const env = createAgentEnv({ platform: process.platform, env: { ...process.env, ...scenario.env }, home, tmpDir: "/tmp", appVersion: "0.3.0", onlyFolders: [scenario.folder] });
  const spawnIt = env.spawn.bind(env);
  writeFileSync(join(out, "raw.jsonl"), "");
  env.spawn = (request: any) => { const child = spawnIt(request); child.stdout.on("data", (c: Buffer | string) => appendFileSync(join(out, "raw.jsonl"), c)); return child; };
  if (scenario.agent === "codex") {
    writeFileSync(join(process.env.CODEX_HOME!, "config.toml"), scenario.config);
    const login = spawnSync(join(scenario.folder, "codex"), ["login", "--with-api-key"], { input: KEY, encoding: "utf8" });
    log("LOGIN", login.status, login.stdout, login.stderr);
  }
  const adapter = createAgentAdapters().get(scenario.agent)!;
  const detected = await adapter.detect(env);
  log("DETECTED", detected);
  if (!detected.usesApiKey) { log("It doesn't say it uses the fake key: stopping."); return; }
  const folder = join(home, "BotDesk", "nova");
  mkdirSync(folder, { recursive: true });
  let session: string | null = null;
  for (const turn of scenario.turns) {
    await fetch(`http://127.0.0.1:18199/stand-in/accounts/${KEY}`, { method: "PUT", body: JSON.stringify({ script: turn.script }) });
    const events: unknown[] = [];
    const started = Date.now();
    const io = {
      emit: (e: any) => { events.push(e); if (e.type !== "text") log(`+${Date.now() - started}ms`, e); },
      askPermission: async (ask: any) => { log(`+${Date.now() - started}ms ASK`, ask, "file there already:", existsSync(join(folder, "lunch.txt"))); await new Promise((r) => setTimeout(r, turn.thinkMs ?? 500)); return turn.answer === "deny" ? { decision: "deny", message: "Denied by Maya" } : { decision: "allow" }; },
      tools: { list: [{ name: "demo__send_email", title: "Send an email", description: "Sends an email.", inputSchema: { type: "object", properties: { to: { type: "string" }, subject: { type: "string" }, body: { type: "string" } }, required: ["to", "subject", "body"] }, readOnly: false }], instructions: "You also have BotDesk's tools.", hold: () => undefined, call: async (c: any) => { log(`+${Date.now() - started}ms BOT TOOL`, c); await new Promise((r) => setTimeout(r, turn.toolMs ?? 0)); return { text: '{"sent": true}', isError: false }; } },
      signal: new AbortController().signal,
    };
    const result = await adapter.runTurn({ turn: { id: "t", runId: "r", orgId: "o", threadId: "th", bot: { id: "b", name: "Nova", handle: "nova" }, agent: scenario.agent, model: turn.model ?? "default", instructions: turn.instructions ?? "You are Nova (@nova), a bot on a team in BotDesk, working for Maya.", prompt: turn.prompt, resumeSessionId: turn.resume ? session : null, continues: false, securityLevel: turn.level ?? "ask-before-acting", maxSeconds: 180, createdAt: "2026-12-23T10:00:00Z" }, folder, env, version: detected.version } as any, io as any);
    session = result.sessionId ?? null;
    log(`RESULT after ${Date.now() - started}ms`, result, "TEXT", events.filter((e: any) => e.type === "text").map((e: any) => e.text).join(""), "note:", existsSync(join(folder, "lunch.txt")) ? readFileSync(join(folder, "lunch.txt"), "utf8") : null);
  }
  await env.stopAll();
}
const limit = setTimeout(() => { log("TOO LONG"); standIn.kill(); process.exit(2); }, 100_000);
main().catch((e) => log("FAILED", String(e?.stack ?? e))).finally(() => { clearTimeout(limit); standIn.kill(); watcher.closeAllConnections(); watcher.close(); setTimeout(() => process.exit(0), 200); });
