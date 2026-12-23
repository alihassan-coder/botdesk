/* `botdesk status`: linked or not, connected or not, and what the tools need. */
import { createAgentAdapters } from "../local-agents/agents/registry";
import { detectAgents } from "../local-agents/detection";
import { LinkFile } from "./link-file";
import { askLive } from "./live";
import { EXIT } from "./problem";
import { callIt } from "./program";
import { NOT_LINKED } from "./run";
import { newerVersion, toolLines } from "./words";
import { agentEnv, type World } from "./world";

export async function status(world: World): Promise<number> {
  const { say, places, program } = world;
  const link = new LinkFile(places.link).read();
  const live = link ? await askLive(places.live) : "nobody";
  const command = callIt(program, places, world.env.PATH);

  if (!link) say(NOT_LINKED);
  else {
    say(`Linked to ${link.apiOrigin}.`);
    if (live === "nobody") say(`Not running, so no bot works here. To start it: ${command} ${world.platform === "win32" ? "run" : "start"}`);
    else if (live === "silent") say("Running, but it doesn't answer. If that stays so, stop it and start it again.");
    else {
      const where = live.service ? "Running" : `Running in a terminal (process ${live.pid})`;
      const turns = live.turns === 0 ? "" : live.turns === 1 ? " A bot is working here now." : ` ${live.turns} bots are working here now.`;
      if (live.connection === "online") say(`${where}, and connected.${turns}`);
      else if (live.connection === "offline") say(`${where}, but it can't reach the server. It keeps trying.${turns}`);
      else say(`${where}, and connecting.`);
    }
  }

  const known = typeof live === "object" && live.agents.length > 0 ? live.agents : null;
  say(toolLines(known ?? (await detectAgents(createAgentAdapters(), agentEnv(world)))));
  const newer = typeof live === "object" ? live.newer : link ? await newerVersion(world, link.apiOrigin) : null;
  if (newer) say(newer);
  return typeof live === "object" && live.connection === "online" ? EXIT.ok : EXIT.notWorking;
}
