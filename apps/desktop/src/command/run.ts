/*
 * `botdesk run`: the bots work here until it's stopped. The same LocalAgents the desktop app runs,
 * with a terminal where the app has a window.
 */
import { createAgentAdapters } from "../local-agents/agents/registry";
import { LocalAgents } from "../local-agents/local-agents";
import { FolderSettings } from "../local-agents/settings-store";
import type { LocalAgentsState } from "../local-agents/types";
import { LinkFile } from "./link-file";
import { holdLive } from "./live";
import { EXIT, Problem } from "./problem";
import { toolLines, toolState, newerVersion } from "./words";
import { agentEnv, type World } from "./world";

const DAY_MS = 24 * 60 * 60 * 1000;

/** `service`: the system started it (`botdesk start`), and starts it again unless it ends with 0. */
export async function run(world: World, { service }: { service: boolean }): Promise<number> {
  const { say, places, program } = world;
  const links = new LinkFile(places.link);
  const link = links.read();
  if (!link) {
    if (!service) throw new Problem(NOT_LINKED, EXIT.notWorking);
    say(NOT_LINKED);
    return EXIT.ok;
  }

  const env = agentEnv(world);
  let newer: string | null = null;
  const agents = new LocalAgents({
    platform: world.platform === "win32" || world.platform === "darwin" ? world.platform : "linux",
    appVersion: program.version,
    computerName: world.computerName,
    env,
    adapters: createAgentAdapters(),
    links,
    folders: new FolderSettings(places.settings, world.home),
    fetch: world.fetch,
    // Nobody is there to pick or open a folder, and this computer is one that doesn't sleep.
    pickFolder: async () => null,
    openPath: async () => undefined,
    keepAwake: () => undefined,
  });
  const live = await holdLive(places.live, () => {
    const { connection, detecting, agents: tools, activeTurns } = agents.state();
    return { version: program.version, pid: process.pid, service, connection, detecting, agents: tools, turns: activeTurns.length, newer };
  });
  if (!live) throw new Problem("BotDesk already runs on this computer. `botdesk status` shows how it's doing.");

  const lookForNewer = async () => {
    const found = await newerVersion(world, link.apiOrigin);
    if (found && found !== newer) say(found);
    newer = found;
  };
  const daily = setInterval(() => void lookForNewer(), DAY_MS);
  daily.unref();

  const exitCode = await new Promise<number>((resolve) => {
    let stopping = false;
    const stopListening = world.onStop(() => {
      if (stopping) {
        // Asked twice: the tools still have to go, nothing else does.
        void env.stopAll().then(() => resolve(EXIT.ok));
        return;
      }
      stopping = true;
      say("Stopping. What your bots haven't finished goes on when BotDesk runs here again.");
      void agents.stop().then(() => {
        stopListening();
        resolve(EXIT.ok);
      });
    });
    const tell = reporter(world, link.apiOrigin);
    agents.onChange((state) => {
      if (stopping) return;
      tell(state);
      if (state.connection !== "unlinked") return;
      stopping = true;
      say("This computer was unlinked in BotDesk, so it stops. To link it again: Settings → Local agents.");
      void agents.stop().then(() => {
        stopListening();
        resolve(service ? EXIT.ok : EXIT.notWorking);
      });
    });
    say(`BotDesk ${program.version} works for your bots here${service ? "" : ", until you press Ctrl+C"}. Their files are in ${agents.state().folder}.`);
    void agents.start();
    void lookForNewer();
  });
  clearInterval(daily);
  await live.release();
  return exitCode;
}

export const NOT_LINKED = "This computer isn't linked to BotDesk. In BotDesk, go to Settings → Local agents → Add a computer that's always on, and run the command it shows here.";

/** Says what changed since the last state: the connection, the tools, and whose turn runs. Never what a chat is about. */
function reporter({ say }: Pick<World, "say">, server: string): (state: LocalAgentsState) => void {
  let before: LocalAgentsState | null = null;
  let wasOnline = false;
  return (state) => {
    if (!state.detecting && state.agents.length > 0) {
      if (!before) say(toolLines(state.agents));
      for (const agent of state.agents) {
        const old = before?.agents.find(({ id }) => id === agent.id);
        if (old && old.status !== agent.status) say(`${agent.name}: ${toolState(agent)}`);
      }
    }
    const [now, then] = [state.activeTurns, before?.activeTurns ?? []];
    for (const turn of now) if (!then.some(({ id }) => id === turn.id)) say(`${turn.botName} started working.`);
    for (const turn of then) if (!now.some(({ id }) => id === turn.id)) say(`${turn.botName} stopped working here.`);
    if (state.connection !== (before?.connection ?? "connecting")) {
      if (state.connection === "online") say(wasOnline ? `Connected to ${server} again.` : `Connected to ${server}.`);
      if (state.connection === "offline") say(`Can't reach ${server}. Trying again until it answers.`);
      wasOnline ||= state.connection === "online";
    }
    if (state.agents.length > 0) before = state;
  };
}
