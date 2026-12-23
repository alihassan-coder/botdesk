/* What the command says about the tools and about newer versions, wherever it says it. */
import type { DetectedAgent } from "../local-agents/types";
import type { World } from "./world";

/** Which tools are ready, and what's missing for the others. */
export function toolLines(agents: DetectedAgent[]): string {
  const here = agents.filter((agent) => agent.status !== "not_installed");
  const missing = agents.filter((agent) => agent.status === "not_installed");
  const names = here.map((agent) => [agent.name, agent.version].filter(Boolean).join(" "));
  const width = Math.max(0, ...names.map((name) => name.length));
  const lines = here.map((agent, index) => `  ${names[index].padEnd(width)}  ${toolState(agent)}`);
  if (missing.length > 0) lines.push(`  Not installed: ${missing.map((agent) => agent.name).join(", ")}`);
  if (!agents.some((agent) => agent.status === "ready")) {
    lines.push("  No tool is ready yet. Install Claude Code, Codex or OpenCode on this computer and sign in to it here. BotDesk looks again every 10 minutes.");
  }
  return ["Tools on this computer:", ...lines].join("\n");
}

export function toolState(agent: DetectedAgent): string {
  if (agent.status === "ready") return agent.usesApiKey ? "ready, on an API key instead of a plan" : "ready";
  if (agent.status === "signed_out") return agent.signInCommand ? `not signed in. Sign in with: ${agent.signInCommand}` : "not signed in";
  if (agent.status === "not_installed") return "not installed";
  return `not ready: ${agent.detail ?? "the check failed."}`;
}

/** The address every BotDesk server sends on to the newest archive (apps/web, /downloads). */
export const ARCHIVE_PATH = "/downloads/botdesk-command.tgz";
const RELEASED = /^https:\/\/github\.com\/alihassan-coder\/botdesk\/releases\/download\/desktop-v(\d+)\.(\d+)\.(\d+)\/botdesk-command\.tgz$/;

/** How to get a newer version, when the server this computer is linked to knows one. It never updates itself. */
export async function newerVersion(world: Pick<World, "leadsTo" | "program">, server: string): Promise<string | null> {
  const address = await world.leadsTo(`${server}${ARCHIVE_PATH}`);
  const found = address?.match(RELEASED);
  if (!address || !found) return null;
  const [released, mine] = [found.slice(1), world.program.version.split(".")].map((parts) => parts.map((part) => Number.parseInt(part, 10) || 0));
  const difference = released.map((part, index) => part - (mine[index] ?? 0)).find((each) => each !== 0) ?? 0;
  if (difference <= 0) return null;
  // The release's own address: npx keeps what it once got from an address, so the same one would start the old version.
  return `BotDesk ${released.join(".")} is out; this is ${world.program.version}. To get it: ${npx(address)} start`;
}

/** Newer npm versions run a program from an address only when they're told to. Older ones ignore that. */
export function npx(address: string): string {
  return `npx -y --allow-remote=all ${address}`;
}
